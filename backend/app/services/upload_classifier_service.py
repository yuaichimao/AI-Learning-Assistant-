"""审批与处理 Agent 的上传预分类：自动判断文件所属课程、章节、资料分类和知识点。"""
import os
import re
import time
import threading
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.orm import Session, load_only

from app.core.database import SessionLocal
from app.core.errors import AppError
from app.models import Chapter, Course, CourseResource, KnowledgePoint, ResourceKnowledgePoint, User
from app.providers import MockProvider, ProviderError
from app.services import qa_service, resource_service
from app.services.ai_log_service import log_ai_call
from app.services.document_processor import process_file
from app.services.recommend_service import _course_structure, _is_intro_title, _parse_agent_json
from app.services.retrieval_service import STOP_TOKENS, tokenize


def _category_from_text(text: str, stem: str = "") -> str:
    s = (stem or "").lower()
    if any(k in s for k in ("课本", "教材", "教科书", "教师用书", "参考书", "教程")):
        return "textbook"
    if any(k in s for k in ("习题", "练习", "作业", "试题", "试卷", "考卷", "题目", "自测", "参考答案", "测试题", "课后题")):
        return "exercise"
    t = (text or "").lower()
    if any(k in t for k in ("习题", "练习题", "作业题", "试题", "试卷", "考卷", "选择题", "填空题", "简答题", "题目",
                            "自测", "参考答案", "测试题", "课后题", "作业")):
        return "exercise"
    if any(k in t for k in ("教材", "课本", "教科书", "教师用书")):
        return "textbook"
    return "courseware"


def _tokens(text: str) -> set[str]:
    return {x for x in tokenize(text or "") if x not in STOP_TOKENS}


_CREATE_LOCK = threading.RLock()


def _catalog(db: Session):
    courses = db.query(Course).order_by(Course.id).all()
    chapters = db.query(Chapter).order_by(Chapter.course_id, Chapter.order_no, Chapter.id).all()
    kps = db.query(KnowledgePoint).order_by(KnowledgePoint.course_id, KnowledgePoint.order_no, KnowledgePoint.id).all()
    kp_chapter = {}
    for c in courses:
        _, _, mapping = _course_structure(db, c.id)
        kp_chapter.update(mapping)
    resources = db.query(CourseResource).options(
        load_only(CourseResource.id, CourseResource.title, CourseResource.chapter_id)
    ).filter(CourseResource.status == "approved").all()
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

    stem_lower = stem.lower()
    course_scores = {}
    course_name_matched = False
    for c in courses:
        cscore = 0.0
        name = (c.name or "").lower()
        # 课程名或其别名（计组/计算机组成原理S 等）出现在文件名中，或较完整的课程名出现在正文中
        if _course_mentioned(stem, c) or (len(_course_key(c.name)) >= 4 and _course_mentioned(content, c)):
            cscore += 20
            course_name_matched = True
        cscore += len(tokens & _tokens(name)) * 2
        for variant in _course_variants(c):
            cscore += len(tokens & _tokens(variant)) * 2
        cscore += len(tokens & _tokens(c.description or "")) * 0.3
        course_scores[c.id] = cscore
    for ch in chapters:
        if ch.course_id in course_scores:
            course_scores[ch.course_id] += chapter_scores.get(ch.id, 0) * 0.4
    best_course = max(courses, key=lambda c: course_scores.get(c.id, 0)) if courses else None
    category = _category_from_text(text, stem)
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
    # 文件名含“课程名 + 第X章”结构时，以课程名是否匹配现有课程作为新课程判断依据
    parsed_chapter = "match" in locals() and match is not None
    guess_course_key = _course_key(guess_course)
    guess_course_matches = any(
        guess_course_key and _course_key(c.name) == guess_course_key
        for c in courses
    )
    strong_chapter_hit = any(
        (ch.title or "") and len(ch.title or "") >= 4 and (ch.title or "").lower() in lowered
        for ch in chapters
    )
    # 中文知识点名常见 3 字（如“线性表”），文件名或正文明确出现即算强命中，避免被误判为新课程
    strong_kp_hit = any(
        (kp.name or "") and len(kp.name or "") >= 3 and (kp.name or "").lower() in lowered
        for kp in kps
    )
    new_course = (not courses) or (parsed_chapter and not guess_course_matches) or (
        not parsed_chapter and not course_name_matched and not strong_chapter_hit and not strong_kp_hit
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
        "knowledgePointIds": matched[:5],
        "newKnowledgePoints": [],
        "title": stem[:120] or "未命名资料",
        "scope": scope,
    }


def _build_classify_prompt(course_text: str, chapter_text: str, kp_text: str, indexed_items: list) -> str:
    file_text = []
    for local_idx, (_, item) in enumerate(indexed_items):
        content = re.sub(r"\s+", " ", item.get("content") or "").strip()[:800]
        file_text.append(f"[文件{local_idx}] 文件名：{item.get('filename')}\n正文节选：{content}")
    return (
        "你是审批与处理 Agent。请根据教师上传文件的文件名和正文，判断每个文件所属课程、章节、资料分类、资料范围，并匹配知识点。\n"
        "要求：\n"
        "1. 先判断文件是否属于现有课程：只有文件名或正文中明确出现现有课程名称（如 C++程序设计、操作系统、数据结构、计算机组成原理）且内容确实对应时，才使用该课程 courseId；正文只是出现个别相同术语（如“系统”“处理”“结构”）不算匹配。对于现有课程目录中没有的新课程（如数字图像处理、视觉计算等），必须新建课程：courseId 留空并填写 newCourseName；同一批新课程文件必须使用相同的 newCourseName，如果其中有课程概要/课程简介文件，以其中给出的课程名称为准，例如《视觉计算》课程概要对应 newCourseName=“视觉计算”；同一门课的不同写法必须归到已有课程，不要新建重复课程：例如“计组”=“计算机组成原理”、“计算机组成原理S”=“计算机组成原理”、“OS”=“操作系统”、“C++”/“cpp”=“C++程序设计”；如果课程名匹配现有课程但章节名是新章节，填写 courseId 和 newChapterTitle；\n"
        "2. 资料分类 category 只能是 courseware（课件/PPT）、textbook（课本）或 exercise（习题）；文件名或正文明确为“教材/课本/教科书/教师用书/参考书”时归为 textbook；“习题/试卷/题目/自测题/参考答案/作业”归为 exercise；没有明确线索时默认用 courseware；\n"
        "3. 资料范围 scope 只能是 chapter（按章节）、midterm（期中/半期资料）、final（期末资料）或 course（全课程/整本）；能明确对应某一章节时 scope=chapter；整本课本、跨章节填 course；期中/半期习题或试卷填 midterm；期末习题或试卷填 final；\n"
        "4. 若使用现有课程，填写 courseId；若需要新建课程，courseId 留空并填写 newCourseName（简洁课程名）；\n"
        "5. scope=chapter 时：使用现有章节填写属于该课程的 chapterId；若该课程没有对应章节，chapterId 留空并填写 newChapterTitle（如“第1章 概述”）；若不是 chapter 范围，chapterId 和 newChapterTitle 均留空；已有章节的课程中，自测题、习题、参考答案或无法明确对应新章节的资料，应尽量按正文主题匹配已有章节，不要为单个文件新建章节；只有确实属于新章节时才填写 newChapterTitle；\n"
        "6. 新建章节时请给出 newKnowledgePoints（2-5 个本章知识点名称）；使用现有章节时 knowledgePointIds 从该章节已有知识点中选择，最多 3 个；若现有章节下没有可用知识点，请在 newKnowledgePoints 中给出 2-5 个本章新知识点；\n"
        "7. title 使用简洁的中文资料标题；无法判断时使用文件名；\n"
        "8. 如果文件名只有章节名或序号主题（如“第3章 指令系统.pptx”“2 数字图像处理基础（一）.pptx”）没有课程名，请从正文中提取课程名填写 newCourseName，不要把章节名当成课程名；同一批属于同一课程的文件应填写相同的 newCourseName；\n"
        "9. newChapterTitle 只写章节主题（如“第1章 概论”“数字图像处理基础（一）”），不要带课程名和文件扩展名；\n"
        "10. 新课程资料如果没有明确章号，也应按文件名序号或主题依次给出 newChapterTitle，不要全部塞到同一个已有课程或同一章节。\n"
        f"已有课程：\n{course_text}\n已有章节：\n{chapter_text}\n已有知识点：\n{kp_text}\n"
        + "\n\n".join(file_text) + "\n"
        '只输出 JSON：{"items":[{"index":0,"courseId":"现有课程ID或空","newCourseName":"新课程名或空",'
        '"chapterId":"现有章节ID或空","newChapterTitle":"新章节名或空","scope":"chapter|midterm|final|course",'
        '"category":"courseware|textbook|exercise","knowledgePointIds":["知识点ID"],"newKnowledgePoints":["知识点名称"],"title":"资料标题"}]}'
    )


def _classify_chunk(indexed_items: list, course_text: str, chapter_text: str, kp_text: str,
                    user_id: str) -> dict[int, dict]:
    worker_db = SessionLocal()
    try:
        provider = qa_service._resolve_provider(worker_db)
        provider.timeout = min(float(getattr(provider, "timeout", 60) or 60), 60.0)
        prompt = _build_classify_prompt(course_text, chapter_text, kp_text, indexed_items)
        started = time.perf_counter()
        last_error = ""
        obj = None
        for attempt in range(2):
            try:
                raw = provider.generate(
                    prompt if attempt == 0 else prompt + "\n只输出一个合法的 JSON 对象，不要输出解释或 Markdown 代码块。",
                    max_tokens=3000,
                )
            except Exception as exc:
                last_error = str(exc)
                break
            obj = _parse_agent_json(raw)
            if isinstance(obj, dict) and isinstance(obj.get("items"), list):
                break
            last_error = "模型返回格式无法解析"
        valid = isinstance(obj, dict) and isinstance(obj.get("items"), list)
        log_ai_call(worker_db, user_id, "approval", "upload_classify", provider, started,
                    "ok" if valid else "error", "" if valid else last_error)
        result = {}
        if valid:
            rows = obj["items"]
            for pos, row in enumerate(rows):
                if not isinstance(row, dict):
                    continue
                try:
                    local_idx = int(row.get("index"))
                except Exception:
                    local_idx = pos
                if not 0 <= local_idx < len(indexed_items):
                    if len(rows) == len(indexed_items):
                        local_idx = pos
                    else:
                        continue
                global_idx = indexed_items[local_idx][0]
                if global_idx not in result:
                    result[global_idx] = row
        return result
    finally:
        worker_db.close()


def _llm_assign(db: Session, items: list[dict], courses, chapters, kps, user_id: str = "",
                indexed_items: list[tuple[int, dict]] | None = None) -> dict[int, dict]:
    provider = qa_service._resolve_provider(db)
    if isinstance(provider, MockProvider):
        return {}
    course_rows = []
    for c in courses:
        alias = _course_alias_label(c)
        course_rows.append(f"{c.id}|{c.name}" + (f"（别名：{alias}）" if alias else ""))
    course_text = "\n".join(course_rows) or "（当前还没有课程）"
    chapter_text = "\n".join(f"{ch.id}|{ch.course_id}|{ch.title}" for ch in chapters) or "（当前还没有章节）"
    kp_text = "\n".join(f"{kp.id}|{kp.course_id}|{kp.name}" for kp in kps) or "（当前还没有知识点）"
    indexed = list(indexed_items) if indexed_items is not None else list(enumerate(items))
    if not indexed:
        return {}
    # 文件较多才分批并发；8 个以内走单次调用，上下文完整、结果更稳定
    chunk_size = 8
    chunks = [indexed[i:i + chunk_size] for i in range(0, len(indexed), chunk_size)] if len(indexed) > chunk_size else [indexed]
    if len(chunks) == 1:
        results = [_classify_chunk(chunks[0], course_text, chapter_text, kp_text, user_id)]
    else:
        with ThreadPoolExecutor(max_workers=min(3, len(chunks))) as pool:
            futures = [
                pool.submit(_classify_chunk, chunk, course_text, chapter_text, kp_text, user_id)
                for chunk in chunks
            ]
            results = [f.result() for f in futures]
    merged: dict[int, dict] = {}
    for part in results:
        merged.update(part)
    return merged


def _norm_name(value: str) -> str:
    return re.sub(r"\s+", "", value or "").lower()

COURSE_ALIASES = {
    "计组": "计算机组成原理",
    "计算机组成原理s": "计算机组成原理",
    "计算机组成": "计算机组成原理",
    "数构": "数据结构",
    "数据结构s": "数据结构",
    "os": "操作系统",
    "操作系统s": "操作系统",
    "cpp": "c++程序设计",
    "c++": "c++程序设计",
    "c++程序设计s": "c++程序设计",
    "c++程序": "c++程序设计",
    "计网": "计算机网络",
    "计算机网络s": "计算机网络",
}


def _course_key(value: str) -> str:
    """把课程名归一成同一个 key：去空格/标点，合并常见简称和末尾 S。"""
    s = _norm_name(value)
    s = re.sub(r"[（）()\[\]【】《》._\-—·:：]", "", s)
    s = re.sub(r"第[0-9一二三四五六七八九十百]+版", "", s)
    s = COURSE_ALIASES.get(s, s)
    if len(s) > 3 and s.endswith("s") and re.search(r"[\u4e00-\u9fff]", s[:-1]):
        base = s[:-1]
        s = COURSE_ALIASES.get(base, base)
    return s


def _contains_token(token: str, text: str) -> bool:
    """ASCII 简称（如 os、cpp）按单词边界匹配，避免 POS/Photoshop 这类误命中。"""
    if not token or not text:
        return False
    raw = (text or "").lower()
    if re.fullmatch(r"[a-z0-9+]+", token):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", raw))
    norm = _norm_name(text)
    return token in norm or token in raw


def _course_variants(course) -> set[str]:
    raw_name = (getattr(course, "name", "") or "").strip()
    canonical = _course_key(raw_name)
    variants = {raw_name.lower(), _norm_name(raw_name), canonical}
    for alias, target in COURSE_ALIASES.items():
        if _course_key(target) == canonical:
            variants.add(alias)
    return {v for v in variants if v}


def _course_mentioned(text: str, course) -> bool:
    raw = (text or "").lower()
    norm = _norm_name(text)
    for v in _course_variants(course):
        if not v:
            continue
        if re.fullmatch(r"[a-z0-9+]+", v):
            if re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", raw):
                return True
        elif v in norm or v in raw:
            return True
    return False


def _course_alias_label(course) -> str:
    raw_key = _course_key(getattr(course, "name", "") or "")
    aliases = []
    for alias, target in COURSE_ALIASES.items():
        if alias != _norm_name(getattr(course, "name", "") or "") and _course_key(target) == raw_key:
            aliases.append(alias)
    return "、".join(dict.fromkeys(aliases))


def _chapter_key(text: str) -> str:
    m = re.search(r"第\s*([0-9一二三四五六七八九十百]+)\s*章", text or "")
    return f"第{m.group(1)}章" if m else ""


_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _chapter_number(text: str) -> int | None:
    m = re.search(r"第\s*([0-9]+|[零一二两三四五六七八九十百]+)\s*章", text or "")
    if not m:
        return None
    s = m.group(1)
    if s.isdigit():
        return int(s)
    if "百" in s:
        left, _, right = s.partition("百")
        return (_CN_NUM.get(left[:1], 1) if left else 1) * 100 + (_chapter_number("第" + right + "章") or 0 if right else 0)
    if "十" in s:
        left, _, right = s.partition("十")
        return (_CN_NUM.get(left[:1], 1) if left else 1) * 10 + (_CN_NUM.get(right[:1], 0) if right else 0)
    return _CN_NUM.get(s[:1])


def _chapter_from_filename(filename: str) -> str:
    stem = re.sub(r"\.[^.]+$", "", filename or "").strip()
    m = re.search(r"(第\s*[0-9一二三四五六七八九十百]+\s*章.*)$", stem)
    return m.group(1).strip()[:120] if m else ""


def _chapter_topic(text: str) -> str:
    s = re.sub(r"第\s*[0-9一二三四五六七八九十百]+\s*章", "", text or "")
    s = re.sub(r"[\s（）()\[\]【】《》._\-—·:：]", "", s).lower()
    s = re.sub(r"(课件|课本|习题|参考答案|答案|资料)$", "", s)
    return s


def _chapter_titles_match(a: str, b: str) -> bool:
    """章节标题匹配：章号相同且主题一致，或去掉“第X章”后主题相同。"""
    na, nb = _norm_name(a), _norm_name(b)
    if na and na == nb:
        return True
    ta, tb = _chapter_topic(a), _chapter_topic(b)
    if ta and tb:
        if ta == tb:
            return True
        if len(ta) >= 2 and len(tb) >= 2 and (ta in tb or tb in ta):
            return True
    ka, kb = _chapter_key(a), _chapter_key(b)
    return bool(ka and kb and ka == kb and (not ta or not tb))


def _title_from_filename(filename: str) -> str:
    stem = re.sub(r"\.[^.]+$", "", filename or "").strip()
    stem = re.sub(r"^\s*\d+\s*[\.、_\-—]?\s*", "", stem).strip()
    return stem[:120]


def _find_existing_course_by_name(name: str, course_map: dict):
    """先做确定性归并：全名、归一化 key、别名/名称包含关系。"""
    clean = (name or "").strip()
    if not clean or not course_map:
        return None
    norm = _norm_name(clean)
    exact = [c for c in course_map.values() if _norm_name(c.name) == norm]
    if exact:
        return exact[0]
    key = _course_key(clean)
    same_key = [c for c in course_map.values() if _course_key(c.name) == key]
    if same_key:
        return sorted(same_key, key=lambda c: (len(c.name or ""), c.id))[0]
    cand = _norm_name(key) or norm
    best, best_score = None, 0.0
    for c in course_map.values():
        for v in _course_variants(c):
            if len(v) < 2:
                continue
            if _contains_token(v, clean) or _contains_token(cand, v):
                score = min(len(v), len(cand)) / max(len(v), len(cand))
                if score > best_score:
                    best, best_score = c, score
    # 至少有两个字是包含关系，允许“计组及其原理”“组成原理”这类写法归到已有课程
    return best if best_score >= 0.25 else None


def _semantic_match_course(db: Session, name: str, context_text: str, course_map: dict, user_id: str = ""):
    """确定性规则没匹配上时，让模型判断新课程名是否其实就是已有课程。"""
    provider = qa_service._resolve_provider(db)
    if isinstance(provider, MockProvider) or not course_map:
        return None
    rows = []
    for c in course_map.values():
        alias = _course_alias_label(c)
        rows.append(f"{c.id}|{c.name}" + (f"（别名：{alias}）" if alias else ""))
    prompt = (
        "你是课程名归并工具。请判断“待判断课程名”是否其实就是下面已有课程中的某一门。"
        "简称、漏字、多字、版次（如第4版）、同义表达都要尽量归到已有课程；只有确实不是已有课程时才判为新课程。\n"
        "请只输出 JSON：{\"matchedCourseId\":\"已有课程ID或空\",\"isNew\":true或false,\"reason\":\"20字以内\"}\n"
        "已有课程：\n" + "\n".join(rows) +
        f"\n待判断课程名：{name}\n文件名和正文节选：{(context_text or '')[:900]}"
    )
    started = time.perf_counter()
    try:
        provider.timeout = min(float(getattr(provider, "timeout", 30) or 30), 20.0)
        raw = provider.generate(prompt, max_tokens=300)
        obj = _parse_agent_json(raw)
        matched = ""
        if isinstance(obj, dict):
            matched = str(obj.get("matchedCourseId") or obj.get("courseId") or "").strip()
        if not matched:
            m = re.search(r'"matchedCourseId"\s*:\s*"([^"]*)"', raw or "")
            if m:
                matched = m.group(1).strip()
        log_ai_call(db, user_id, "approval", "upload_classify", provider, started, "ok", "")
        if matched in course_map:
            return course_map[matched]
        return None
    except Exception as exc:
        log_ai_call(db, user_id, "approval", "upload_classify", provider, started, "error", str(exc))
        return None


def _canonical_new_course_name(name: str) -> str:
    clean = (name or "").strip()[:80] or "未命名课程"
    key = _course_key(clean)
    norm = _norm_name(key)
    best = ""
    for alias, target in COURSE_ALIASES.items():
        if len(alias) >= 2 and _contains_token(alias, clean) and len(alias) > len(best):
            best = alias
    if not best:
        return clean
    target = COURSE_ALIASES[best]
    return "C++程序设计" if target == "c++程序设计" else target


def _find_or_create_course(db: Session, name: str, course_map: dict,
                           context_text: str = "", user_id: str = ""):
    clean = (name or "").strip()[:80] or "未命名课程"
    with _CREATE_LOCK:
        # 多个文件并发上传时，先结束旧读取事务并重新读取课程，避免同时创建同名课程
        try:
            db.rollback()
        except Exception:
            pass
        fresh_courses = db.query(Course).order_by(Course.id).all()
        course_map.clear()
        course_map.update({c.id: c for c in fresh_courses})
        existing = _find_existing_course_by_name(clean, course_map)
        if existing is not None:
            return existing
        matched = _semantic_match_course(db, clean, context_text, course_map, user_id)
        if matched is not None:
            return matched
        cid = f"C{uuid.uuid4().hex[:6].upper()}"
        while cid in course_map:
            cid = f"C{uuid.uuid4().hex[:6].upper()}"
        create_name = _canonical_new_course_name(clean)
        course = Course(id=cid, name=create_name, description=f"由审批与处理 Agent 根据上传资料自动创建：{create_name}", credit=2.0)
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
    course_id = course.id
    norm = _norm_name(clean)
    with _CREATE_LOCK:
        try:
            db.rollback()
        except Exception:
            pass
        rows = db.query(Chapter).filter(Chapter.course_id == course_id).order_by(Chapter.order_no, Chapter.id).all()
        for ch in rows:
            chapter_map[ch.id] = ch
        for ch in rows:
            if _chapter_titles_match(ch.title or "", clean):
                return ch
        num = _chapter_number(clean)
        order_no = num if num is not None else _chapter_max_order(db, course_id) + 1
        chapter = Chapter(
            id=f"ch_{uuid.uuid4().hex[:10]}",
            course_id=course_id,
            title=clean,
            order_no=order_no,
        )
        db.add(chapter)
        db.commit()
        db.refresh(chapter)
        chapter_map[chapter.id] = chapter
        return chapter


def _find_or_create_kps(db: Session, course: Course, names: list[str], kp_map: dict) -> list[str]:
    course_id = course.id
    ids = []
    with _CREATE_LOCK:
        for name in names or []:
            clean = str(name or "").strip()[:100]
            if not clean:
                continue
            try:
                db.rollback()
            except Exception:
                pass
            existing = db.query(KnowledgePoint).filter(KnowledgePoint.course_id == course_id).all()
            found = next((kp for kp in existing if _norm_name(kp.name) == _norm_name(clean)), None)
            if not found:
                next_order = max([kp.order_no or 0 for kp in existing] + [0]) + 1
                found = KnowledgePoint(
                    id=f"kp_{uuid.uuid4().hex[:10]}",
                    course_id=course_id,
                    name=clean,
                    difficulty=2,
                    order_no=next_order,
                )
                db.add(found)
                db.commit()
                db.refresh(found)
            kp_map[found.id] = found
            ids.append(found.id)
    return ids


def _rule_confident(rule: dict, courses, chapters, item: dict) -> bool:
    """规则可确定归属的文件不再调用分类模型：文件名必须明确给出课程、章节/整本范围和资料分类。"""
    course_id = rule.get("courseId") or ""
    if not course_id or rule.get("newCourseName") or rule.get("newChapterTitle"):
        return False
    course = next((c for c in courses if c.id == course_id), None)
    if not course:
        return False
    filename = item.get("filename") or ""
    stem = re.sub(r"\.[^.]+$", "", filename).strip()
    lower = stem.lower()
    category = rule.get("category") or "courseware"
    if category == "textbook":
        cat_ok = any(k in lower for k in ("课本", "教材", "教科书", "教师用书", "参考书", "整本", "全书"))
    elif category == "exercise":
        cat_ok = any(k in lower for k in ("习题", "练习", "作业", "答案", "自测", "测试", "试卷", "题目", "课后"))
    else:
        cat_ok = any(k in lower for k in ("课件", "ppt", "讲义", "幻灯片")) or filename.lower().endswith(".pptx")
    if not cat_ok:
        return False
    chapter_id = rule.get("chapterId") or ""
    if chapter_id:
        chapter = next((c for c in chapters if c.id == chapter_id), None)
        if not chapter or chapter.course_id != course.id:
            return False
        if (chapter.title or "").lower() in lower:
            return True
        file_chapter = _chapter_from_filename(filename)
        return bool(file_chapter and _chapter_titles_match(chapter.title or "", file_chapter))
    if (rule.get("scope") or "chapter") in {"course", "midterm", "final"}:
        name = _norm_name(course.name)
        return bool(name and name in _norm_name(stem))
    return False


_CLASSIFY_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="upload-classify")
_APPROVAL_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="upload-approve")


def _process_uploaded_resource(resource_id: str, teacher_id: str) -> None:
    """单个文件一路：分类完成后立刻交给 3 路审批池。"""
    db = SessionLocal()
    ready = False
    try:
        teacher = db.get(User, teacher_id)
        r = db.get(CourseResource, resource_id)
        if teacher and r and not (r.course_id or ""):
            data = b""
            if r.file_path and os.path.isfile(r.file_path):
                try:
                    with open(r.file_path, "rb") as fh:
                        data = fh.read()
                except OSError:
                    data = b""
            filename = f"{r.title}.{r.file_type or 'txt'}"
            try:
                classify_and_create_uploads(
                    db, teacher,
                    [{"filename": filename, "data": data, "content": ""}],
                    existing_resources=[r],
                )
            except Exception:
                pass
            db.expire_all()
            r = db.get(CourseResource, resource_id)
            ready = bool(r and r.course_id)
    finally:
        db.close()
    if ready:
        _APPROVAL_POOL.submit(_approve_uploaded_resource, resource_id, teacher_id)


def _approve_uploaded_resource(resource_id: str, teacher_id: str) -> None:
    try:
        from app.services import approval_process_service
        approval_process_service.auto_review_resources([resource_id], teacher_id)
    except Exception:
        pass


def submit_upload_processing(resource_ids: list[str], teacher_id: str) -> None:
    for rid in (resource_ids or []):
        if rid:
            _CLASSIFY_POOL.submit(_process_uploaded_resource, rid, teacher_id)


def classify_and_create_uploads(db: Session, teacher: User, files: list[dict],
                                 existing_resources: list[CourseResource] | None = None):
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
    rules = [_rule_assign(item, courses, chapters, kps, kp_chapter, resources) for item in items]
    confident = [_rule_confident(rules[idx], courses, chapters, item) for idx, item in enumerate(items)]
    uncertain_items = [(idx, item) for idx, item in enumerate(items) if not confident[idx]]
    llm_rows = _llm_assign(db, [], courses, chapters, kps, teacher.id, indexed_items=uncertain_items) if uncertain_items else {}
    chapter_map = {ch.id: ch for ch in chapters}
    kp_map = {kp.id: kp for kp in kps}
    chapter_kps = defaultdict(list)
    for kp in kps:
        chapter_kps[kp_chapter.get(kp.id, "")].append(kp)
    created = []
    course_map = {c.id: c for c in courses}
    existing_course_names = {_course_key(c.name) for c in courses}
    new_name_counts = defaultdict(int)
    for row in llm_rows.values():
        if isinstance(row, dict):
            name = str(row.get("newCourseName") or "").strip()
            if name and _find_existing_course_by_name(name, course_map) is None:
                new_name_counts[name] += 1
    batch_new_course = max(new_name_counts, key=new_name_counts.get) if new_name_counts else ""
    for idx, item in enumerate(items):
        rule = rules[idx]
        row = llm_rows.get(idx) or {}
        rule_is_new_course = bool(rule.get("newCourseName"))
        rule_course = course_map.get(rule.get("courseId") or "")
        llm_new_course = str(row.get("newCourseName") or "").strip()
        llm_course = course_map.get(str(row.get("courseId") or ""))
        if batch_new_course and (not llm_new_course or _course_key(llm_new_course) in existing_course_names):
            llm_new_course = batch_new_course
        # 同一批文件里模型已判断出新课，但个别文件又被塞进现有课程时，以新课名为准
        if llm_course and batch_new_course and batch_new_course != llm_course.name:
            text = f"{item.get('filename') or ''}\n{(item.get('content') or '')[:5000]}".lower()
            if (llm_course.name or "").lower() not in text:
                llm_course = None
                llm_new_course = batch_new_course
        if llm_course:
            course = llm_course
            new_course_name = ""
        elif rule_is_new_course:
            # 文件名中的课程名明显不属于现有课程时，以规则识别的新课程名为准
            new_course_name = llm_new_course or batch_new_course or rule["newCourseName"]
            course = None
        else:
            course = rule_course
            new_course_name = llm_new_course or batch_new_course or (rule.get("newCourseName") or "")
        context_text = f"{item.get('filename') or ''}\n{(item.get('content') or '')[:900]}"
        if course is None and new_course_name:
            course = _find_or_create_course(db, new_course_name, course_map,
                                            context_text=context_text, user_id=teacher.id)
        if course is None:
            if course_map:
                course = list(course_map.values())[0]
            else:
                course = _find_or_create_course(db, new_course_name or "未命名课程", course_map,
                                                context_text=context_text, user_id=teacher.id)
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
        try:
            category = resource_service.normalize_category(row.get("category") or rule["category"])
        except AppError:
            category = rule["category"]
        stem_lower = item["filename"].lower()
        if any(k in stem_lower for k in ("课本", "教材", "教科书", "教师用书", "参考书")):
            category = "textbook"
        elif any(k in stem_lower for k in ("习题", "自测", "参考答案", "测试题", "试卷", "题目", "课后题")):
            category = "exercise"
        if scope == "chapter":
            file_chapter = _chapter_from_filename(item["filename"])
            file_key = _chapter_key(file_chapter)
            ch = chapter_map.get(raw_ch)
            if file_chapter and ch and not _chapter_titles_match(ch.title or "", file_chapter):
                # 模型选中的现有章节与文件名中的章节标题不一致时（章号相同但主题不同也算不一致），以文件名为准
                ch = None
            if ch and ch.course_id == course.id:
                chapter = ch
            elif file_chapter:
                chapter = next(
                    (c for c in chapter_map.values()
                     if c.course_id == course.id and _chapter_titles_match(c.title or "", file_chapter)),
                    None,
                )
            if chapter is None and rule_chapter and rule_chapter.course_id == course.id:
                if not file_chapter or _chapter_titles_match(rule_chapter.title or "", file_chapter):
                    chapter = rule_chapter
            if chapter is None:
                existing_course_chapters = [c for c in chapter_map.values() if c.course_id == course.id]
                file_title = _title_from_filename(item["filename"])
                row_ch_title = str(row.get("newChapterTitle") or "").strip()
                explicit_chapter = bool(file_chapter) or bool(re.search(r"第\s*[0-9一二三四五六七八九十百]+\s*章", row_ch_title))
                if existing_course_chapters and not explicit_chapter:
                    # 已有章节的课程中，自测题/习题/课本等单个文件不能随意变成新章节：
                    # 优先按正文主题匹配已有章节；模型明确给出不同的新章节名时才新建
                    if row_ch_title and row_ch_title != file_title and row_ch_title != str(row.get("title") or "").strip():
                        chapter = _find_or_create_chapter(db, course, row_ch_title, chapter_map)
                    else:
                        text = f"{item['filename']}\n{(item.get('content') or '')[:5000]}".lower()
                        tokens = _tokens(text)
                        best_chapter, best_score = None, 0.0
                        for candidate in existing_course_chapters:
                            score = 0.0
                            title_text = (candidate.title or "").lower()
                            if title_text and title_text in text:
                                score += 10
                            score += len(tokens & _tokens(title_text)) * 2
                            for kp in chapter_kps.get(candidate.id, []):
                                name = (kp.name or "").lower()
                                if name and name in text:
                                    score += 5
                                score += len(tokens & _tokens(name))
                            if score > best_score:
                                best_chapter, best_score = candidate, score
                        chapter = best_chapter or existing_course_chapters[0]
                else:
                    chapter_title = (
                        file_chapter
                        or row_ch_title
                        or file_title
                        or rule.get("newChapterTitle")
                        or "第1章 课程内容"
                    )
                    chapter = _find_or_create_chapter(db, course, chapter_title, chapter_map)
                # 更新 rule 里的章节映射，避免后续文件重复创建
                rule["chapterId"] = chapter.id
        else:
            chapter = None
        # 课程说明/前言等说明章节不参与学习路径，也不创建或关联知识点
        kp_ids = []
        if not (chapter is not None and _is_intro_title(chapter.title or "")):
            # 知识点必须落在资源所属章节内；新章节或空章节不能用别的章节知识点凑数
            if chapter is not None:
                allowed_kp_ids = {kp.id for kp in chapter_kps.get(chapter.id, [])}
            else:
                allowed_kp_ids = {kp.id for kp in kps}

            def _kp_ok(value) -> bool:
                kp = kp_map.get(str(value))
                return bool(kp and kp.course_id == course.id and kp.id in allowed_kp_ids)

            kp_ids = [str(x) for x in (row.get("knowledgePointIds") or []) if _kp_ok(x)]
            if not kp_ids:
                kp_ids = [x for x in rule["knowledgePointIds"] if _kp_ok(x)]
            if not kp_ids:
                new_kp_names = row.get("newKnowledgePoints") or rule.get("newKnowledgePoints") or []
                if not isinstance(new_kp_names, list):
                    new_kp_names = [new_kp_names]
                if new_kp_names:
                    kp_ids = _find_or_create_kps(db, course, [str(x) for x in new_kp_names][:5], kp_map)
        title = str(row.get("title") or "").strip()[:120] or rule["title"]
        if existing_resources is not None and idx < len(existing_resources) and existing_resources[idx] is not None:
            resource = existing_resources[idx]
            resource.title = title
            resource.category = category
            resource.scope = scope
            resource.course_id = course.id
            resource.chapter_id = chapter.id if chapter else None
            resource.chapter = chapter
            resource.content = item.get("content") or ""
            db.query(ResourceKnowledgePoint).filter(
                ResourceKnowledgePoint.resource_id == resource.id
            ).delete(synchronize_session=False)
            for kp_id in kp_ids[:5]:
                db.add(ResourceKnowledgePoint(resource_id=resource.id, knowledge_point_id=kp_id))
            db.commit()
            db.refresh(resource)
        else:
            resource = resource_service.create_resource(
                db, teacher, title, chapter.id if chapter else None,
                item["filename"], item["data"], item.get("content") or "", kp_ids[:5], category, course.id, scope,
                preprocessed=True,
            )
        created.append(resource)
    return created
