import json
import re
import uuid
from collections import defaultdict, deque

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import (
    Chapter,
    Course,
    CourseResource,
    KnowledgePoint,
    LearningPath,
    LearningRecord,
    PathItem,
    ResourceKnowledgePoint,
)
from app.providers import MockProvider, ProviderError

MASTERY_THRESHOLD = 80
REVIEW_THRESHOLD = 30
INTRO_KEYWORDS = ("课程说明", "课程介绍", "前言")
GOAL_ACTION_WORDS = (
    "掌握", "学习", "了解", "熟悉", "复习", "准备", "考试", "通过", "课程",
    "章节", "重点", "内容", "知识", "想要", "希望", "学会", "路径", "制定",
    "帮我", "推荐", "规划", "怎么", "如何", "一下",
)
STATUS_TEXT = {"todo": "未掌握", "review": "不熟练", "mastered": "熟练"}


def _mastery_state(mastery: int) -> str:
    if mastery >= MASTERY_THRESHOLD:
        return "mastered"
    if mastery >= REVIEW_THRESHOLD:
        return "review"
    return "todo"


def _topological_order(points: list[KnowledgePoint], priority_order: dict | None = None) -> list[KnowledgePoint]:
    """按先修关系拓扑排序；priority_order 用于保留 Agent 给出的优先顺序。"""
    by_id = {p.id: p for p in points}
    indegree = {p.id: 0 for p in points}
    children = defaultdict(list)
    for p in points:
        pre = p.prerequisite_id
        if pre and pre in by_id and pre != p.id:
            indegree[p.id] += 1
            children[pre].append(p.id)

    def sort_key(p: KnowledgePoint):
        agent_rank = priority_order.get(p.id, 10 ** 9) if priority_order else 0
        return (agent_rank, p.difficulty or 1, p.order_no or 1, p.id)

    ready = sorted([p for p in points if indegree[p.id] == 0], key=sort_key)
    queue = deque(p.id for p in ready)
    ordered: list[KnowledgePoint] = []
    while queue:
        cur = queue.popleft()
        ordered.append(by_id[cur])
        for child in sorted(children[cur], key=lambda cid: sort_key(by_id[cid])):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if len(ordered) < len(points):
        seen = {p.id for p in ordered}
        ordered += sorted([p for p in points if p.id not in seen], key=sort_key)
    return ordered


def _course_structure(db: Session, course_id: str):
    chapters = (
        db.query(Chapter)
        .filter(Chapter.course_id == course_id)
        .order_by(Chapter.order_no, Chapter.id)
        .all()
    )
    points = (
        db.query(KnowledgePoint)
        .filter(KnowledgePoint.course_id == course_id)
        .order_by(KnowledgePoint.order_no, KnowledgePoint.id)
        .all()
    )
    rows = (
        db.query(ResourceKnowledgePoint.knowledge_point_id, CourseResource.chapter_id)
        .join(CourseResource, CourseResource.id == ResourceKnowledgePoint.resource_id)
        .join(Chapter, Chapter.id == CourseResource.chapter_id)
        .filter(Chapter.course_id == course_id)
        .all()
    )
    kp_chapter: dict[str, str] = {}
    for kp_id, chapter_id in rows:
        if kp_id not in kp_chapter:
            kp_chapter[kp_id] = chapter_id
    by_order = {c.order_no: c.id for c in chapters}
    for p in points:
        if p.id not in kp_chapter:
            if p.order_no in by_order:
                kp_chapter[p.id] = by_order[p.order_no]
            elif chapters:
                kp_chapter[p.id] = chapters[-1].id
    return chapters, points, kp_chapter


def _resource_map(db: Session, kp_ids: list[str]) -> dict[str, list[CourseResource]]:
    links = db.query(ResourceKnowledgePoint).filter(ResourceKnowledgePoint.knowledge_point_id.in_(kp_ids)).all()
    res_ids = [x.resource_id for x in links]
    if not res_ids:
        return {}
    res_map = {r.id: r for r in db.query(CourseResource).filter(CourseResource.id.in_(res_ids)).all()}
    out: dict[str, list[CourseResource]] = defaultdict(list)
    for link in links:
        if link.resource_id in res_map:
            out[link.knowledge_point_id].append(res_map[link.resource_id])
    return out


def _mastery_map(db: Session, user, kp_ids: list[str]) -> dict[str, int]:
    rows = db.query(LearningRecord).filter(
        LearningRecord.student_id == user.id,
        LearningRecord.knowledge_point_id.in_(kp_ids),
    ).all()
    return {r.knowledge_point_id: r.mastery for r in rows}


def _goal_terms(goal: str) -> list[str]:
    text = goal or ""
    if not text.strip():
        return []
    for word in GOAL_ACTION_WORDS:
        text = text.replace(word, " ")
    text = re.sub(r"[，,。；;、：:（）()/\s]+", " ", text)
    terms = []
    for phrase in text.split():
        phrase = phrase.strip()
        if not phrase:
            continue
        if phrase not in terms:
            terms.append(phrase)
        for part in re.split(r"[和与及]", phrase):
            part = part.strip()
            if part and part not in terms:
                terms.append(part)
    return terms[:6]


def _goal_targets(points: list[KnowledgePoint], resources: dict, goal: str) -> set[str]:
    terms = _goal_terms(goal)
    if not terms:
        return set()
    # 名称命中优先：避免课件正文中偶然提到某个词就抢走目标知识点
    name_scores = {}
    for p in points:
        name = (p.name or "").lower()
        score = 0
        for term in terms:
            t = term.lower()
            if t == name:
                score += len(term) * 20
            elif t in name:
                score += len(term) * 10
        if score > 0:
            name_scores[p.id] = score
    if name_scores:
        best = max(name_scores.values())
        return {pid for pid, sc in name_scores.items() if sc == best}
    content_scores = {}
    for p in points:
        parts = []
        for r in resources.get(p.id, []):
            parts.append(r.title or "")
            parts.append((r.content or "")[:2000])
        haystack = " ".join(parts).lower()
        score = sum(len(term) for term in terms if len(term) >= 2 and term.lower() in haystack)
        if score > 0:
            content_scores[p.id] = score
    if not content_scores:
        return set()
    best = max(content_scores.values())
    return {pid for pid, sc in content_scores.items() if sc == best}


def get_profile(db: Session, user, course_id: str) -> dict:
    course = db.get(Course, course_id)
    if not course:
        raise AppError("课程不存在", 404)
    chapters, points, kp_chapter = _course_structure(db, course_id)
    mastery = _mastery_map(db, user, [p.id for p in points])
    groups = defaultdict(list)
    for p in points:
        groups[kp_chapter.get(p.id, "")].append(p)
    chapter_views = []
    summary = {"total": 0, "todo": 0, "review": 0, "mastered": 0}
    for ch in chapters:
        kp_views = []
        for p in sorted(groups.get(ch.id, []), key=lambda x: (x.order_no or 1, x.id)):
            m = mastery.get(p.id, 0)
            state = _mastery_state(m)
            summary["total"] += 1
            summary[state] += 1
            kp_views.append({
                "id": p.id,
                "name": p.name,
                "difficulty": p.difficulty or 1,
                "orderNo": p.order_no,
                "mastery": m,
                "masteryStatus": state,
                "statusText": STATUS_TEXT[state],
                "chapterId": ch.id,
                "chapterTitle": ch.title,
            })
        chapter_views.append({
            "chapterId": ch.id,
            "chapterTitle": ch.title,
            "orderNo": ch.order_no,
            "knowledgePoints": kp_views,
        })
    return {
        "courseId": course.id,
        "courseName": course.name,
        "chapters": chapter_views,
        "summary": summary,
    }


def _is_intro(point: KnowledgePoint) -> bool:
    return any(k in (point.name or "") for k in INTRO_KEYWORDS)


def _reason_for(point: KnowledgePoint, mastery: int, targets: set[str], point_map: dict[str, KnowledgePoint],
                candidate_ids: set[str], goal: str) -> str:
    parts = []
    if point.id in targets:
        parts.append(f"目标相关：命中学习目标「{goal.strip()}」，建议重点掌握")
    if REVIEW_THRESHOLD <= mastery < MASTERY_THRESHOLD:
        parts.append(f"不熟练（{mastery}%），建议先复习巩固")
    if point.prerequisite_id:
        pre = point_map.get(point.prerequisite_id)
        if pre:
            suffix = "" if pre.id in candidate_ids else "（已熟练）"
            parts.append(f"先修：{pre.name}{suffix}")
    if not parts:
        parts.append("按先修顺序推荐")
    return "；".join(parts)[:190]


def _default_advice(goal_matched: bool, goal: str, items: list[dict], review_count: int) -> str:
    if not items:
        return "当前课程的候选知识点都已达到熟练状态，暂无需要安排的学习步骤。"
    if goal_matched:
        return f"路径推荐 Agent 根据学习目标「{goal.strip()}」安排了 {len(items)} 个步骤：先补齐前置知识，再重点突破目标相关知识点。"
    if review_count:
        return f"路径推荐 Agent 结合学习画像安排了 {len(items)} 个步骤，其中 {review_count} 个不熟练知识点安排了复习巩固，其余按课程先修顺序学习。"
    return f"路径推荐 Agent 按课程先修顺序为你整理了 {len(items)} 个学习步骤，并按章节标明了先修关系。"


def _parse_agent_json(text: str) -> dict | None:
    raw = (text or "").strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(raw[start:end + 1])
    except Exception:
        return None


def _agent_plan(db: Session, course: Course, goal: str, candidates: list[KnowledgePoint],
                mastery: dict, resources: dict, kp_chapter: dict, chapters: dict,
                targets: set[str], default_items: list[dict]) -> tuple[list[KnowledgePoint], dict, str, str]:
    """真实模型下由路径推荐 Agent 调整顺序、理由和建议；Mock 或失败时返回规则结果。"""
    if not candidates:
        return [], {}, _default_advice(any("目标相关" in i["reason"] for i in default_items), goal, default_items, 0), "rule"
    by_id = {p.id: p for p in candidates}
    default_points = [by_id[i["knowledgePointId"]] for i in default_items if i["knowledgePointId"] in by_id]
    default_reasons = {i["knowledgePointId"]: i["reason"] for i in default_items}
    review_count = sum(1 for i in default_items if i["masteryStatus"] == "review")
    goal_matched = any("目标相关" in i["reason"] for i in default_items)
    default_advice = _default_advice(goal_matched, goal, default_items, review_count)
    try:
        from app.services import qa_service
        provider = qa_service._resolve_provider(db)
        if isinstance(provider, MockProvider):
            return default_points, default_reasons, default_advice, "rule"
        provider.timeout = min(float(getattr(provider, "timeout", 30) or 30), 30.0)
        lines = []
        for p in sorted(candidates, key=lambda x: (x.order_no or 1, x.id)):
            m = mastery.get(p.id, 0)
            state = STATUS_TEXT[_mastery_state(m)]
            ch = chapters.get(kp_chapter.get(p.id, ""), {})
            pre = next((x.name for x in candidates if x.id == p.prerequisite_id), "无")
            lines.append(f"- {p.id} | {ch.get('title', '')} | {p.name} | 难度{p.difficulty or 1} | {state} | 先修:{pre}")
        prompt = (
            "你是学习路径推荐 Agent。请根据课程结构、学生学习画像和学习目标，为下列候选知识点安排学习顺序。\n"
            f"课程：{course.name}\n学习目标：{goal or '未填写，按课程先修顺序学习'}\n"
            "候选知识点（必须全部保留，不可新增或删除）：\n" + "\n".join(lines) + "\n"
            "要求：\n"
            "1. 熟练知识点不在候选中；不熟练知识点应安排复习巩固并适当靠前；\n"
            "2. 先修知识点必须排在后续知识点之前；\n"
            "3. 学习目标明确时，目标相关知识点优先安排；\n"
            "4. 每个知识点给出一句个性化理由，并给出整条路径的学习建议。\n"
            '只输出 JSON：{"advice":"总体建议","items":[{"knowledgePointId":"kp_1","reason":"理由"}]}'
        )
        raw = provider.generate(prompt)
        obj = _parse_agent_json(raw)
        if not obj or not isinstance(obj.get("items"), list):
            return default_points, default_reasons, default_advice, "rule"
        valid_ids = {p.id for p in candidates}
        ordered_ids = []
        llm_reasons = {}
        for item in obj["items"]:
            if not isinstance(item, dict):
                continue
            kp_id = item.get("knowledgePointId")
            if kp_id in valid_ids and kp_id not in ordered_ids:
                ordered_ids.append(kp_id)
                reason = str(item.get("reason") or "").strip()
                if reason:
                    llm_reasons[kp_id] = reason[:190]
        if not ordered_ids:
            return default_points, default_reasons, default_advice, "rule"
        priority_order = {kp_id: idx for idx, kp_id in enumerate(ordered_ids)}
        ordered = _topological_order(candidates, priority_order=priority_order)
        reasons = {p.id: llm_reasons.get(p.id, default_reasons.get(p.id, "按先修顺序推荐")) for p in ordered}
        advice = str(obj.get("advice") or "").strip() or default_advice
        return ordered, reasons, advice[:300], "llm"
    except (ProviderError, AppError, Exception):
        return default_points, default_reasons, default_advice, "rule"


def _path_payload(db: Session, user, path: LearningPath, items: list[PathItem]) -> dict:
    course_id = path.course_id
    chapters, points, kp_chapter = _course_structure(db, course_id)
    chapter_titles = {c.id: c.title for c in chapters}
    point_map = {p.id: p for p in points}
    kp_ids = [p.id for p in points]
    resources = _resource_map(db, kp_ids)
    mastery = _mastery_map(db, user, kp_ids)
    skipped = sum(
        1 for p in points
        if not _is_intro(p) and mastery.get(p.id, 0) >= MASTERY_THRESHOLD
    )
    goal_matched = any("目标相关" in (it.reason or "") for it in items)
    cold_start = any("按先修顺序推荐" in (it.reason or "") for it in items)

    out_items = []
    total_minutes = 0
    review_steps = 0
    new_steps = 0
    for it in sorted(items, key=lambda x: x.order_no):
        kp = point_map.get(it.knowledge_point_id)
        if not kp:
            continue
        m = mastery.get(kp.id, 0)
        state = "review" if m >= REVIEW_THRESHOLD else "todo"
        if state == "review":
            review_steps += 1
        else:
            new_steps += 1
        priority = "重点突破" if "目标相关" in (it.reason or "") else ("复习巩固" if state == "review" else "新知识")
        view = {
            "order": it.order_no,
            "knowledgePointId": kp.id,
            "knowledgePointName": kp.name,
            "difficulty": kp.difficulty or 1,
            "mastery": m,
            "masteryStatus": state,
            "statusText": STATUS_TEXT[state],
            "priority": priority,
            "estimatedMinutes": 20 + (kp.difficulty or 1) * 15,
            "resources": [r.title for r in resources.get(kp.id, [])[:3]],
            "chapterId": kp_chapter.get(kp.id, ""),
            "chapterName": chapter_titles.get(kp_chapter.get(kp.id, ""), ""),
            "reason": it.reason,
            "status": it.status,
        }
        total_minutes += view["estimatedMinutes"]
        out_items.append(view)

    advice = path.advice or ("路径推荐 Agent 已根据学习画像生成学习路径。" if out_items else "当前课程的候选知识点都已达到熟练状态，暂无需要安排的学习步骤。")
    return {
        "pathId": path.id,
        "courseId": path.course_id,
        "status": path.status,
        "goal": path.goal,
        "coldStart": cold_start,
        "goalMatched": goal_matched,
        "advice": advice,
        "agentMode": path.agent_mode or "rule",
        "summary": {
            "totalSteps": len(out_items),
            "estimatedMinutes": total_minutes,
            "skippedMastered": skipped,
            "goalMatched": goal_matched,
            "reviewSteps": review_steps,
            "newSteps": new_steps,
        },
        "items": out_items,
    }


def generate_path(db: Session, user, course_id: str, goal: str = "") -> dict:
    course = db.get(Course, course_id)
    if not course:
        raise AppError("课程不存在", 404)

    chapters, points, kp_chapter = _course_structure(db, course_id)
    if not points:
        raise AppError("课程暂无知识点，无法生成学习路径", 404)

    path = LearningPath(
        id=f"p_{uuid.uuid4().hex[:10]}",
        student_id=user.id,
        course_id=course_id,
        goal=goal,
        status="draft",
    )
    db.add(path)
    db.commit()

    try:
        path.status = "generating"
        db.commit()

        point_map = {p.id: p for p in points}
        kp_ids = [p.id for p in points]
        mastery = _mastery_map(db, user, kp_ids)
        resources = _resource_map(db, kp_ids)
        chapter_map = {c.id: {"title": c.title, "orderNo": c.order_no} for c in chapters}

        candidates_all = [p for p in points if not _is_intro(p)]
        if not candidates_all:
            candidates_all = points

        goal_without_course = (goal or "").replace(course.name, " ")
        targets = _goal_targets(candidates_all, resources, goal_without_course)
        if targets:
            include = set(targets)
            stack = list(targets)
            while stack:
                cur = point_map.get(stack.pop())
                pre = cur.prerequisite_id if cur else None
                if pre and pre in point_map and pre not in include:
                    include.add(pre)
                    stack.append(pre)
            candidates = [p for p in candidates_all if p.id in include]
        else:
            candidates = candidates_all

        candidates = [p for p in candidates if mastery.get(p.id, 0) < MASTERY_THRESHOLD]
        candidate_ids = {p.id for p in candidates}

        ordered = _topological_order(candidates)
        default_items = []
        for p in ordered:
            m = mastery.get(p.id, 0)
            reason = _reason_for(p, m, targets, point_map, candidate_ids, goal)
            ch_title = chapter_map.get(kp_chapter.get(p.id, ""), {}).get("title", "")
            default_items.append({
                "knowledgePointId": p.id,
                "masteryStatus": "review" if m >= REVIEW_THRESHOLD else "todo",
                "reason": reason,
                "chapterName": ch_title,
            })

        agent_points, agent_reasons, advice, agent_mode = _agent_plan(
            db, course, goal, candidates, mastery, resources, kp_chapter, chapter_map, targets, default_items
        )

        items = []
        for idx, p in enumerate(agent_points, start=1):
            m = mastery.get(p.id, 0)
            reason = agent_reasons.get(p.id) or _reason_for(p, m, targets, point_map, candidate_ids, goal)
            if p.id in targets and "目标相关" not in reason:
                reason = "目标相关：" + reason
            items.append(PathItem(
                path_id=path.id,
                knowledge_point_id=p.id,
                order_no=idx,
                reason=reason[:190],
                status="review" if m >= REVIEW_THRESHOLD else "todo",
            ))
        db.add_all(items)
        path.advice = advice[:300]
        path.agent_mode = agent_mode
        path.status = "generated"
        db.commit()
    except Exception:
        db.rollback()
        fresh = db.get(LearningPath, path.id)
        if fresh:
            fresh.status = "draft"
            db.commit()
        raise

    return _path_payload(db, user, path, items)


def get_path(db: Session, user, path_id: str) -> dict:
    path = db.get(LearningPath, path_id)
    if not path or path.student_id != user.id:
        raise AppError("学习路径不存在", 404)
    items = db.query(PathItem).filter(PathItem.path_id == path.id).order_by(PathItem.order_no).all()
    return _path_payload(db, user, path, items)


def latest_path(db: Session, user, course_id: str | None = None) -> dict | None:
    query = db.query(LearningPath).filter(LearningPath.student_id == user.id)
    if course_id:
        query = query.filter(LearningPath.course_id == course_id)
    path = query.order_by(LearningPath.created_at.desc()).first()
    return get_path(db, user, path.id) if path else None


def transition_path(db: Session, user, path_id: str, action: str) -> dict:
    path = db.get(LearningPath, path_id)
    if not path or path.student_id != user.id:
        raise AppError("学习路径不存在", 404)
    allowed = {
        "favorite": ({"generated"}, "favorited"),
        "adopt": ({"generated", "favorited"}, "adopted"),
        "abandon": ({"draft", "generated", "favorited"}, "abandoned"),
    }
    if action not in allowed:
        raise AppError("不支持的路径操作", 400)
    from_status, to_status = allowed[action]
    if path.status not in from_status:
        raise AppError(f"当前状态 {path.status} 不能执行该操作", 400)
    path.status = to_status
    db.commit()
    return get_path(db, user, path_id)
