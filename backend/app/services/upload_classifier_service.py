"""审批与处理 Agent 的上传预分类：自动判断文件所属课程、章节、资料分类和知识点。"""
import re
import time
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
    text = stem + "\n" + content[:5000]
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

    # 课程级匹配（整本课本/跨章节资料使用）
    course_scores = {}
    for c in courses:
        cscore = 0.0
        name = (c.name or "").lower()
        if name and name in lowered:
            cscore += 20
        cscore += len(tokens & _tokens(name)) * 2
        cscore += len(tokens & _tokens(c.description or "")) * 0.3
        course_scores[c.id] = cscore
    for ch in chapters:
        if ch.course_id in course_scores:
            course_scores[ch.course_id] += chapter_scores.get(ch.id, 0) * 0.4
    best_course = max(courses, key=lambda c: course_scores.get(c.id, 0))
    category = _category_from_text(text)
    stem_lower = stem.lower()
    explicit_whole = ("整本", "全书", "完整版", "教材全")
    chapter_named_in_stem = any(
        ((ch.title or "").lower() in lowered) or
        any(kp.name and kp.name.lower() in stem_lower for kp in chapter_kps.get(ch.id, []))
        for ch in chapters
    )
    if any(k in stem_lower for k in ("期末", "期末试卷", "期末考试", "期末习题", "期末复习")):
        exam_scope = "final"
    elif any(k in stem_lower for k in ("期中", "半期", "期中试卷", "期中考试", "期中习题", "半期习题")):
        exam_scope = "midterm"
    else:
        exam_scope = ""
    whole_book = not exam_scope and (
        any(k in stem_lower for k in explicit_whole) or (
            any(k in stem_lower for k in ("课本", "教科书")) and not chapter_named_in_stem
        )
    )
    if (exam_scope or whole_book) and best_ch is None:
        best_course = max(courses, key=lambda c: course_scores.get(c.id, 0))
    elif not exam_scope and not whole_book and best_ch is not None:
        best_course = next((c for c in courses if c.id == best_ch.course_id), best_course)

    if exam_scope or whole_book:
        scope = exam_scope or "course"
        course = best_course
        if best_ch is not None and best_ch.course_id == best_course.id and not exam_scope:
            # 整本资料若正文明显只匹配某一课程，则保留该课程
            pass
        matched = [kp.id for kp in kps if kp.course_id == course.id and kp.name and kp.name.lower() in lowered][:3]
        return {
            "courseId": course.id,
            "chapterId": "",
            "category": category,
            "knowledgePointIds": matched[:3] if scope == "course" else [],
            "title": stem[:120] or "未命名资料",
            "scope": scope,
        }

    if not best_ch:
        best_ch = next((ch for ch in chapters if ch.course_id == best_course.id), chapters[0])
    matched = [kp.id for kp in chapter_kps.get(best_ch.id, []) if kp.name and kp.name.lower() in lowered]
    if not matched:
        ranked = sorted(
            chapter_kps.get(best_ch.id, []),
            key=lambda kp: len(tokens & _tokens(kp.name or "")),
            reverse=True,
        )
        matched = [kp.id for kp in ranked if len(tokens & _tokens(kp.name or "")) > 0][:1]
    return {
        "courseId": best_ch.course_id,
        "chapterId": best_ch.id,
        "category": category,
        "knowledgePointIds": matched[:3],
        "title": stem[:120] or "未命名资料",
        "scope": "chapter",
    }

def _llm_assign(db: Session, items: list[dict], courses, chapters, kps, user_id: str = "") -> dict[int, dict]:
    provider = qa_service._resolve_provider(db)
    if isinstance(provider, MockProvider):
        return {}
    provider.timeout = min(float(getattr(provider, "timeout", 60) or 60), 60.0)
    course_text = "\n".join(f"{c.id}|{c.name}" for c in courses)
    chapter_text = "\n".join(f"{ch.id}|{ch.course_id}|{ch.title}" for ch in chapters)
    kp_text = "\n".join(f"{kp.id}|{kp.course_id}|{kp.name}" for kp in kps)
    file_text = []
    for idx, item in enumerate(items):
        content = re.sub(r"\s+", " ", item.get("content") or "").strip()[:700]
        file_text.append(f"[文件{idx}] 文件名：{item.get('filename')}\n正文节选：{content}")
    prompt = (
        "你是审批与处理 Agent。请根据教师上传文件的文件名和正文，判断每个文件所属课程、章节、资料分类，并匹配本章知识点。\n"
        "要求：\n"
        "1. 只能从下面给出的课程、章节、知识点列表中选择 ID，不得编造；\n"
        "2. 资料分类只能是 courseware（课件/PPT）、textbook（课本）或 exercise（习题）；\n"
        "3. 资料范围 scope 只能是 chapter（按章节）、midterm（期中/半期资料）、final（期末资料）或 course（全课程/整本）；能明确对应某一章节时 scope=chapter 并填写属于该课程的 chapterId；整本课本、跨章节填 scope=course；期中/半期习题或试卷填 midterm；期末习题或试卷填 final；非 chapter 时 chapterId 填 \"\"；每个文件必须给出 courseId；knowledgePointIds 必须属于该课程，最多 3 个；\n"
        "4. title 使用简洁的中文资料标题；无法判断时使用文件名。\n"
        f"课程：\n{course_text}\n章节：\n{chapter_text}\n知识点：\n{kp_text}\n"
        + "\n\n".join(file_text) + "\n"
        '只输出 JSON：{"items":[{"index":0,"courseId":"课程ID","chapterId":"章节ID或空字符串","scope":"chapter|midterm|final|course","category":"exercise",'
        '"knowledgePointIds":["知识点ID"],"title":"资料标题"}]}'
    )
    started = time.perf_counter()
    try:
        raw = provider.generate(prompt, max_tokens=1200)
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


def classify_and_create_uploads(db: Session, teacher: User, files: list[dict]):
    if not files:
        raise AppError("请选择要上传的文件", 400)
    courses, chapters, kps, kp_chapter, resources = _catalog(db)
    if not chapters:
        raise AppError("系统中还没有课程章节，请先新增课程和章节", 400)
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
        rule_course = course_map.get(rule["courseId"]) or courses[0]
        course = course_map.get(str(row.get("courseId") or "")) or rule_course
        rule_chapter = chapter_map.get(rule["chapterId"]) if rule["chapterId"] else None
        rule_scope = rule.get("scope") or ("chapter" if rule_chapter else "course")
        chapter = None
        scope = rule_scope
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
            else:
                chapter = None
        else:
            scope = rule_scope
            if scope == "chapter" and rule_chapter and rule_chapter.course_id == course.id:
                chapter = rule_chapter
        if scope == "chapter" and not chapter and rule_chapter and rule_chapter.course_id == course.id:
            chapter = rule_chapter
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
        title = str(row.get("title") or "").strip()[:120] or rule["title"]
        resource = resource_service.create_resource(
            db, teacher, title, chapter.id if chapter else None,
            item["filename"], item["data"], "", kp_ids[:3], category, course.id, scope,
        )
        created.append(resource)
    return created
