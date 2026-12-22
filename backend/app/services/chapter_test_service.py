"""章节测试：生成试题、学生学习提交、路径推荐 Agent 评阅并生成批改 HTML。"""
import html
import json
import re
import time
import uuid

import httpx
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Chapter, ChapterTest, CourseResource, User, now
from app.providers import MockProvider, ProviderError
from app.services import qa_service
from app.services.ai_log_service import log_ai_call
from app.services.recommend_service import _chapter_points, _parse_agent_json
from app.services.retrieval_service import STOP_TOKENS, tokenize

TYPE_TEXT = {"choice": "选择题", "fill": "填空题", "short": "简答题"}
TYPE_SCORE = {"choice": 10, "fill": 10, "short": 20}


def _tavily_search(db: Session, query: str) -> tuple[list[dict], str]:
    from app.core.bootstrap import current_web_search_runtime
    runtime = current_web_search_runtime(db)
    if not runtime["enabled"] or not runtime["api_key"]:
        return [], "not_configured"
    try:
        resp = httpx.post(
            runtime["base_url"],
            json={"api_key": runtime["api_key"], "query": query, "search_depth": "basic", "max_results": 4},
            timeout=12.0,
        )
        resp.raise_for_status()
        results = []
        for item in resp.json().get("results", []):
            if item.get("url"):
                results.append({"title": item.get("title") or item.get("url"),
                                "url": item.get("url"), "content": (item.get("content") or "")[:500]})
        return results[:4], "ok"
    except Exception:
        return [], "failed"


def _material_context(db: Session, chapter: Chapter) -> tuple[str, list[CourseResource]]:
    resources = db.query(CourseResource).filter(
        or_(
            CourseResource.chapter_id == chapter.id,
            and_(CourseResource.chapter_id.is_(None), CourseResource.course_id == chapter.course_id, CourseResource.scope == "course"),
        ),
        CourseResource.status == "approved",
    ).order_by(CourseResource.created_at).all()
    parts = []
    for cat, label in (("courseware", "课件"), ("textbook", "课本"), ("exercise", "习题")):
        cat_parts = []
        used = 0
        for r in resources:
            if (r.category or "courseware") != cat:
                continue
            content = re.sub(r"\s+", " ", r.content or "").strip()
            if not content:
                continue
            budget = 1100 - used
            if budget <= 0:
                break
            snippet = content[:min(budget, 900)]
            cat_parts.append("【" + label + "：" + r.title + "】" + "\n" + snippet)
            used += len(snippet)
        if cat_parts:
            parts.append(("\n""\n").join(cat_parts))
    return ("\n""\n").join(parts)[:3200], resources

def _pick_snippet(material: str, kp_name: str = "") -> str:
    lines = [re.sub(r"\s+", " ", line).strip() for line in (material or "").splitlines()
             if line.strip() and not line.strip().startswith("【")]
    if kp_name:
        for line in lines:
            if kp_name in line and len(line) >= 8:
                return line[:150]
    for line in lines:
        if len(line) >= 15:
            return line[:150]
    return ""


def _fallback_questions(chapter: Chapter, points, material: str) -> list[dict]:
    p1 = points[0]
    p2 = points[1] if len(points) > 1 else p1
    snippet1 = _pick_snippet(material, p1.name)
    snippet2 = _pick_snippet(material, p2.name)
    correct_text = snippet2 or f"围绕「{p2.name}」的概念、性质和应用展开"
    choice1 = {
        "type": "choice",
        "knowledgePointId": p1.id, "knowledgePointName": p1.name,
        "question": f"本章「{chapter.title}」中，下列哪项属于本章需要重点学习的知识点？",
        "options": [
            {"value": "A", "text": p1.name},
            {"value": "B", "text": "与本章无关的课外娱乐活动"},
            {"value": "C", "text": "其他课程中未出现的无关内容"},
            {"value": "D", "text": "校园生活与社团安排"},
        ],
        "answer": "A",
        "referenceAnswer": f"A. {p1.name}",
        "explanation": f"「{p1.name}」是本章列出的学习知识点。",
    }
    choice2 = {
        "type": "choice",
        "knowledgePointId": p2.id, "knowledgePointName": p2.name,
        "question": f"根据本章课程资料，下列关于「{p2.name}」的描述哪项更符合本章内容？",
        "options": [
            {"value": "A", "text": "「" + p2.name + "」与本章课程资料无关"},
            {"value": "B", "text": correct_text[:120]},
            {"value": "C", "text": "学习「" + p2.name + "」不需要理解基本概念"},
            {"value": "D", "text": "「" + p2.name + "」只用于课外活动"},
        ],
        "answer": "B",
        "referenceAnswer": f"B. {correct_text[:120]}",
        "explanation": "应依据本章课件、课本或习题资料理解该知识点。",
    }
    fill_question = f"本章课程资料中，需要重点掌握的知识点之一是「________」。"
    if snippet1 and p1.name in snippet1:
        fill_question = snippet1.replace(p1.name, "________", 1)
    fill1 = {
        "type": "fill",
        "knowledgePointId": p1.id, "knowledgePointName": p1.name,
        "question": fill_question,
        "referenceAnswer": p1.name,
        "explanation": f"本章知识点包括「{p1.name}」。",
    }
    if len(points) > 1 and snippet2 and p2.name in snippet2:
        fill_q2 = snippet2.replace(p2.name, "________", 1)
        fill_ans2 = p2.name
    else:
        fill_q2 = f"本章的章节标题是《________》。"
        fill_ans2 = chapter.title
    fill2 = {
        "type": "fill",
        "knowledgePointId": (p2.id if len(points) > 1 else p1.id),
        "knowledgePointName": (p2.name if len(points) > 1 else p1.name),
        "question": fill_q2,
        "referenceAnswer": fill_ans2,
        "explanation": "答案来自本章课程资料或章节标题。",
    }
    short1 = {
        "type": "short",
        "knowledgePointId": p1.id, "knowledgePointName": p1.name,
        "question": f"结合本章课程资料，简述「{p1.name}」的核心概念和主要应用（或性质）。",
        "referenceAnswer": snippet1 or f"参考课程资料中关于「{p1.name}」的讲解，说明其核心概念、关键步骤或性质以及应用场景。",
        "keyPoints": ["核心概念", "关键步骤或性质", "应用场景"],
        "explanation": "答题时应围绕课程资料中的概念、性质或应用展开，避免只写名称。",
    }
    return [choice1, choice2, fill1, fill2, short1]


def _normalize_question_type(value) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"choice", "single", "单选", "选择题", "选择"}:
        return "choice"
    if raw in {"fill", "blank", "填空", "填空题"}:
        return "fill"
    if raw in {"short", "essay", "简答", "简答题", "问答", "问答题"}:
        return "short"
    return ""


def _normalize_questions(raw_questions, fallback: list[dict], points=None) -> list[dict]:
    normalized = []
    points = points or []
    point_map = {p.id: p for p in points}
    raw_list = raw_questions if isinstance(raw_questions, list) else []
    for raw_idx, item in enumerate(raw_list[:8]):
        if not isinstance(item, dict):
            continue
        qtype = _normalize_question_type(item.get("type"))
        question = str(item.get("question") or item.get("stem") or "").strip()
        if not qtype or not question:
            continue
        explanation = str(item.get("explanation") or item.get("analysis") or "").strip()[:600]
        kp = point_map.get(str(item.get("knowledgePointId") or item.get("knowledgePoint") or "").strip())
        if kp is None:
            kp_name = str(item.get("knowledgePointName") or "").strip()
            kp = next((p for p in points if kp_name and p.name == kp_name), None)
        if kp is None:
            kp = next((p for p in points if p.name and p.name in question), None)
        if kp is None and points:
            kp = points[raw_idx % len(points)]
        kp_fields = {"knowledgePointId": kp.id if kp else "", "knowledgePointName": kp.name if kp else ""}
        if qtype == "choice":
            opts = []
            for idx, opt in enumerate(item.get("options") or []):
                if isinstance(opt, dict):
                    val = str(opt.get("value") or opt.get("label") or chr(65 + idx)).strip().upper()[:1]
                    text = str(opt.get("text") or opt.get("content") or "").strip()
                else:
                    s = str(opt).strip()
                    m = re.match(r"^([A-Da-d])[\.、:：\)]\s*(.*)$", s)
                    val = m.group(1).upper() if m else chr(65 + idx)
                    text = (m.group(2) if m else s).strip()
                if text:
                    opts.append({"value": val, "text": text[:200]})
            if len(opts) < 2:
                continue
            raw_ans = str(item.get("answer") or item.get("referenceAnswer") or "").strip()
            ans_val = raw_ans[0].upper() if re.match(r"^[A-Da-d]($|[\.、:：\)\s])", raw_ans) else ""
            if ans_val not in {o["value"] for o in opts}:
                found = next((o for o in opts if raw_ans and (raw_ans in o["text"] or o["text"] in raw_ans)), None)
                ans_val = found["value"] if found else opts[0]["value"]
            ref = str(item.get("referenceAnswer") or "").strip()
            if not ref:
                ref = next((f'{o["value"]}. {o["text"]}' for o in opts if o["value"] == ans_val), ans_val)
            normalized.append({
                **kp_fields,
                "type": "choice", "question": question[:500], "options": opts,
                "answer": ans_val, "referenceAnswer": ref[:700],
                "explanation": explanation or "请对照课程资料理解正确选项。",
            })
        elif qtype == "fill":
            ref = item.get("referenceAnswer") or item.get("answer") or ""
            if isinstance(ref, list):
                ref = "；".join(str(x).strip() for x in ref if str(x).strip())
            ref = str(ref).strip()
            if not ref:
                continue
            normalized.append({
                **kp_fields,
                "type": "fill", "question": question[:500], "referenceAnswer": ref[:500],
                "explanation": explanation or "答案应填写课程资料中的关键词或结论。",
            })
        else:
            ref = item.get("referenceAnswer") or item.get("answer") or ""
            if isinstance(ref, list):
                ref = "；".join(str(x).strip() for x in ref if str(x).strip())
            ref = str(ref).strip() or "结合课程资料说明概念、关键步骤和应用。"
            key_points = item.get("keyPoints") or item.get("key_points") or []
            if isinstance(key_points, str):
                key_points = [key_points]
            normalized.append({
                **kp_fields,
                "type": "short", "question": question[:500], "referenceAnswer": ref[:1000],
                "keyPoints": [str(x).strip()[:120] for x in key_points if str(x).strip()][:5],
                "explanation": explanation or "按参考要点作答，意思相近即可。",
            })
    if not normalized:
        normalized = [dict(q) for q in fallback]
    elif len(normalized) < 3:
        normalized += [dict(q) for q in fallback[:5 - len(normalized)]]
    return _finalize_questions(normalized)


def _finalize_questions(questions: list[dict]) -> list[dict]:
    out = []
    for idx, q in enumerate(questions[:8], start=1):
        qtype = q.get("type") if q.get("type") in TYPE_TEXT else "short"
        out.append({
            "id": f"q{idx}",
            "type": qtype,
            "typeText": TYPE_TEXT[qtype],
            "question": str(q.get("question") or "").strip(),
            "knowledgePointId": str(q.get("knowledgePointId") or ""),
            "knowledgePointName": str(q.get("knowledgePointName") or ""),
            "options": q.get("options") if qtype == "choice" else None,
            "answer": q.get("answer", ""),
            "referenceAnswer": str(q.get("referenceAnswer") or "").strip(),
            "explanation": str(q.get("explanation") or "").strip(),
            "keyPoints": q.get("keyPoints") or [],
            "maxScore": TYPE_SCORE[qtype],
        })
    return out


def _public_questions(questions: list[dict]) -> list[dict]:
    return [{
        "id": q["id"], "type": q["type"], "typeText": q["typeText"],
        "question": q["question"], "options": q.get("options"), "maxScore": q.get("maxScore", 0),
    } for q in questions]


def generate_chapter_test(db: Session, user: User, chapter_id: str) -> dict:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise AppError("章节不存在", 404)
    points = _chapter_points(db, chapter)
    if not points:
        raise AppError("本章节暂无知识点，无法生成测试", 404)
    course = chapter.course_id
    from app.models import Course
    course_obj = db.get(Course, course)
    material, _ = _material_context(db, chapter)
    fallback = _finalize_questions(_fallback_questions(chapter, points, material))
    provider = qa_service._resolve_provider(db)
    web_results, web_status, web_used = [], "skipped", False
    mode = "template"
    questions = fallback
    if not isinstance(provider, MockProvider):
        try:
            web_results, web_status = _tavily_search(
                db, f"{course_obj.name if course_obj else ''} {chapter.title} 高频考点 练习题",
            )
            web_used = bool(web_results)
            provider.timeout = min(float(getattr(provider, "timeout", 60) or 60), 60.0)
            kp_text = "；".join(f"{p.id}|{p.name}（难度{p.difficulty or 1}）" for p in points)
            web_text = ""
            if web_results:
                web_text = "联网检索（仅用于判断高频考点，不能超出本章范围）：\n" + "\n".join(
                    f"- {r['title']}：{r['content'][:220]}" for r in web_results[:3]
                ) + "\n"
            prompt = (
                "你是课程测试出题助手。请根据本章课程资料和知识点，出一份本章测试。\n"
                "出题要求：\n"
                "1. 题目范围严格限定在本章知识点和课程资料内，不得出其他章节或超纲内容；\n"
                "2. 优先参考课件（PPT）、课本和已有习题中的概念、例题与高频考点；联网检索只用于辅助判断高频考点；\n"
                "3. 题型包含选择题、填空题和简答题，根据本章资料实际数量安排，共 5-7 题：选择题 2-3 题（4 个选项，只有一个正确答案），填空题 2 题，简答题 1-2 题；\n"
                "4. 覆盖面尽量广，优先覆盖本章不同知识点和课本/习题中出现的重点；\n"
                "5. 每题必须给出参考答案和简要解析，简答题给出评分要点；\n"
                "6. 每题必须包含 knowledgePointId，且必须从本章知识点列表中选择对应知识点 ID，不得编造。\n"
                f"课程：{course_obj.name if course_obj else ''}\n章节：{chapter.title}\n本章知识点：{kp_text}\n"
                "只输出 JSON，格式："
                '{"questions":[{"type":"choice","knowledgePointId":"知识点ID","question":"题干","options":["A. 选项","B. 选项","C. 选项","D. 选项"],'
                '"answer":"A","referenceAnswer":"A. 选项内容","explanation":"解析"},'
                '{"type":"fill","knowledgePointId":"知识点ID","question":"题干，包含 ____","referenceAnswer":"参考答案","explanation":"解析"},'
                '{"type":"short","knowledgePointId":"知识点ID","question":"题干","referenceAnswer":"参考答案","keyPoints":["要点1","要点2"],"explanation":"解析"}]}\n'
                f"{web_text}课程资料节选：\n{material[:2800]}"
            )
            started = time.perf_counter()
            try:
                raw = provider.generate(prompt, max_tokens=2200)
            except Exception as exc:
                log_ai_call(db, user.id, "path", "chapter_test_generate", provider, started, "error", str(exc))
                raise
            obj = _parse_agent_json(raw)
            valid = bool(obj and isinstance(obj.get("questions"), list) and obj["questions"])
            log_ai_call(db, user.id, "path", "chapter_test_generate", provider, started,
                        "ok" if valid else "error", "" if valid else "模型返回格式无法解析")
            if valid:
                questions = _normalize_questions(obj["questions"], fallback, points)
                mode = "llm"
        except (ProviderError, AppError, Exception):
            questions = fallback
            mode = "template"

    test = ChapterTest(
        id=f"t_{uuid.uuid4().hex[:10]}",
        student_id=user.id,
        course_id=chapter.course_id,
        chapter_id=chapter.id,
        title=f"{chapter.title} 本章测试",
        status="ready",
        mode=mode,
        questions=json.dumps(questions, ensure_ascii=False),
    )
    db.add(test)
    db.commit()
    db.refresh(test)
    return {
        "testId": test.id,
        "chapterId": chapter.id,
        "chapterTitle": chapter.title,
        "title": test.title,
        "questions": _public_questions(questions),
        "mode": mode,
        "webSearchUsed": web_used,
        "webSearchStatus": web_status,
    }


def _norm_text(text: str) -> str:
    return re.sub(r"[\s，。；：、,.;:!?！？（）()【】《》\"'“”‘’]", "", (text or "").lower())


def _choice_matches(q: dict, answer: str) -> bool:
    ans = (answer or "").strip().upper()[:1]
    return ans == str(q.get("answer") or "").strip().upper()[:1]


def _fill_matches(q: dict, answer: str) -> bool:
    a = _norm_text(answer)
    ref = _norm_text(q.get("referenceAnswer") or "")
    if not a or not ref:
        return False
    if a == ref or ref in a or a in ref:
        return True
    # 参考答案可能包含多个可选说法，用分号或顿号分隔
    parts = re.split(r"[；;、/]", q.get("referenceAnswer") or "")
    return any(_norm_text(p) and (_norm_text(p) == a or _norm_text(p) in a) for p in parts)


def _short_ratio(answer: str, q: dict) -> float:
    a_tokens = {t for t in tokenize(answer or "") if t not in STOP_TOKENS}
    if not a_tokens:
        return 0.0
    ref_text = (q.get("referenceAnswer") or "") + " " + " ".join(q.get("keyPoints") or [])
    r_tokens = {t for t in tokenize(ref_text) if t not in STOP_TOKENS}
    if not r_tokens:
        return 1.0 if len(_norm_text(answer)) >= 10 else 0.0
    overlap = len(a_tokens & r_tokens)
    return min(1.0, overlap / max(1, min(len(r_tokens), 12)))


def _rule_evaluate(questions: list[dict], answers: dict) -> dict:
    items = []
    for q in questions:
        ans = str(answers.get(q["id"], "") or "").strip()
        max_score = int(q.get("maxScore") or 10)
        score = 0
        correct = False
        comment = "未作答"
        correction = q.get("explanation") or ""
        if ans:
            if q["type"] == "choice":
                correct = _choice_matches(q, ans)
                score = max_score if correct else 0
                comment = "回答正确" if correct else f"答案不正确，正确答案是 {q.get('answer', '')}"
                correction = f"{q.get('explanation') or ''} 参考：{q.get('referenceAnswer') or ''}".strip()
            elif q["type"] == "fill":
                correct = _fill_matches(q, ans)
                score = max_score if correct else 0
                comment = "填写正确" if correct else "填写不正确，请对照参考答案"
                correction = f"参考答案：{q.get('referenceAnswer') or ''}。{q.get('explanation') or ''}".strip()
            else:
                ratio = _short_ratio(ans, q)
                score = round(max_score * ratio)
                correct = ratio >= 0.45
                comment = f"要点覆盖约 {round(ratio * 100)}%" + ("，主要意思正确" if correct else "，要点不够完整")
                correction = f"参考要点：{q.get('referenceAnswer') or ''}。{q.get('explanation') or ''}".strip()
        items.append({
            "id": q["id"], "type": q["type"], "typeText": q["typeText"], "question": q["question"],
            "knowledgePointId": q.get("knowledgePointId", ""), "knowledgePointName": q.get("knowledgePointName", ""),
            "options": q.get("options"), "yourAnswer": ans, "referenceAnswer": q.get("referenceAnswer", ""),
            "correct": correct, "score": score, "maxScore": max_score,
            "comment": comment, "correction": correction[:1000],
        })
    earned = sum(x["score"] for x in items)
    total = sum(x["maxScore"] for x in items)
    score100 = round(earned / total * 100) if total else 0
    correct_count = sum(1 for x in items if x["correct"])
    return {
        "score": score100, "earned": earned, "total": total,
        "correctCount": correct_count, "totalCount": len(items),
        "summary": f"本次测试共 {len(items)} 题，答对/基本正确 {correct_count} 题，得分 {score100} 分。请重点查看批改与订正部分。",
        "items": items, "mode": "rule", "webSearchUsed": False, "webSearchStatus": "skipped",
    }


def _llm_evaluate(db: Session, chapter: Chapter, questions: list[dict], answers: dict,
                  provider, user_id: str = "") -> tuple[dict | None, str]:
    web_results, web_status = _tavily_search(db, f"{chapter.title} 课后习题 答案解析 高频考点")
    material, _ = _material_context(db, chapter)
    lines = []
    for q in questions:
        your = str(answers.get(q["id"], "") or "").strip() or "（未作答）"
        opt_text = ""
        if q.get("options"):
            opt_text = "\n选项：" + "；".join(f'{o["value"]}. {o["text"]}' for o in q["options"])
        lines.append(
            f'[{q["id"]}] 题型：{q["typeText"]}；满分：{q["maxScore"]}；题目：{q["question"]}{opt_text}\n'
            f'参考答案：{q.get("referenceAnswer", "")}\n评分要点/解析：{q.get("explanation", "")}\n学生答案：{your}'
        )
    web_text = ""
    if web_results:
        web_text = "联网检索参考（仅辅助核对答案与高频考点，不得超出课程资料范围）：\n" + "\n".join(
            f"- {r['title']}：{r['content'][:220]}" for r in web_results[:3]
        ) + "\n"
    prompt = (
        "你是学习与路径推荐 Agent，现在负责评阅学生提交的本章测试。请结合参考答案、课程资料，"
        "必要时参考联网检索结果进行批改；不要超纲，不要编造与资料冲突的答案。\n"
        "评分要求：选择题和填空题按参考答案判断对错；简答题按要点覆盖、概念准确性和表达给分；"
        "每道题必须给出 score（0 到该题满分）、correct（是否基本正确）、comment（简要批改意见）、"
        "correction（订正说明或解析，指出应如何改正）。\n"
        f"章节：{chapter.title}\n"
        "学生作答：\n" + "\n\n".join(lines) + "\n"
        f"{web_text}课程资料节选：\n{material[:1000]}\n"
        "只输出 JSON：{\"summary\":\"总体评价\","
        '"items":[{"id":"q1","score":10,"correct":true,"comment":"批改意见","correction":"订正与解析"}]}'
    )
    try:
        provider.timeout = min(float(getattr(provider, "timeout", 60) or 60), 60.0)
        started = time.perf_counter()
        try:
            raw = provider.generate(prompt, max_tokens=1800)
        except Exception as exc:
            log_ai_call(db, user_id, "path", "chapter_test_evaluate", provider, started, "error", str(exc))
            return None, web_status
        obj = _parse_agent_json(raw)
        valid = isinstance(obj, dict) and isinstance(obj.get("items"), list)
        log_ai_call(db, user_id, "path", "chapter_test_evaluate", provider, started,
                    "ok" if valid else "error", "" if valid else "模型返回格式无法解析")
    except (ProviderError, AppError, Exception):
        return None, web_status
    if not isinstance(obj, dict) or not isinstance(obj.get("items"), list):
        return None, web_status
    base = _rule_evaluate(questions, answers)
    raw_items = obj["items"]
    by_id = {str(x.get("id")): x for x in raw_items if isinstance(x, dict) and x.get("id")}
    merged = []
    for idx, base_item in enumerate(base["items"]):
        q = questions[idx]
        raw_item = by_id.get(q["id"])
        if raw_item is None and idx < len(raw_items) and isinstance(raw_items[idx], dict):
            raw_item = raw_items[idx]
        if raw_item is None:
            merged.append(base_item)
            continue
        max_score = int(q.get("maxScore") or 10)
        try:
            score = int(round(float(raw_item.get("score", base_item["score"]))))
        except Exception:
            score = base_item["score"]
        score = max(0, min(max_score, score))
        correct = bool(raw_item.get("correct", score >= max_score * 0.6))
        comment = str(raw_item.get("comment") or base_item["comment"]).strip()[:500]
        correction = str(raw_item.get("correction") or base_item["correction"]).strip()[:1000]
        merged.append({
            **base_item,
            "correct": correct, "score": score, "comment": comment, "correction": correction,
        })
    earned = sum(x["score"] for x in merged)
    total = sum(x["maxScore"] for x in merged)
    score100 = round(earned / total * 100) if total else 0
    summary = str(obj.get("summary") or "").strip()[:800] or f"本次测试得分 {score100} 分，请查看各题批改与订正。"
    return {
        "score": score100, "earned": earned, "total": total,
        "correctCount": sum(1 for x in merged if x["correct"]), "totalCount": len(merged),
        "summary": summary, "items": merged, "mode": "llm",
        "webSearchUsed": bool(web_results), "webSearchStatus": web_status,
    }, web_status


_REPORT_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__TITLE__ - 测试批改报告</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; background: #eef3f9; color: #172033; font-family: "Microsoft YaHei", "PingFang SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; line-height: 1.8; }
.hero { background: linear-gradient(135deg, #163a5c 0%, #1f4e79 55%, #2d6d93 100%); color: #fff; padding: 32px 24px 44px; }
.hero-inner, .container { max-width: 980px; margin-left: auto; margin-right: auto; }
.breadcrumb { font-size: 13px; color: #cfe0f0; }
.hero h1 { margin: 10px 0 12px; font-size: 30px; line-height: 1.35; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip { padding: 4px 12px; border-radius: 999px; background: rgba(255,255,255,.16); font-size: 12px; }
.container { margin-top: -22px; margin-bottom: 34px; padding: 0 20px; }
.card { background: #fff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 20px 24px; box-shadow: 0 8px 24px rgba(18, 48, 80, .07); margin-bottom: 16px; }
.score-row { display: flex; align-items: center; gap: 20px; flex-wrap: wrap; }
.score-big { font-size: 46px; font-weight: 800; color: #1f4e79; line-height: 1; }
.score-big small { font-size: 16px; color: #64748b; font-weight: 400; }
.summary { margin: 12px 0 0; color: #334155; }
.q-card { border-left: 4px solid #2f6ea3; }
.q-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.q-no { width: 28px; height: 28px; border-radius: 9px; background: #1f4e79; color: #fff; font-size: 13px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center; }
.q-type { font-size: 12px; background: #e8f1fb; color: #1f4e79; padding: 2px 9px; border-radius: 999px; }
.q-score { margin-left: auto; font-weight: 700; color: #1f4e79; }
.badge-ok { background: #eaf7ee; color: #1e8449; border: 1px solid #b7e1c4; }
.badge-warn { background: #fff4e5; color: #9a5a00; border: 1px solid #f0d7a0; }
.badge { font-size: 12px; padding: 2px 9px; border-radius: 999px; }
.q-text { font-weight: 600; margin-bottom: 12px; white-space: pre-wrap; }
.block { border: 1px solid #e3ebf3; background: #f9fcff; border-radius: 9px; padding: 10px 13px; margin: 8px 0; font-size: 14px; white-space: pre-wrap; }
.block.wrong { background: #fff8ee; border-color: #f0d7a0; }
.block.good { background: #f2fbf5; border-color: #c9e5d3; }
.block label { display: block; color: #1f4e79; font-weight: 700; margin-bottom: 3px; }
.footer { text-align: center; color: #8a98a8; font-size: 12px; margin: 10px 0 26px; }
@media (max-width: 600px) { .hero { padding: 24px 16px 38px; } .hero h1 { font-size: 23px; } .card { padding: 16px; } }
</style>
</head>
<body>
<header class="hero">
  <div class="hero-inner">
    <div class="breadcrumb">__COURSE__ · __CHAPTER__</div>
    <h1>__CHAPTER__ · 测试批改报告</h1>
    <div class="chips"><span class="chip">学习与路径推荐 Agent 评阅</span><span class="chip">共 __TOTAL__ 题</span><span class="chip">正确/基本正确 __CORRECT__ 题</span></div>
  </div>
</header>
<main class="container">
  <section class="card">
    <div class="score-row"><div class="score-big">__SCORE__<small> / 100</small></div><div><strong>本章测试结果</strong><div class="summary">__SUMMARY__</div></div></div>
  </section>
  __MASTERY__
  __ITEMS__
  <div class="footer">本报告由学习与路径推荐 Agent 结合参考答案、课程资料和智能模型评阅生成，请结合课本与课件核对订正。</div>
</main>
</body>
</html>"""


def _render_report_html(chapter: Chapter, course, evaluation: dict) -> str:
    course_name = html.escape(course.name if course else "")
    chapter_title = html.escape(chapter.title or "")
    blocks = []
    for idx, item in enumerate(evaluation.get("items", []), start=1):
        badge_class = "badge-ok" if item.get("correct") else "badge-warn"
        badge_text = "正确" if item.get("correct") else "需订正"
        your = html.escape(str(item.get("yourAnswer") or "未作答"))
        reference = html.escape(str(item.get("referenceAnswer") or ""))
        correction = html.escape(str(item.get("correction") or ""))
        comment = html.escape(str(item.get("comment") or ""))
        blocks.append(
            f'''<section class="card q-card">
  <div class="q-head">
    <span class="q-no">{idx}</span>
    <span class="q-type">{html.escape(str(item.get("typeText") or ""))}</span>
    <span class="badge {badge_class}">{badge_text}</span>
    <span class="q-score">{item.get("score", 0)} / {item.get("maxScore", 0)} 分</span>
  </div>
  <div class="q-text">{html.escape(str(item.get("question") or ""))}</div>
  <div class="block"><label>你的答案</label>{your}</div>
  <div class="block good"><label>参考答案</label>{reference}</div>
  <div class="block {'good' if item.get('correct') else 'wrong'}"><label>Agent 批改</label>{comment}</div>
  <div class="block"><label>订正与解析</label>{correction}</div>
</section>'''
        )
    updates = evaluation.get("masteryUpdates") or []
    if updates:
        rows = "".join(
            f'<div class="block"><label>{html.escape(str(u.get("knowledgePointName") or ""))}</label>'
            f'{html.escape(str(u.get("previousText") or "未掌握"))} → '
            f'<strong>{html.escape(str(u.get("masteryText") or "未掌握"))}</strong>'
            f'（本次测试正确率约 {round(float(u.get("ratio", 0)) * 100)}%）</div>'
            for u in updates
        )
        mastery_html = (
            '<section class="card"><h2 style="margin:0 0 10px;color:#1f4e79;font-size:19px">知识点掌握状态更新</h2>'
            + rows + '</section>'
        )
    else:
        mastery_html = ""
    return (_REPORT_TEMPLATE
            .replace("__COURSE__", course_name)
            .replace("__CHAPTER__", chapter_title)
            .replace("__TITLE__", chapter_title)
            .replace("__SCORE__", str(evaluation.get("score", 0)))
            .replace("__SUMMARY__", html.escape(str(evaluation.get("summary") or "")))
            .replace("__TOTAL__", str(evaluation.get("totalCount", len(evaluation.get("items", [])))))
            .replace("__CORRECT__", str(evaluation.get("correctCount", 0)))
            .replace("__MASTERY__", mastery_html)
            .replace("__ITEMS__", "".join(blocks)))


def _mastery_text(value) -> str:
    if value >= 80:
        return "熟练"
    if value >= 30:
        return "不熟练"
    return "未掌握"


def _apply_mastery_updates(db: Session, user: User, questions: list[dict], evaluation: dict) -> list[dict]:
    from app.models import KnowledgePoint, LearningRecord
    qmap = {q["id"]: q for q in questions}
    groups = {}
    for item in evaluation.get("items", []):
        q = qmap.get(item.get("id"))
        kp_id = (q or {}).get("knowledgePointId") or item.get("knowledgePointId") or ""
        if not kp_id:
            continue
        g = groups.setdefault(kp_id, {"earned": 0, "total": 0})
        g["earned"] += int(item.get("score", 0) or 0)
        g["total"] += int(item.get("maxScore", 0) or 0)
    updates = []
    for kp_id, g in groups.items():
        kp = db.get(KnowledgePoint, kp_id)
        if not kp:
            continue
        ratio = (g["earned"] / g["total"]) if g["total"] else 0.0
        mastery = 90 if ratio >= 0.8 else (50 if ratio >= 0.5 else 0)
        record = db.query(LearningRecord).filter(
            LearningRecord.student_id == user.id,
            LearningRecord.knowledge_point_id == kp_id,
        ).first()
        previous = record.mastery if record else 0
        if record:
            record.mastery = mastery
        else:
            db.add(LearningRecord(student_id=user.id, knowledge_point_id=kp_id, mastery=mastery))
        updates.append({
            "knowledgePointId": kp_id, "knowledgePointName": kp.name,
            "previousMastery": previous, "mastery": mastery,
            "previousText": _mastery_text(previous), "masteryText": _mastery_text(mastery),
            "ratio": round(ratio, 2),
        })
    evaluation["masteryUpdates"] = updates
    return updates


def _report_payload(db: Session, test: ChapterTest, questions: list[dict], evaluation: dict) -> dict:
    from app.models import Course
    chapter = db.get(Chapter, test.chapter_id)
    course = db.get(Course, chapter.course_id) if chapter else None
    safe_title = re.sub(r'[\/:*?"<>|]', "_", test.title or (chapter.title if chapter else "测试"))
    return {
        "testId": test.id,
        "chapterId": test.chapter_id,
        "chapterTitle": chapter.title if chapter else "",
        "title": f"{chapter.title if chapter else ''} 测试批改报告",
        "filename": f"{safe_title}-批改报告.html",
        "html": _render_report_html(chapter, course, evaluation) if chapter else "",
        "score": evaluation.get("score", 0),
        "correctCount": evaluation.get("correctCount", 0),
        "totalCount": evaluation.get("totalCount", len(questions)),
        "summary": evaluation.get("summary", ""),
        "mode": evaluation.get("mode", "rule"),
        "webSearchUsed": evaluation.get("webSearchUsed", False),
        "webSearchStatus": evaluation.get("webSearchStatus", "skipped"),
        "masteryUpdates": evaluation.get("masteryUpdates", []),
    }


def _load_test(db: Session, user: User, test_id: str) -> ChapterTest:
    test = db.get(ChapterTest, test_id)
    if not test or test.student_id != user.id:
        raise AppError("测试不存在", 404)
    return test


def submit_chapter_test(db: Session, user: User, test_id: str, answers: dict) -> dict:
    test = _load_test(db, user, test_id)
    try:
        questions = json.loads(test.questions or "[]")
    except Exception:
        questions = []
    if not questions:
        raise AppError("测试题目不存在，请重新开始测试", 400)
    if test.status == "evaluated" and test.evaluation:
        try:
            evaluation = json.loads(test.evaluation)
            return _report_payload(db, test, questions, evaluation)
        except Exception:
            pass
    qids = {q["id"] for q in questions}
    clean_answers = {
        qid: str(answers.get(qid, "") or "").strip()[:2000]
        for qid in qids
    }
    provider = qa_service._resolve_provider(db)
    if isinstance(provider, MockProvider):
        evaluation = _rule_evaluate(questions, clean_answers)
        evaluation["webSearchUsed"] = False
        evaluation["webSearchStatus"] = "skipped"
    else:
        chapter = db.get(Chapter, test.chapter_id)
        if not chapter:
            raise AppError("章节不存在", 404)
        evaluation, web_status = _llm_evaluate(db, chapter, questions, clean_answers, provider, user.id)
        if evaluation is None:
            evaluation = _rule_evaluate(questions, clean_answers)
            evaluation["webSearchUsed"] = False
            evaluation["webSearchStatus"] = web_status
    _apply_mastery_updates(db, user, questions, evaluation)
    test.answers = json.dumps(clean_answers, ensure_ascii=False)
    test.evaluation = json.dumps(evaluation, ensure_ascii=False)
    test.status = "evaluated"
    test.submitted_at = now()
    test.evaluated_at = now()
    db.commit()
    db.refresh(test)
    return _report_payload(db, test, questions, evaluation)


def get_test_report(db: Session, user: User, test_id: str) -> dict:
    test = _load_test(db, user, test_id)
    if test.status != "evaluated" or not test.evaluation:
        raise AppError("测试尚未提交或尚未完成评阅", 400)
    try:
        questions = json.loads(test.questions or "[]")
        evaluation = json.loads(test.evaluation)
    except Exception:
        raise AppError("测试报告数据异常", 500)
    return _report_payload(db, test, questions, evaluation)
