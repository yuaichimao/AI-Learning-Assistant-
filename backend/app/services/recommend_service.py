import re
import uuid
from collections import defaultdict, deque

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import (
    Course,
    CourseResource,
    KnowledgePoint,
    LearningPath,
    LearningRecord,
    PathItem,
    ResourceKnowledgePoint,
)

MASTERY_THRESHOLD = 80
REVIEW_THRESHOLD = 30
INTRO_KEYWORDS = ("课程说明", "课程介绍", "前言")
GOAL_ACTION_WORDS = ("掌握", "学习", "了解", "熟悉", "复习", "准备", "考试", "通过", "课程", "章节", "重点", "内容", "知识", "想要", "希望", "学会", "路径", "制定", "帮我", "推荐", "规划", "怎么", "如何", "一下")


def _topological_order(points: list[KnowledgePoint]) -> list[KnowledgePoint]:
    """按先修关系拓扑排序；若存在环，则按课程顺序补齐，保证路径可生成。"""
    by_id = {p.id: p for p in points}
    indegree = {p.id: 0 for p in points}
    children = defaultdict(list)
    for p in points:
        pre = p.prerequisite_id
        if pre and pre in by_id and pre != p.id:
            indegree[p.id] += 1
            children[pre].append(p.id)
    ready = sorted([p for p in points if indegree[p.id] == 0],
                   key=lambda p: (p.difficulty, p.order_no, p.id))
    queue = deque(p.id for p in ready)
    ordered: list[KnowledgePoint] = []
    while queue:
        cur = queue.popleft()
        ordered.append(by_id[cur])
        for child in sorted(children[cur], key=lambda cid: (by_id[cid].difficulty, by_id[cid].order_no)):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if len(ordered) < len(points):
        seen = {p.id for p in ordered}
        ordered += sorted([p for p in points if p.id not in seen], key=lambda p: (p.order_no, p.id))
    return ordered


def _goal_terms(goal: str) -> list[str]:
    text = goal or ""
    if not text.strip():
        return []
    for word in GOAL_ACTION_WORDS:
        text = text.replace(word, " ")
    text = re.sub(r"[，,。；;、：:（）()和与及/\s]+", " ", text)
    terms = []
    for term in text.split():
        term = term.strip()
        if term and term not in terms:
            terms.append(term)
    return terms[:5]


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


def _goal_targets(points: list[KnowledgePoint], resources: dict, goal: str) -> set[str]:
    terms = _goal_terms(goal)
    if not terms:
        return set()
    scores = {}
    for p in points:
        text_parts = [p.name]
        for r in resources.get(p.id, []):
            text_parts.append(r.title or "")
            text_parts.append((r.content or "")[:2000])
        haystack = " ".join(text_parts).lower()
        score = sum(len(term) for term in terms if term.lower() in haystack)
        if score > 0:
            scores[p.id] = score
    if not scores:
        return set()
    best = max(scores.values())
    return {pid for pid, sc in scores.items() if sc == best}


def _item_view(p: KnowledgePoint, reason: str, mastery: int, resources: list[CourseResource]) -> dict:
    estimated = 20 + (p.difficulty or 1) * 15
    mastery_status = "review" if mastery >= REVIEW_THRESHOLD else "todo"
    return {
        "knowledgePointId": p.id,
        "knowledgePointName": p.name,
        "difficulty": p.difficulty or 1,
        "mastery": mastery,
        "masteryStatus": mastery_status,
        "estimatedMinutes": estimated,
        "resources": [r.title for r in resources[:3]],
        "reason": reason,
    }


def _path_payload(db: Session, user, path: LearningPath, items: list[PathItem]) -> dict:
    points = (
        db.query(KnowledgePoint)
        .filter(KnowledgePoint.course_id == path.course_id)
        .order_by(KnowledgePoint.order_no)
        .all()
    )
    point_map = {p.id: p for p in points}
    kp_ids = [p.id for p in points]
    resources = _resource_map(db, kp_ids)
    mastery = _mastery_map(db, user, kp_ids)
    skipped = sum(
        1 for p in points
        if not any(k in p.name for k in INTRO_KEYWORDS) and mastery.get(p.id, 0) >= MASTERY_THRESHOLD
    )
    goal_matched = any("目标相关" in (it.reason or "") for it in items)
    cold_start = any("冷启动" in (it.reason or "") for it in items)

    out_items = []
    total_minutes = 0
    for it in sorted(items, key=lambda x: x.order_no):
        kp = point_map.get(it.knowledge_point_id)
        if not kp:
            continue
        view = _item_view(kp, it.reason, mastery.get(kp.id, 0), resources.get(kp.id, []))
        total_minutes += view["estimatedMinutes"]
        view.update({"order": it.order_no, "reason": it.reason, "status": it.status})
        out_items.append(view)

    return {
        "pathId": path.id,
        "courseId": path.course_id,
        "status": path.status,
        "goal": path.goal,
        "coldStart": cold_start,
        "goalMatched": goal_matched,
        "summary": {
            "totalSteps": len(out_items),
            "estimatedMinutes": total_minutes,
            "skippedMastered": skipped,
            "goalMatched": goal_matched,
        },
        "items": out_items,
    }


def generate_path(db: Session, user, course_id: str, goal: str = "") -> dict:
    course = db.get(Course, course_id)
    if not course:
        raise AppError("课程不存在", 404)

    points = (
        db.query(KnowledgePoint)
        .filter(KnowledgePoint.course_id == course_id)
        .order_by(KnowledgePoint.order_no, KnowledgePoint.id)
        .all()
    )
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
        cold_start = not mastery
        resources = _resource_map(db, kp_ids)

        # 去掉课程说明/前言等非学习章节，不当作学习步骤
        candidates_all = [p for p in points if not any(k in p.name for k in INTRO_KEYWORDS)]
        if not candidates_all:
            candidates_all = points

        # 根据学习目标确定目标知识点，并沿先修关系向上收集所需前置知识点
        goal_without_course = (goal or '').replace(course.name, ' ')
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

        ordered = _topological_order(candidates)
        candidate_ids = {p.id for p in candidates}
        selected = []
        for p in ordered:
            m = mastery.get(p.id, 0)
            if m >= MASTERY_THRESHOLD:
                continue
            selected.append((p, m))

        items = []
        for idx, (p, m) in enumerate(selected, start=1):
            parts = []
            if p.id in targets:
                parts.append(f"目标相关：命中学习目标「{goal.strip()}」")
            if REVIEW_THRESHOLD <= m < MASTERY_THRESHOLD:
                parts.append(f"部分掌握（{m}%），建议复习巩固")
            if not parts:
                if cold_start:
                    parts.append("冷启动：按先修顺序推荐")
                elif p.prerequisite_id and p.prerequisite_id in candidate_ids:
                    pre = point_map[p.prerequisite_id]
                    parts.append(f"先修：{pre.name}")
                else:
                    parts.append("按课程先修顺序推荐")
            items.append(PathItem(
                path_id=path.id,
                knowledge_point_id=p.id,
                order_no=idx,
                reason="；".join(parts),
            ))
        db.add_all(items)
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
