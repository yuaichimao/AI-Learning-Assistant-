"""审批与处理 Agent 的上传预分类：自动判断文件所属课程、章节、资料分类和知识点。"""
import re
import time
import uuid
from collections import defaultdict

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Chapter, Course, CourseResource, KnowledgePoint, User
from app.providers import MockProvider, ProviderError
from app.services import qa_service, resource_service
from app.services.ai_log_service import log_ai_call
from app.services.document_processor import process_file
from app.services.recommend_service import _course_structure, _parse_agent_json
from app.services.retrieval_service import STOP_TOKENS, tokenize


def _category_from_text(text: str) -> str:
    t = (text or "").lower()
    if any(k in t for k in ("习题", "练习题", "作业题", "试题", "试卷", "考卷", "选择题", "填空题", "简答题", "题目")):
        return "exercise"
    if any(k in t for k in ("教材", "课本", "教科书")):
        return "textbook"
    return "courseware"


def _tokens(text: str) -> set[str]:
    return {x for x in tokenize(text or "") if x not in STOP_TOKENS}


def _catalog(db: Session):
    courses = db.query(Course).order_by(Course.id).all()
    chapters = db.query(Chapter).order_by(Chapter.course_id, Chapter.order_no, Chapter.id).all()
    kps = db.query(KnowledgePoint).order_by(KnowledgePoint.course_id, KnowledgePoint.order_no, KnowledgePoint.id).all()
    kp_chapter = {}
    for c in courses:
        _, _, mapping = _course_structure(db, c.id)
        kp_chapter.update(mapping)
    resources = db.query(CourseResource).filter(CourseResource.status == "approved").all()
    return courses, chapters, kps, kp_chapter, resources


def _rule_assign(item: dict, courses, chapters, kps, kp_chapter, resources) -> dict:
    filename = item.get("filename") or ""
    stem = re.sub(r"\.[^.]+$", "", filename)
    content = item.get("content") or ""
    text = stem + " " + content[:5000]
    lowered = text.lower()
    tokens = _tokens(text)
    chapter_kps = defaultdict(list)
    for kp in kps:
        chapter_kps[kp_chapter.get(kp.id, "")].append(kp)
    chapter_res = defaultdict(list)
    for res in resources:
        if res.chapter_id:
            chapter_res[res.chapter_id].append(res)
    best_ch, best_score = None, 0.0
    chapter_scores = {}
    for ch in chapters:
        score = 0.0
        title = (ch.title or "").lower()
        if title and title in lowered:
            score += 12
        score += len(tokens & _tokens(title)) * 2
        for kp in chapter_kps.get(ch.id, []):
            name = (kp.name or "").lower()
            if name and name in lowered:
                score += 8
            score += len(tokens & _tokens(name)) * 1.5
        for res in chapter_res.get(ch.id, []):
            rt = (res.title or "").lower()
            if rt and rt in lowered:
                score += 6
            score += len(tokens & _tokens(rt)) * 0.8
        chapter_scores[ch.id] = score
        if score > best_score:
            best_ch, best_score = ch, score

    course_scores = {}
    course_name_matched = False
    for c in courses:
        cscore = 0.0
        name = (c.name or "").lower()
        if name and name in lowered:
            cscore += 20
            course_name_matched = True
        cscore += len(tokens & _tokens(name)) * 2
        cscore += len(tokens & _tokens(c.description or "")) * 0.3
        course_scores[c.id] = cscore
    for ch in chapters:
        if ch.course_id in course_scores:
            course_scores[ch.course_id] += chapter_scores.get(ch.id, 0) * 0.4
    best_course = max(courses, key=lambda c: course_scores.get(c.id, 0)) if courses else None
    category = _category_from_text(text)
    stem_lower = stem.lower()
    explicit_whole = ("整本", "全书", "完整版", "教材全")
    chapter_named_in_stem = any(
        ((ch.title or "").lower() in lowered) or
        any(kp.name and kp.name.lower() in stem_lower for kp in chapter_kps.get(ch.id, []))
        for ch in chapters
    )
    if any(k in stem_lower for k in ("期末", "期末考试", "期末习题", "期末复习", "期末试卷")):
        exam_scope = "final"
    elif any(k in stem_lower for k in ("期中", "半期", "期中考试", "期中习题", "半期习题", "期中试卷")):
        exam_scope = "midterm"
    else:
        exam_scope = ""
    whole_book = not exam_scope and (
        any(k in stem_lower for k in explicit_whole) or (
            any(k in stem_lower for k in ("课本", "教科书")) and not chapter_named_in_stem
        )
    )
    scope = exam_scope or ("course" if whole_book else "chapter")

    # 判断是否明显不属于现有课程/章节，需要由 Agent 新建课程或章节
    match = re.match(r"^(.*?)[\s_\-—]+((?:第\s*\d+\s*章|第[一二三四五六七八九十]+章).+)$", stem)
    guess_course = match.group(1).strip() if match else stem
    guess_chapter = match.group(2).strip() if match else ""
    if scope == "final":
        guess_course = re.sub(r"期末.*$", "", stem).strip(" _-—") or stem
    elif scope == "midterm":
        guess_course = re.sub(r"(期中|半期).*$", "", stem).strip(" _-—") or stem
    elif scope == "course":
        guess_course = re.sub(r"(整本课本|整本|全书|完整版|课本|教科书)", "", stem).strip(" _-—") or stem
    guess_course_norm = _norm_name(guess_course) if "guess_course" in locals() else ""
    # 文件名含“课程名 + 第X章”结构时，以课程名是否匹配现有课程作为新课程判断依据
    parsed_chapter = "match" in locals() and match is not None
    guess_course_matches = any(
        guess_course_norm and (
            _norm_name(c.name) == guess_course_norm or
            guess_course_norm in _norm_name(c.name) or _norm_name(c.name) in guess_course_norm
        )
        for c in courses
    )
    new_course = (not courses) or (parsed_chapter and not guess_course_matches) or (
        not parsed_chapter and best_score < 6 and not course_name_matched
    )

    if new_course:
        if scope == "chapter" and not guess_chapter:
            guess_chapter = "第1章 课程内容"
        matched = []
        return {
            "courseId": "",
            "newCourseName": guess_course[:80] or "未命名课程",
            "chapterId": "",
            "newChapterTitle": guess_chapter[:120] if scope == "chapter" else "",
            "category": category,
            "knowledgePointIds": matched,
            "newKnowledgePoints": [guess_chapter[:80]] if scope == "chapter" and guess_chapter else [],
            "title": stem[:120] or "未命名资料",
            "scope": scope,
        }

    new_chapter_title = ""
    if scope == "chapter" and parsed_chapter and guess_chapter:
        same_title = any(_norm_name(ch.title) == _norm_name(guess_chapter) for ch in chapters if ch.course_id == best_course.id)
        if not same_title and guess_course_matches:
            new_chapter_title = guess_chapter[:120]
            course_id = best_course.id
            return {
                "courseId": course_id,
                "newCourseName": "",
                "chapterId": "",
                "newChapterTitle": new_chapter_title,
                "category": category,
                "knowledgePointIds": [],
                "newKnowledgePoints": [guess_chapter[:80]],
                "title": stem[:120] or "未命名资料",
                "scope": "chapter",
            }
    if scope == "chapter":
        if best_ch is None:
            best_ch = next((ch for ch in chapters if ch.course_id == best_course.id), chapters[0])
        matched = [kp.id for kp in chapter_kps.get(best_ch.id, []) if kp.name and kp.name.lower() in lowered]
        if not matched:
            ranked = sorted(
                chapter_kps.get(best_ch.id, []),
                key=lambda kp: len(tokens & _tokens(kp.name or "")),
                reverse=True,
            )
            matched = [kp.id for kp in ranked if len(tokens & _tokens(kp.name or "")) > 0][:1]
        course_id = best_ch.course_id
        chapter_id = best_ch.id
    else:
        course_id = best_course.id if best_course else ""
        chapter_id = ""
        matched = []
    return {
        "courseId": course_id,
        "newCourseName": "",
        "chapterId": chapter_id,
        "newChapterTitle": "",
        "category": category,
        "knowledgePointIds": matched[:3],
        "newKnowledgePoints": [],
        "title": stem[:120] or "未命名资料",
        "scope": scope,
    }


def _llm_assign(db: Session, items: list[dict], courses, chapters, kps, user_id: str = "") -> dict[int, dict]:
    provider = qa_service._resolve_provider(db)
    if isinstance(provider, MockProvider):
        return {}
    provider.timeout = min(float(getattr(provider, "timeout", 60) or 60), 60.0)
    course_text = "\n".join(f"{c.id}|{c.name}" for c in courses) or "（当前还没有课程）"
    chapter_text = "\n".join(f"{ch.id}|{ch.course_id}|{ch.title}" for ch in chapters) or "（当前还没有章节）"
    kp_text = "\n".join(f"{kp.id}|{kp.course_id}|{kp.name}" for kp in kps) or "（当前还没有知识点）"
    file_text = []
    for idx, item in enumerate(items):
        content = re.sub(r"\s+", " ", item.get("content") or "").strip()[:800]
        file_text.append(f"[文件{idx}] 文件名：{item.get('filename')}\n正文节选：{content}")
    prompt = (
        "你是审批与处理 Agent。请根据教师上传文件的文件名和正文，判断每个文件所属课程、章节、资料分类、资料范围，并匹配知识点。\n"
        "要求：\n"
        "1. 优先使用已有课程/章节/知识点 ID，但必须根据文件名中的课程名和章节名判断：如果课程名与现有课程都不匹配（例如文件名是《人工智能导论 第1章 概述》而现有课程是数据结构/操作系统/C++/计算机组成原理），必须填写 newCourseName 和 newChapterTitle 新建课程/章节，禁止硬塞到不相关的现有课程或章节；如果课程名匹配现有课程但章节名是新章节，填写 courseId 和 newChapterTitle；只有现有课程/章节明显匹配时才直接使用现有 ID；\n"
        "2. 资料分类 category 只能是 courseware（课件/PPT）、textbook（课本）或 exercise（习题）；文件名或正文没有明确“课本/教材”或“习题/试卷/题目”线索时默认用 courseware；\n"
        "3. 资料范围 scope 只能是 chapter（按章节）、midterm（期中/半期资料）、final（期末资料）或 course（全课程/整本）；能明确对应某一章节时 scope=chapter；整本课本、跨章节填 course；期中/半期习题或试卷填 midterm；期末习题或试卷填 final；\n"
        "4. 若使用现有课程，填写 courseId；若需要新建课程，courseId 留空并填写 newCourseName（简洁课程名）；\n"
        "5. scope=chapter 时：使用现有章节填写属于该课程的 chapterId；若该课程没有对应章节，chapterId 留空并填写 newChapterTitle（如“第1章 概述”）；若不是 chapter 范围，chapterId 和 newChapterTitle 均留空；\n"
        "6. 新建章节时请给出 newKnowledgePoints（2-5 个本章知识点名称）；使用现有章节时 knowledgePointIds 从已有知识点中选择，最多 3 个；\n"
        "7. title 使用简洁的中文资料标题；无法判断时使用文件名。\n"
        f"已有课程：\n{course_text}\n已有章节：\n{chapter_text}\n已有知识点：\n{kp_text}\n"
        + "\n\n".join(file_text) + "\n"
        '只输出 JSON：{"items":[{"index":0,"courseId":"现有课程ID或空","newCourseName":"新课程名或空",'
        '"chapterId":"现有章节ID或空","newChapterTitle":"新章节名或空","scope":"chapter|midterm|final|course",'
        '"category":"courseware|textbook|exercise","knowledgePointIds":["知识点ID"],"newKnowledgePoints":["知识点名称"],"title":"资料标题"}]}'
    )
    started = time.perf_counter()
    try:
        raw = provider.generate(prompt, max_tokens=1600)
    except Exception as exc:
        log_ai_call(db, user_id, "approval", "upload_classify", provider, started, "error", str(exc))
        return {}
    obj = _parse_agent_json(raw)
    valid = isinstance(obj, dict) and isinstance(obj.get("items"), list)
    log_ai_call(db, user_id, "approval", "upload_classify", provider, started,
                "ok" if valid else "error", "" if valid else "模型返回格式无法解析")
    if not valid:
        return {}
    result = {}
    for row in obj["items"]:
        if not isinstance(row, dict):
            continue
        try:
            idx = int(row.get("index"))
        except Exception:
            continue
        result[idx] = row
    return result


def _norm_name(value: str) -> str:
    return re.sub(r"\s+", "", value or "").lower()


def _find_or_create_course(db: Session, name: str, course_map: dict):
    clean = (name or "").strip()[:80] or "未命名课程"
    norm = _norm_name(clean)
    for c in course_map.values():
        if _norm_name(c.name) == norm:
            return c
    cid = f"C{uuid.uuid4().hex[:6].upper()}"
    while cid in course_map:
        cid = f"C{uuid.uuid4().hex[:6].upper()}"
    course = Course(id=cid, name=clean, description=f"由审批与处理 Agent 根据上传资料自动创建：{clean}", credit=2.0)
    db.add(course)
    db.commit()
    db.refresh(course)
    course_map[course.id] = course
    return course


def _chapter_max_order(db: Session, course_id: str) -> int:
    rows = db.query(Chapter).filter(Chapter.course_id == course_id).all()
    return max([c.order_no or 0 for c in rows] + [0])


def _find_or_create_chapter(db: Session, course: Course, title: str, chapter_map: dict):
    clean = (title or "").strip()[:128] or "第1章 课程内容"
    norm = _norm_name(clean)
    rows = db.query(Chapter).filter(Chapter.course_id == course.id).all()
    for ch in rows:
        if _norm_name(ch.title) == norm:
            chapter_map[ch.id] = ch
            return ch
    chapter = Chapter(
        id=f"ch_{uuid.uuid4().hex[:10]}",
        course_id=course.id,
        title=clean,
        order_no=_chapter_max_order(db, course.id) + 1,
    )
    db.add(chapter)
    db.commit()
    db.refresh(chapter)
    chapter_map[chapter.id] = chapter
    return chapter


def _find_or_create_kps(db: Session, course: Course, names: list[str], kp_map: dict) -> list[str]:
    existing = db.query(KnowledgePoint).filter(KnowledgePoint.course_id == course.id).all()
    by_name = {_norm_name(kp.name): kp for kp in existing}
    next_order = max([kp.order_no or 0 for kp in existing] + [0]) + 1
    ids = []
    for name in names or []:
        clean = str(name or "").strip()[:100]
        if not clean:
            continue
        found = by_name.get(_norm_name(clean))
        if not found:
            found = KnowledgePoint(
                id=f"kp_{uuid.uuid4().hex[:10]}",
                course_id=course.id,
                name=clean,
                difficulty=2,
                order_no=next_order,
            )
            next_order += 1
            db.add(found)
            db.commit()
            db.refresh(found)
            by_name[_norm_name(clean)] = found
        kp_map[found.id] = found
        ids.append(found.id)
    return ids


def classify_and_create_uploads(db: Session, teacher: User, files: list[dict]):
    if not files:
        raise AppError("请选择要上传的文件", 400)
    courses, chapters, kps, kp_chapter, resources = _catalog(db)
    items = []
    for f in files:
        filename = f.get("filename") or "未命名.txt"
        data = f.get("data") or b""
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
        try:
            content, _ = process_file(ext, data, "")
        except Exception:
            content = ""
        items.append({"filename": filename, "data": data, "content": content})
    llm_rows = _llm_assign(db, items, courses, chapters, kps, teacher.id)
    chapter_map = {ch.id: ch for ch in chapters}
    kp_map = {kp.id: kp for kp in kps}
    created = []
    course_map = {c.id: c for c in courses}
    for idx, item in enumerate(items):
        rule = _rule_assign(item, courses, chapters, kps, kp_chapter, resources)
        row = llm_rows.get(idx) or {}
        rule_is_new_course = bool(rule.get("newCourseName"))
        rule_course = course_map.get(rule.get("courseId") or "")
        llm_new_course = str(row.get("newCourseName") or "").strip()
        if rule_is_new_course:
            # 文件名中的课程名明显不属于现有课程时，以规则识别的新课程名为准
            new_course_name = llm_new_course or rule["newCourseName"]
            course = None
        else:
            course = course_map.get(str(row.get("courseId") or "")) or rule_course
            new_course_name = llm_new_course or (rule.get("newCourseName") or "")
        if course is None and new_course_name:
            course = _find_or_create_course(db, new_course_name, course_map)
        if course is None:
            if course_map:
                course = list(course_map.values())[0]
            else:
                course = _find_or_create_course(db, new_course_name or "未命名课程", course_map)
        rule_chapter = chapter_map.get(rule.get("chapterId") or "") if rule.get("chapterId") else None
        rule_scope = rule.get("scope") or ("chapter" if rule_chapter else "course")
        chapter = None
        scope = rule_scope
        raw_ch = ""
        if row:
            raw_scope = str(row.get("scope") or "").strip()
            raw_ch = str(row.get("chapterId") or "").strip()
            if raw_scope:
                scope = resource_service.normalize_scope(raw_scope, strict=False) or rule_scope
            elif raw_ch:
                scope = "chapter"
            else:
                scope = rule_scope
        if scope == "chapter":
            ch = chapter_map.get(raw_ch)
            if ch and ch.course_id == course.id:
                chapter = ch
            elif rule_chapter and rule_chapter.course_id == course.id:
                chapter = rule_chapter
            if chapter is None:
                chapter_title = str(row.get("newChapterTitle") or "").strip() or rule.get("newChapterTitle") or ""
                if not chapter_title:
                    chapter_title = rule.get("newChapterTitle") or "第1章 课程内容"
                chapter = _find_or_create_chapter(db, course, chapter_title, chapter_map)
                # 更新 rule 里的章节映射，避免后续文件重复创建
                rule["chapterId"] = chapter.id
        else:
            chapter = None
        try:
            category = resource_service.normalize_category(row.get("category") or rule["category"])
        except AppError:
            category = rule["category"]
        kp_ids = [
            str(x) for x in (row.get("knowledgePointIds") or [])
            if str(x) in kp_map and kp_map[str(x)].course_id == course.id
        ]
        if not kp_ids:
            kp_ids = [x for x in rule["knowledgePointIds"] if kp_map.get(x) and kp_map[x].course_id == course.id]
        if not kp_ids:
            new_kp_names = row.get("newKnowledgePoints") or rule.get("newKnowledgePoints") or []
            if not isinstance(new_kp_names, list):
                new_kp_names = [new_kp_names]
            if new_kp_names:
                kp_ids = _find_or_create_kps(db, course, [str(x) for x in new_kp_names][:5], kp_map)
        title = str(row.get("title") or "").strip()[:120] or rule["title"]
        resource = resource_service.create_resource(
            db, teacher, title, chapter.id if chapter else None,
            item["filename"], item["data"], "", kp_ids[:3], category, course.id, scope,
        )
        created.append(resource)
    return created
