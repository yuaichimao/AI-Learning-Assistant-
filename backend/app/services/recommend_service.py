import html
import json
import math
import time
import httpx
import re
import uuid
from collections import defaultdict, deque

from sqlalchemy import and_, or_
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
    User,
)
from app.providers import MockProvider, ProviderError
from app.services.ai_log_service import log_ai_call

MASTERY_THRESHOLD = 80
REVIEW_THRESHOLD = 30
INTRO_KEYWORDS = ("课程说明", "课程介绍", "前言")
STATUS_TEXT = {"todo": "未掌握", "review": "不熟练", "mastered": "熟练"}


def _mastery_state(mastery: int) -> str:
    if mastery >= MASTERY_THRESHOLD:
        return "mastered"
    if mastery >= REVIEW_THRESHOLD:
        return "review"
    return "todo"


def _is_intro_title(title: str) -> bool:
    return any(k in (title or "") for k in INTRO_KEYWORDS)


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
        db.query(ResourceKnowledgePoint.knowledge_point_id, CourseResource.chapter_id, CourseResource.category)
        .join(CourseResource, CourseResource.id == ResourceKnowledgePoint.resource_id)
        .join(Chapter, Chapter.id == CourseResource.chapter_id)
        .filter(Chapter.course_id == course_id)
        .all()
    )
    chapter_rank = {c.id: (c.order_no if c.order_no is not None else 1, c.id) for c in chapters}
    weights: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for kp_id, chapter_id, category in rows:
        # 课件是章节知识点的主来源；习题/课本的关联只作辅助，避免单份错挂的习题把知识点带偏
        weights[kp_id][chapter_id] += 100 if (category or "courseware") == "courseware" else 1
    kp_chapter: dict[str, str] = {}
    for kp_id, chapter_counts in weights.items():
        # 权重最高者优先；同权时按章节顺序取靠前章节，结果稳定
        kp_chapter[kp_id] = max(chapter_counts.items(), key=lambda item: (item[1], -chapter_rank.get(item[0], (999, ""))[0]))[0]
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
        chapter_points = [] if _is_intro_title(ch.title) else sorted(groups.get(ch.id, []), key=lambda x: (x.order_no or 1, x.id))
        for p in chapter_points:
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
            "intro": _is_intro_title(ch.title),
            "knowledgePoints": kp_views,
        })
    return {
        "courseId": course.id,
        "courseName": course.name,
        "chapters": chapter_views,
        "summary": summary,
    }


def _reason_for(point: KnowledgePoint, mastery: int, point_map: dict[str, KnowledgePoint],
                candidate_ids: set[str], chapter_id: str, chapter_title: str,
                selected_chapter_ids: set[str], mastery_map: dict | None = None) -> str:
    parts = []
    if chapter_id in selected_chapter_ids:
        parts.append(f"所选章节：{chapter_title}")
    else:
        parts.append(f"先修章节：{chapter_title}")
    if REVIEW_THRESHOLD <= mastery < MASTERY_THRESHOLD:
        parts.append(f"不熟练（{mastery}%），建议先复习巩固")
    if point.prerequisite_id:
        pre = point_map.get(point.prerequisite_id)
        if pre:
            pre_mastery = (mastery_map or {}).get(pre.id, 0)
            suffix = "（已熟练）" if pre_mastery >= MASTERY_THRESHOLD and pre.id not in candidate_ids else ""
            parts.append(f"先修：{pre.name}{suffix}")
    return "；".join(parts)[:190]


def _default_advice(selected_titles: list[str], items: list[dict], review_count: int) -> str:
    if not items:
        return "所选章节的知识点都已完成或达到熟练状态，暂无需要安排的步骤。"
    chapter_text = f"所选 {len(selected_titles)} 个章节" if selected_titles else "课程章节"
    if review_count:
        return f"路径推荐 Agent 已按{chapter_text}安排 {len(items)} 个步骤，其中 {review_count} 个不熟练知识点安排了复习巩固，并按先修关系补充了必要的前置知识点。"
    return f"路径推荐 Agent 已按{chapter_text}和知识点先修关系整理 {len(items)} 个学习步骤，每个步骤附有章节归属和学习理由。"


def _parse_agent_json(text: str) -> dict | None:
    raw = (text or "").strip()
    if not raw:
        return None
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S | re.I).strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I).strip()
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(raw[start:end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(raw):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(raw, idx)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def _agent_plan(db: Session, course: Course, selected_titles: list[str], candidates: list[KnowledgePoint],
                mastery: dict, kp_chapter: dict, chapters: dict, default_items: list[dict],
                user_id: str = "") -> tuple[list[KnowledgePoint], dict, str, str]:
    """真实模型下由路径推荐 Agent 调整顺序、理由和建议；Mock 或失败时返回规则结果。"""
    if not candidates:
        return [], {}, _default_advice(selected_titles, default_items, 0), "rule"
    by_id = {p.id: p for p in candidates}
    default_points = [by_id[i["knowledgePointId"]] for i in default_items if i["knowledgePointId"] in by_id]
    default_reasons = {i["knowledgePointId"]: i["reason"] for i in default_items}
    review_count = sum(1 for i in default_items if i["masteryStatus"] == "review")
    default_advice = _default_advice(selected_titles, default_items, review_count)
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
            "你是学习路径推荐 Agent。学生已经选择了要学习的章节，请根据章节结构、知识点状态和先修关系安排学习顺序。\n"
            f"课程：{course.name}\n所选章节：{'、'.join(selected_titles) if selected_titles else '全部章节'}\n"
            "候选知识点（已包含所选章节知识点和必要先修，必须全部保留，不可新增或删除）：\n" + "\n".join(lines) + "\n"
            "要求：\n"
            "1. 先修知识点必须排在后续知识点之前；\n"
            "2. 不熟练知识点应安排复习巩固并适当靠前；\n"
            "3. 优先围绕学生选择的章节组织学习顺序；为补齐先修而加入的其他章节知识点放在对应位置；\n"
            "4. 每个知识点给出一句个性化理由，并给出整条路径的学习建议。\n"
            '只输出 JSON：{"advice":"总体建议","items":[{"knowledgePointId":"kp_1","reason":"理由"}]}'
        )
        started = time.perf_counter()
        try:
            raw = provider.generate(prompt)
        except Exception as exc:
            log_ai_call(db, user_id, "path", "path_plan", provider, started, "error", str(exc))
            raise
        obj = _parse_agent_json(raw)
        log_ai_call(db, user_id, "path", "path_plan", provider, started,
                    "ok" if obj and isinstance(obj.get("items"), list) else "error",
                    "" if obj and isinstance(obj.get("items"), list) else "模型返回格式无法解析")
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
        if not _is_intro_title(chapter_titles.get(kp_chapter.get(p.id, ""), ""))
        and mastery.get(p.id, 0) >= MASTERY_THRESHOLD
    )
    selected_ids = [x for x in (path.chapter_ids or "").split(",") if x]
    selected_set = set(selected_ids)
    selected_chapters = [
        {"chapterId": c.id, "chapterTitle": c.title}
        for c in chapters if c.id in selected_set
    ]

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
        chapter_id = kp_chapter.get(kp.id, "")
        if state == "review":
            review_steps += 1
            priority = "复习巩固"
        else:
            new_steps += 1
            priority = "章节学习" if chapter_id in selected_set else "先修补课"
        view = {
            "order": it.order_no,
            "knowledgePointId": kp.id,
            "knowledgePointName": kp.name,
            "difficulty": kp.difficulty or 1,
            "mastery": m,
            "masteryStatus": state,
            "statusText": STATUS_TEXT[state],
            "priority": priority,
            "estimatedMinutes": 10 + (kp.difficulty or 1) * 5,
            "resources": [r.title for r in resources.get(kp.id, [])[:3]],
            "chapterId": chapter_id,
            "chapterName": chapter_titles.get(chapter_id, ""),
            "reason": it.reason,
            "status": it.status,
        }
        total_minutes += view["estimatedMinutes"]
        out_items.append(view)

    # 按章节组织成学习阶段，便于前端展示章节路线图和分阶段计划
    stage_map = {}
    stages = []
    for item in out_items:
        cid = item.get("chapterId") or ""
        if cid not in stage_map:
            stage = {
                "stageNo": len(stages) + 1,
                "chapterId": cid,
                "chapterTitle": item.get("chapterName") or "未分章",
                "type": "章节学习" if cid in selected_set else "先修补齐",
                "totalSteps": 0,
                "totalMinutes": 0,
                "reviewSteps": 0,
                "newSteps": 0,
                "estimatedDays": 1,
                "knowledgePointIds": [],
            }
            stages.append(stage)
            stage_map[cid] = stage
        stage = stage_map[cid]
        stage["totalSteps"] += 1
        stage["totalMinutes"] += item["estimatedMinutes"]
        stage["knowledgePointIds"].append(item["knowledgePointId"])
        if item["masteryStatus"] == "review":
            stage["reviewSteps"] += 1
        else:
            stage["newSteps"] += 1
        item["stageNo"] = stage["stageNo"]
        item["stageType"] = stage["type"]
    stage_chapter_ids = [st["chapterId"] for st in stages if st.get("chapterId")]
    chapter_resources = defaultdict(list)
    if stage_chapter_ids:
        rows = db.query(CourseResource).filter(
            CourseResource.chapter_id.in_(stage_chapter_ids),
            CourseResource.status == "approved",
        ).order_by(CourseResource.created_at).all()
        for res in rows:
            chapter_resources[res.chapter_id].append({
                "id": res.id,
                "title": res.title,
                "fileType": res.file_type,
            })
    for stage in stages:
        stage["estimatedDays"] = max(1, math.ceil(stage["totalMinutes"] / 60))
        stage["resources"] = chapter_resources.get(stage.get("chapterId", ""), [])
    estimated_days = max(1, math.ceil(total_minutes / 60)) if out_items else 0

    advice = path.advice or (
        "路径推荐 Agent 已按所选章节和先修关系生成学习路径。" if out_items
        else "所选章节的知识点都已完成或达到熟练状态，暂无需要安排的步骤。"
    )
    cold_start = not any(mastery.get(p.id, 0) for p in points)
    return {
        "pathId": path.id,
        "courseId": path.course_id,
        "status": path.status,
        "selectedChapterIds": selected_ids,
        "selectedChapters": selected_chapters,
        "coldStart": cold_start,
        "advice": advice,
        "agentMode": path.agent_mode or "rule",
        "summary": {
            "totalSteps": len(out_items),
            "estimatedMinutes": total_minutes,
            "estimatedDays": estimated_days,
            "skippedMastered": skipped,
            "selectedChapters": len(selected_chapters),
            "stageCount": len(stages),
            "reviewSteps": review_steps,
            "newSteps": new_steps,
        },
        "stages": stages,
        "items": out_items,
    }


def generate_path(db: Session, user, course_id: str, chapter_ids: list[str] | None = None) -> dict:
    course = db.get(Course, course_id)
    if not course:
        raise AppError("课程不存在", 404)

    chapters, points, kp_chapter = _course_structure(db, course_id)
    if not points:
        raise AppError("课程暂无知识点，无法生成学习路径", 404)

    chapter_map = {c.id: {"title": c.title, "orderNo": c.order_no} for c in chapters}
    chapter_kp_ids = defaultdict(list)
    for p in points:
        chapter_kp_ids[kp_chapter.get(p.id, "")].append(p.id)

    if chapter_ids:
        valid_selected = [cid for cid in chapter_ids if cid in chapter_map]
        if not valid_selected:
            raise AppError("所选章节不存在", 400)
        selected_ids = [cid for cid in valid_selected if not _is_intro_title(chapter_map[cid]["title"])]
    else:
        selected_ids = [
            c.id for c in chapters
            if not _is_intro_title(c.title) and chapter_kp_ids.get(c.id)
        ]
        if not selected_ids:
            selected_ids = [c.id for c in chapters if chapter_kp_ids.get(c.id)]
    if not selected_ids:
        raise AppError("所选章节暂无学习知识点", 400)
    selected_set = set(selected_ids)
    selected_titles = [chapter_map[cid]["title"] for cid in selected_ids]

    path = LearningPath(
        id=f"p_{uuid.uuid4().hex[:10]}",
        student_id=user.id,
        course_id=course_id,
        goal="",
        chapter_ids=",".join(selected_ids),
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

        intro_chapters = {c.id for c in chapters if _is_intro_title(c.title)}
        selected_kp_ids = {
            p.id for p in points
            if kp_chapter.get(p.id) in selected_set and kp_chapter.get(p.id) not in intro_chapters
        }
        include = set(selected_kp_ids)
        stack = list(selected_kp_ids)
        while stack:
            cur = point_map.get(stack.pop())
            if not cur or not cur.prerequisite_id:
                continue
            pre = point_map.get(cur.prerequisite_id)
            if not pre:
                continue
            pre_chapter = kp_chapter.get(pre.id, "")
            if pre_chapter in intro_chapters:
                continue
            pre_mastery = mastery.get(pre.id, 0)
            if pre_mastery >= MASTERY_THRESHOLD:
                continue
            if pre.id not in include:
                include.add(pre.id)
                stack.append(pre.id)

        candidates = [p for p in points if p.id in include and mastery.get(p.id, 0) < MASTERY_THRESHOLD]
        candidate_ids = {p.id for p in candidates}

        ordered = _topological_order(candidates)
        default_items = []
        for p in ordered:
            m = mastery.get(p.id, 0)
            cid = kp_chapter.get(p.id, "")
            ch_title = chapter_map.get(cid, {}).get("title", "")
            reason = _reason_for(p, m, point_map, candidate_ids, cid, ch_title, selected_set, mastery)
            default_items.append({
                "knowledgePointId": p.id,
                "masteryStatus": "review" if m >= REVIEW_THRESHOLD else "todo",
                "reason": reason,
            })

        agent_points, agent_reasons, advice, agent_mode = _agent_plan(
            db, course, selected_titles, candidates, mastery, kp_chapter, chapter_map, default_items, user.id
        )

        items = []
        for idx, p in enumerate(agent_points, start=1):
            m = mastery.get(p.id, 0)
            cid = kp_chapter.get(p.id, "")
            ch_title = chapter_map.get(cid, {}).get("title", "")
            fallback = _reason_for(p, m, point_map, candidate_ids, cid, ch_title, selected_set, mastery)
            reason = agent_reasons.get(p.id) or fallback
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


def _kp_context(db: Session, kp: KnowledgePoint) -> dict:
    course = db.get(Course, kp.course_id)
    links = db.query(ResourceKnowledgePoint).filter(
        ResourceKnowledgePoint.knowledge_point_id == kp.id
    ).all()
    resource_ids = [x.resource_id for x in links]
    resources = []
    if resource_ids:
        resources = db.query(CourseResource).filter(
            CourseResource.id.in_(resource_ids),
            CourseResource.status == "approved",
        ).all()
    chapter = None
    if resources:
        chapter = db.get(Chapter, resources[0].chapter_id)
    if not chapter:
        chapter_list = (
            db.query(Chapter)
            .filter(Chapter.course_id == kp.course_id)
            .order_by(Chapter.order_no, Chapter.id)
            .all()
        )
        chapter = next((c for c in chapter_list if c.order_no == kp.order_no), chapter_list[0] if chapter_list else None)
    if not resources and chapter:
        resources = db.query(CourseResource).filter(
            or_(
                CourseResource.chapter_id == chapter.id,
                and_(CourseResource.chapter_id.is_(None), CourseResource.course_id == chapter.course_id, CourseResource.scope == "course"),
            ),
            CourseResource.status == "approved",
        ).all()
    return {
        "course": course,
        "chapter": chapter,
        "resources": resources,
        "content": "\n".join((r.content or "") for r in resources)[:5000],
    }


def _fallback_teaching_data(kp: KnowledgePoint, ctx: dict, mastery: int) -> dict:
    content = ctx["content"].strip()
    raw_paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n+", content) if p.strip()]
    skip_prefix = ("西南交通大学", "计算机与人工智能学院", "§", "（", "(", "目录", "图表")
    skip_re = re.compile(r"^(\d{4}年\d{1,2}月|第\s*\d+\s*章)")
    paras = [
        p for p in raw_paras
        if len(p) >= 25 and not p.startswith(skip_prefix) and not skip_re.match(p)
    ]
    if not paras:
        paras = raw_paras
    concepts = []
    for i, para in enumerate(paras[:4], start=1):
        concepts.append({"title": f"讲解要点 {i}", "content": para[:280]})
    if not concepts:
        concepts = [{"title": "基本概念", "content": f"请结合课程资料理解「{kp.name}」的定义和用途。"}]
    state = "未掌握" if mastery < 30 else ("不熟练" if mastery < 80 else "熟练")
    advice = {
        "未掌握": "先理解核心概念，再结合课件例子完成一次复述和练习。",
        "不熟练": "先回顾易错点，再通过例题或练习巩固，并在一周内复习一次。",
        "熟练": "快速回顾后尝试综合应用，把更多时间投入后续知识点。",
    }[state]
    return {
        "objectives": [
            f"理解「{kp.name}」的基本概念和适用场景。",
            "能够结合课程资料说明关键步骤、性质或实现要点。",
            "能够完成相关基础练习并判断常见错误。",
        ],
        "concepts": concepts,
        "keyPoints": [
            f"掌握「{kp.name}」的核心定义与关键性质。",
            "注意概念之间的联系和常见易错点。",
            "结合课件示例理解其应用方式。",
        ],
        "example": {
            "title": "结合课件理解",
            "content": (paras[4] if len(paras) > 4 else paras[0])[:500] if paras else f"结合课程中的例子理解「{kp.name}」。",
        },
        "mistakes": [
            f"只背定义，忽略「{kp.name}」的适用条件和关键步骤。",
            "没有结合例子理解概念之间的区别和联系。",
        ],
        "summary": f"「{kp.name}」是本课程的重要知识点，需要掌握概念、关键步骤和典型应用。",
        "quiz": [
            {"question": f"用自己的话解释「{kp.name}」的核心思想。", "answer": "能说明定义、关键步骤或性质即可。"},
            {"question": f"结合一个例子说明「{kp.name}」的应用或易错点。", "answer": "结合课件例题或课堂练习作答。"},
        ],
        "advice": advice,
    }


def _as_str_list(value, limit: int) -> list[str]:
    out = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                item = item.get("content") or item.get("text") or item.get("title") or ""
            text = str(item).strip()
            if text:
                out.append(text[:500])
            if len(out) >= limit:
                break
    return out


def _normalize_teaching_data(obj, fallback: dict) -> dict:
    if not isinstance(obj, dict):
        return fallback
    data = {}
    objectives = _as_str_list(obj.get("objectives"), 4) or fallback["objectives"]
    data["objectives"] = objectives

    concepts = []
    raw_concepts = obj.get("concepts")
    if isinstance(raw_concepts, list):
        for c in raw_concepts[:5]:
            if isinstance(c, dict):
                title = str(c.get("title") or "").strip() or "核心概念"
                content = str(c.get("content") or c.get("text") or "").strip()
            else:
                title, content = "核心概念", str(c).strip()
            if content:
                concepts.append({"title": title[:60], "content": content[:600]})
    data["concepts"] = concepts or fallback["concepts"]
    data["keyPoints"] = _as_str_list(obj.get("keyPoints"), 5) or fallback["keyPoints"]

    example = obj.get("example")
    if isinstance(example, dict):
        data["example"] = {
            "title": str(example.get("title") or "示例").strip()[:80],
            "content": str(example.get("content") or example.get("text") or "").strip()[:800],
        }
    elif isinstance(example, str) and example.strip():
        data["example"] = {"title": "示例", "content": example.strip()[:800]}
    else:
        data["example"] = fallback["example"]

    data["mistakes"] = _as_str_list(obj.get("mistakes"), 4) or fallback["mistakes"]
    summary = obj.get("summary")
    data["summary"] = str(summary).strip()[:600] if summary else fallback["summary"]
    quiz = []
    raw_quiz = obj.get("quiz")
    if isinstance(raw_quiz, list):
        for q in raw_quiz[:4]:
            if isinstance(q, dict):
                question = str(q.get("question") or "").strip()
                answer = str(q.get("answer") or "").strip()
                if question:
                    quiz.append({"question": question[:300], "answer": answer[:500]})
            elif str(q).strip():
                quiz.append({"question": str(q).strip()[:300], "answer": ""})
    data["quiz"] = quiz or fallback["quiz"]
    advice = obj.get("advice")
    data["advice"] = str(advice).strip()[:500] if advice else fallback["advice"]
    return data


def _llm_teaching_data(db: Session, kp: KnowledgePoint, ctx: dict, mastery: int,
                       fallback: dict, user_id: str = "") -> dict | None:
    try:
        from app.services import qa_service
        provider = qa_service._resolve_provider(db)
        if isinstance(provider, MockProvider):
            return None
        provider.timeout = min(float(getattr(provider, "timeout", 25) or 25), 25.0)
        course = ctx["course"]
        chapter = ctx["chapter"]
        state = "未掌握" if mastery < 30 else ("不熟练" if mastery < 80 else "熟练")
        prompt = (
            "你是课程教学讲解助手。请像老师讲课一样，为指定知识点写一份教学讲解，重点讲清概念、步骤或原理，"
            "必要时举例和指出易错点，不要输出资料清单、网址或 HTML。\n"
            f"课程：{course.name if course else ''}\n章节：{chapter.title if chapter else ''}\n"
            f"知识点：{kp.name}\n难度：{kp.difficulty or 1}\n学生当前状态：{state}\n"
            "只输出 JSON，格式："
            '{"objectives":["目标"],"concepts":[{"title":"概念","content":"60字以内讲解"}],'
            '"keyPoints":["重点"],"example":{"title":"示例","content":"例题与讲解"},'
            '"mistakes":["常见错误"],"summary":"小结",'
            '"quiz":[{"question":"自测题","answer":"参考答案"}],"advice":"学习建议"}\n'
            "要求：概念 3 条，重点 3 条，常见错误 2 条，自测题 2 道，内容围绕课程资料。\n"
            f"课程资料节选：\n{ctx['content'][:700]}"
        )
        started = time.perf_counter()
        try:
            raw = provider.generate(prompt, max_tokens=900)
        except Exception as exc:
            log_ai_call(db, user_id, "path", "teaching_html", provider, started, "error", str(exc))
            raise
        obj = _parse_agent_json(raw)
        log_ai_call(db, user_id, "path", "teaching_html", provider, started,
                    "ok" if obj else "error", "" if obj else "模型返回格式无法解析")
        if not obj:
            return None
        return _normalize_teaching_data(obj, fallback)
    except (ProviderError, AppError, Exception):
        return None


def _render_teaching_html(kp: KnowledgePoint, ctx: dict, mastery: int, data: dict) -> str:
    course = ctx["course"]
    chapter = ctx["chapter"]
    state = "未掌握" if mastery < 30 else ("不熟练" if mastery < 80 else "熟练")
    course_name = html.escape(course.name if course else "")
    chapter_title = html.escape(chapter.title if chapter else "")
    title = html.escape(kp.name or "")
    objectives = "".join(f"<li>{html.escape(str(x))}</li>" for x in data.get("objectives", []))
    concepts = "".join(
        f'<div class="concept"><h3>{html.escape(str(c.get("title", "核心概念")))}</h3>'
        f'<p>{html.escape(str(c.get("content", "")))}</p></div>'
        for c in data.get("concepts", [])
    )
    key_points = "".join(f"<li>{html.escape(str(x))}</li>" for x in data.get("keyPoints", []))
    example = data.get("example") or {}
    example_title = html.escape(str(example.get("title", "示例")))
    example_content = html.escape(str(example.get("content", "")))
    mistakes = "".join(f"<li>{html.escape(str(x))}</li>" for x in data.get("mistakes", []))
    summary = html.escape(str(data.get("summary", "")))
    quiz_html = "".join(
        f'<details class="quiz"><summary>{html.escape(str(q.get("question", "")))}</summary>'
        f'<div class="answer">{html.escape(str(q.get("answer", "")) or "参考答案见课程资料")}</div></details>'
        for q in data.get("quiz", [])
    )
    advice = html.escape(str(data.get("advice", "")))

    template = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__TITLE__ - 教学讲解</title>
<style>
:root { --ink: #172033; --muted: #64748b; --line: #e2e8f0; --blue: #1f4e79; --blue-2: #2f6ea3; --soft: #f4f8fc; --green: #1e8449; }
* { box-sizing: border-box; }
body { margin: 0; background: #eef3f9; color: var(--ink); font-family: "Microsoft YaHei", "PingFang SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; line-height: 1.85; }
.hero { background: linear-gradient(135deg, #163a5c 0%, #1f4e79 55%, #2d6d93 100%); color: #fff; padding: 34px 28px 46px; }
.hero-inner { max-width: 1000px; margin: 0 auto; }
.breadcrumb { font-size: 13px; color: #cfe0f0; letter-spacing: .3px; }
.hero h1 { margin: 10px 0 14px; font-size: 32px; line-height: 1.35; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip { display: inline-flex; align-items: center; padding: 4px 12px; border-radius: 999px; background: rgba(255,255,255,.16); color: #f4f9ff; font-size: 12px; }
.container { max-width: 1000px; margin: -22px auto 38px; padding: 0 20px; }
.card { background: #fff; border: 1px solid var(--line); border-radius: 14px; padding: 20px 24px; box-shadow: 0 8px 24px rgba(18, 48, 80, .07); margin-bottom: 16px; }
.section-title { display: flex; align-items: center; gap: 10px; margin: 0 0 14px; font-size: 20px; color: var(--blue); }
.section-title span.no { width: 28px; height: 28px; border-radius: 9px; background: var(--blue); color: #fff; font-size: 13px; display: inline-flex; align-items: center; justify-content: center; }
ul.clean { margin: 0; padding-left: 22px; }
ul.clean li { margin: 7px 0; }
ul.key-points { margin: 0; padding: 0; list-style: none; }
ul.key-points li { position: relative; padding-left: 24px; margin: 9px 0; }
ul.key-points li::before { content: "✓"; position: absolute; left: 0; top: 0; color: var(--green); font-weight: bold; }
ul.mistakes { margin: 0; padding-left: 22px; color: #8a4b16; }
ul.mistakes li { margin: 7px 0; }
.concepts { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
.concept { border: 1px solid #dce8f3; background: #f9fcff; border-radius: 11px; padding: 14px 16px; }
.concept h3 { margin: 0 0 7px; font-size: 16px; color: var(--blue); }
.concept p { margin: 0; font-size: 14px; color: #475569; white-space: pre-wrap; }
.example { border-left: 4px solid var(--blue-2); background: #f4f8fc; border-radius: 0 10px 10px 0; padding: 14px 16px; }
.example h3 { margin: 0 0 6px; font-size: 15px; color: var(--blue); }
.example p { margin: 0; white-space: pre-wrap; font-size: 14px; }
.warn-box { background: #fff8ee; border: 1px solid #f0d7a0; border-radius: 10px; padding: 12px 16px; }
.quiz { border: 1px solid #e3ebf3; border-radius: 9px; padding: 11px 14px; margin: 9px 0; background: #fff; }
.quiz summary { cursor: pointer; font-weight: 600; color: #334155; outline: none; }
.answer { margin-top: 8px; padding-top: 8px; border-top: 1px dashed #dbe5ef; color: #475569; font-size: 14px; }
.advice-box { background: #f0f8f3; border: 1px solid #c9e5d3; border-radius: 10px; padding: 12px 16px; color: #27603f; }
.footer { text-align: center; color: #8a98a8; font-size: 12px; margin: 10px 0 28px; }
@media (max-width: 600px) { .hero { padding: 24px 18px 40px; } .hero h1 { font-size: 24px; } .card { padding: 16px; } }
@media print { body { background: #fff; } .card { box-shadow: none; } }
</style>
</head>
<body>
<header class="hero">
  <div class="hero-inner">
    <div class="breadcrumb">__COURSE__ · __CHAPTER__</div>
    <h1>__TITLE__</h1>
    <div class="chips">
      <span class="chip">难度 __DIFFICULTY__</span>
      <span class="chip">当前状态：__STATE__</span>
      <span class="chip">教学讲解</span>
    </div>
  </div>
</header>
<main class="container">
  <section class="card">
    <h2 class="section-title"><span class="no">1</span>学习目标</h2>
    <ul class="clean">__OBJECTIVES__</ul>
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">2</span>核心概念讲解</h2>
    <div class="concepts">__CONCEPTS__</div>
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">3</span>重点难点</h2>
    <ul class="key-points">__KEY_POINTS__</ul>
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">4</span>示例讲解</h2>
    <div class="example"><h3>__EXAMPLE_TITLE__</h3><p>__EXAMPLE_CONTENT__</p></div>
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">5</span>常见错误</h2>
    <div class="warn-box"><ul class="mistakes">__MISTAKES__</ul></div>
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">6</span>本节小结</h2>
    <p style="margin:0">__SUMMARY__</p>
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">7</span>自测与思考</h2>
    __QUIZ__
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">8</span>学习建议</h2>
    <div class="advice-box">__ADVICE__</div>
  </section>
  <div class="footer">本页面由路径推荐 Agent 根据课程资料自动生成的教学讲解，请结合课件原文核对。</div>
</main>
</body>
</html>"""
    return (template
            .replace("__TITLE__", title)
            .replace("__COURSE__", course_name)
            .replace("__CHAPTER__", chapter_title)
            .replace("__DIFFICULTY__", str(kp.difficulty or 1))
            .replace("__STATE__", state)
            .replace("__OBJECTIVES__", objectives)
            .replace("__CONCEPTS__", concepts)
            .replace("__KEY_POINTS__", key_points)
            .replace("__EXAMPLE_TITLE__", example_title)
            .replace("__EXAMPLE_CONTENT__", example_content)
            .replace("__MISTAKES__", mistakes or "<li>暂无常见错误提示</li>")
            .replace("__SUMMARY__", summary)
            .replace("__QUIZ__", quiz_html or "<p>暂无自测题</p>")
            .replace("__ADVICE__", advice))


_TEACHING_CACHE: dict = {}


def generate_teaching_html(db: Session, user: User, kp_id: str) -> dict:
    kp = db.get(KnowledgePoint, kp_id)
    if not kp:
        raise AppError("知识点不存在", 404)
    record = db.query(LearningRecord).filter(
        LearningRecord.student_id == user.id,
        LearningRecord.knowledge_point_id == kp.id,
    ).first()
    mastery = record.mastery if record else 0
    try:
        from app.core.bootstrap import current_ai_runtime
        runtime = current_ai_runtime(db)
        cache_key = (kp.id, mastery, runtime.get("provider", "mock"), runtime.get("model", ""))
        if cache_key in _TEACHING_CACHE:
            return dict(_TEACHING_CACHE[cache_key])
    except Exception:
        cache_key = None
    ctx = _kp_context(db, kp)
    fallback = _fallback_teaching_data(kp, ctx, mastery)
    data = _llm_teaching_data(db, kp, ctx, mastery, fallback, user.id)
    mode = "llm" if data is not None else "template"
    if data is None:
        data = fallback
    content = _render_teaching_html(kp, ctx, mastery, data)
    result = {
        "knowledgePointId": kp.id,
        "title": kp.name,
        "filename": f"{kp.name}-教学页面.html",
        "html": content,
        "mode": mode,
    }
    if cache_key is not None:
        if len(_TEACHING_CACHE) >= 64:
            _TEACHING_CACHE.clear()
        _TEACHING_CACHE[cache_key] = result
    return result


# ---------- 章节级教学 HTML：一次生成一章，覆盖本章全部知识点 ----------

def _chapter_context(db: Session, chapter: Chapter) -> dict:
    course = db.get(Course, chapter.course_id)
    resources = db.query(CourseResource).filter(
        or_(
            CourseResource.chapter_id == chapter.id,
            and_(CourseResource.chapter_id.is_(None), CourseResource.course_id == chapter.course_id, CourseResource.scope == "course"),
        ),
        CourseResource.status == "approved",
    ).order_by(CourseResource.created_at).all()
    return {
        "course": course,
        "chapter": chapter,
        "resources": resources,
        "content": "\n".join((r.content or "") for r in resources)[:6000],
    }


def _chapter_points(db: Session, chapter: Chapter) -> list[KnowledgePoint]:
    _, points, kp_chapter = _course_structure(db, chapter.course_id)
    return sorted(
        [p for p in points if kp_chapter.get(p.id) == chapter.id],
        key=lambda p: (p.order_no or 1, p.id),
    )


def _fallback_chapter_teaching_data(chapter: Chapter, points: list[KnowledgePoint],
                                   mastery: dict[str, int], ctx: dict) -> dict:
    sections = []
    for kp in points:
        m = mastery.get(kp.id, 0)
        fb = _fallback_teaching_data(kp, ctx, m)
        sections.append({
            "knowledgePointId": kp.id,
            "name": kp.name,
            "difficulty": kp.difficulty or 1,
            "mastery": m,
            "statusText": STATUS_TEXT[_mastery_state(m)],
            "concepts": fb["concepts"],
            "keyPoints": fb["keyPoints"],
            "example": fb["example"],
            "mistakes": fb["mistakes"],
            "summary": fb["summary"],
        })
    objectives = [
        f"理解本章「{chapter.title}」中 {len(points)} 个知识点的基本概念和相互联系。",
        "能够结合课程资料说明各知识点的关键步骤、性质和应用场景。",
        "能够完成本章基础练习并判断常见错误。",
    ]
    overview = [
        {"title": s["name"], "content": s["summary"][:220]}
        for s in sections[:8]
    ]
    quiz = []
    for kp in points:
        fb = _fallback_teaching_data(kp, ctx, mastery.get(kp.id, 0))
        for q in fb.get("quiz", [])[:1]:
            quiz.append(q)
            if len(quiz) >= 4:
                break
        if len(quiz) >= 4:
            break
    summary = f"本章围绕「{chapter.title}」学习了 {', '.join(p.name for p in points[:8])} 等内容，需要把各知识点的概念、关键步骤和典型应用联系起来理解。"
    return {
        "objectives": objectives,
        "overview": overview,
        "knowledgePoints": sections,
        "summary": summary,
        "quiz": quiz or [{"question": "用本章知识框架复述各知识点的联系。", "answer": "结合课件整理概念、步骤和示例即可。"}],
        "advice": "先按章节顺序理解各知识点的概念和关系，再结合示例与自测检查掌握情况；不熟练的知识点建议安排一次复习。",
    }


def _normalize_chapter_teaching_data(obj, chapter: Chapter, points: list[KnowledgePoint],
                                      mastery: dict[str, int], fallback: dict) -> dict:
    if not isinstance(obj, dict):
        return fallback
    data = {}
    data["objectives"] = _as_str_list(obj.get("objectives"), 5) or fallback["objectives"]

    overview = []
    raw_overview = obj.get("overview")
    if isinstance(raw_overview, list):
        for item in raw_overview[:8]:
            if isinstance(item, dict):
                title = str(item.get("title") or "").strip() or "知识结构"
                content = str(item.get("content") or item.get("text") or "").strip()
            else:
                title, content = "知识结构", str(item).strip()
            if content:
                overview.append({"title": title[:60], "content": content[:400]})
    data["overview"] = overview or fallback["overview"]

    raw_sections = obj.get("knowledgePoints") if isinstance(obj.get("knowledgePoints"), list) else []
    used = set()
    sections = []
    for idx, kp in enumerate(points):
        fb_sec = fallback["knowledgePoints"][idx]
        match = None
        for j, sec in enumerate(raw_sections):
            if j in used or not isinstance(sec, dict):
                continue
            name = str(sec.get("name") or sec.get("title") or "").strip()
            if name and name == kp.name:
                match = j
                break
        if match is None:
            for j, sec in enumerate(raw_sections):
                if j in used or not isinstance(sec, dict):
                    continue
                name = str(sec.get("name") or sec.get("title") or "").strip()
                if name and kp.name and (kp.name in name or name in kp.name):
                    match = j
                    break
        if match is None and idx < len(raw_sections) and idx not in used and isinstance(raw_sections[idx], dict):
            name = str(raw_sections[idx].get("name") or raw_sections[idx].get("title") or "").strip()
            if not name:
                match = idx

        fb_full = {
            "objectives": [],
            "concepts": fb_sec["concepts"],
            "keyPoints": fb_sec["keyPoints"],
            "example": fb_sec["example"],
            "mistakes": fb_sec["mistakes"],
            "summary": fb_sec["summary"],
            "quiz": [],
            "advice": "",
        }
        if match is None:
            sections.append(fb_sec)
            continue
        used.add(match)
        norm = _normalize_teaching_data(raw_sections[match], fb_full)
        sections.append({
            **fb_sec,
            "concepts": norm["concepts"],
            "keyPoints": norm["keyPoints"],
            "example": norm["example"],
            "mistakes": norm["mistakes"],
            "summary": norm["summary"],
        })
    data["knowledgePoints"] = sections

    overview_for_norm = [{"title": c["title"], "content": c["content"]} for c in data["overview"][:4]]
    norm_tail = _normalize_teaching_data(
        {
            "objectives": data["objectives"],
            "concepts": overview_for_norm or [{"title": "章节概览", "content": chapter.title}],
            "keyPoints": [],
            "example": None,
            "mistakes": [],
            "summary": obj.get("summary"),
            "quiz": obj.get("quiz"),
            "advice": obj.get("advice"),
        },
        {
            "objectives": data["objectives"],
            "concepts": overview_for_norm or [{"title": "章节概览", "content": chapter.title}],
            "keyPoints": [],
            "example": {"title": "示例", "content": ""},
            "mistakes": [],
            "summary": fallback["summary"],
            "quiz": fallback["quiz"],
            "advice": fallback["advice"],
        },
    )
    data["summary"] = norm_tail["summary"]
    data["quiz"] = norm_tail["quiz"] or fallback["quiz"]
    data["advice"] = norm_tail["advice"] or fallback["advice"]
    return data


def _llm_chapter_teaching_data(db: Session, chapter: Chapter, points: list[KnowledgePoint],
                               mastery: dict[str, int], ctx: dict, fallback: dict,
                               user_id: str = "") -> dict | None:
    try:
        from app.services import qa_service
        provider = qa_service._resolve_provider(db)
        if isinstance(provider, MockProvider):
            return None
        provider.timeout = min(float(getattr(provider, "timeout", 60) or 60), 60.0)
        course = ctx["course"]
        kp_text = "；".join(
            f"{p.name}（难度{p.difficulty or 1}，当前{STATUS_TEXT[_mastery_state(mastery.get(p.id, 0))]}）"
            for p in points
        )
        prompt = (
            "你是课程教学讲解助手。请像老师讲课一样，为整章写一份教学讲解，先概述本章知识结构，"
            "再按顺序讲解本章每个知识点，讲清概念、步骤或原理，必要时举例并指出易错点；不要输出资料清单、网址或 HTML。\n"
            f"课程：{course.name if course else ''}\n章节：{chapter.title}\n本章知识点：{kp_text}\n"
            "只输出 JSON，格式："
            '{"objectives":["本章目标"],"overview":[{"title":"知识结构点","content":"60字以内"}],'
            '"knowledgePoints":[{"name":"知识点名称","concepts":[{"title":"概念","content":"60字以内讲解"}],'
            '"keyPoints":["重点"],"example":{"title":"示例","content":"例题与讲解"},'
            '"mistakes":["常见错误"],"summary":"该点小结"}],'
            '"summary":"本章小结","quiz":[{"question":"自测题","answer":"参考答案"}],"advice":"学习建议"}\n'
            "要求：knowledgePoints 必须覆盖本章全部知识点，名称和顺序与给定列表一致；每个知识点概念 2 条、重点 2 条、示例 1 个、常见错误 1 条、小结 1 句；"
            "本章目标 3 条、知识结构 3-5 条、自测题 2 道；内容只依据课程资料。\n"
            f"课程资料节选：\n{ctx['content'][:1200]}"
        )
        started = time.perf_counter()
        try:
            raw = provider.generate(prompt, max_tokens=2400)
        except Exception as exc:
            log_ai_call(db, user_id, "path", "chapter_teaching_html", provider, started, "error", str(exc))
            raise
        obj = _parse_agent_json(raw)
        log_ai_call(db, user_id, "path", "chapter_teaching_html", provider, started,
                    "ok" if obj else "error", "" if obj else "模型返回格式无法解析")
        if not obj:
            return None
        return _normalize_chapter_teaching_data(obj, chapter, points, mastery, fallback)
    except (ProviderError, AppError, Exception):
        return None


_CHAPTER_TEACHING_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__CHAPTER__ - 章节教学讲解</title>
<style>
:root { --ink: #172033; --muted: #64748b; --line: #e2e8f0; --blue: #1f4e79; --blue-2: #2f6ea3; --green: #1e8449; }
* { box-sizing: border-box; }
body { margin: 0; background: #eef3f9; color: var(--ink); font-family: "Microsoft YaHei", "PingFang SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; line-height: 1.85; }
.hero { background: linear-gradient(135deg, #163a5c 0%, #1f4e79 55%, #2d6d93 100%); color: #fff; padding: 34px 28px 46px; }
.hero-inner, .container { max-width: 1000px; margin-left: auto; margin-right: auto; }
.breadcrumb { font-size: 13px; color: #cfe0f0; }
.hero h1 { margin: 10px 0 14px; font-size: 32px; line-height: 1.35; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip { display: inline-flex; padding: 4px 12px; border-radius: 999px; background: rgba(255,255,255,.16); color: #f4f9ff; font-size: 12px; }
.container { margin-top: -22px; margin-bottom: 38px; padding: 0 20px; }
.card { background: #fff; border: 1px solid var(--line); border-radius: 14px; padding: 20px 24px; box-shadow: 0 8px 24px rgba(18, 48, 80, .07); margin-bottom: 16px; }
.section-title { display: flex; align-items: center; gap: 10px; margin: 0 0 14px; font-size: 20px; color: var(--blue); }
.section-title span.no { width: 28px; height: 28px; border-radius: 9px; background: var(--blue); color: #fff; font-size: 13px; display: inline-flex; align-items: center; justify-content: center; }
ul.clean { margin: 0; padding-left: 22px; }
ul.clean li { margin: 7px 0; }
ul.key-points { margin: 0; padding: 0; list-style: none; }
ul.key-points li { position: relative; padding-left: 24px; margin: 9px 0; }
ul.key-points li::before { content: "✓"; position: absolute; left: 0; top: 0; color: var(--green); font-weight: bold; }
ul.mistakes { margin: 0; padding-left: 22px; color: #8a4b16; }
ul.mistakes li { margin: 7px 0; }
.concepts { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
.concept { border: 1px solid #dce8f3; background: #f9fcff; border-radius: 11px; padding: 14px 16px; }
.concept h3 { margin: 0 0 7px; font-size: 16px; color: var(--blue); }
.concept p { margin: 0; font-size: 14px; color: #475569; white-space: pre-wrap; }
.example { border-left: 4px solid var(--blue-2); background: #f4f8fc; border-radius: 0 10px 10px 0; padding: 14px 16px; }
.example h3 { margin: 0 0 6px; font-size: 15px; color: var(--blue); }
.example p { margin: 0; white-space: pre-wrap; font-size: 14px; }
.warn-box { background: #fff8ee; border: 1px solid #f0d7a0; border-radius: 10px; padding: 12px 16px; }
.quiz { border: 1px solid #e3ebf3; border-radius: 9px; padding: 11px 14px; margin: 9px 0; background: #fff; }
.quiz summary { cursor: pointer; font-weight: 600; color: #334155; outline: none; }
.answer { margin-top: 8px; padding-top: 8px; border-top: 1px dashed #dbe5ef; color: #475569; font-size: 14px; }
.advice-box { background: #f0f8f3; border: 1px solid #c9e5d3; border-radius: 10px; padding: 12px 16px; color: #27603f; }
.section-label { margin: 22px 0 12px; font-size: 18px; font-weight: 700; color: var(--blue); }
.kp-block { border-left: 4px solid var(--blue-2); }
.kp-head { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.kp-no { width: 34px; height: 34px; border-radius: 10px; background: var(--blue); color: #fff; font-weight: 700; display: inline-flex; align-items: center; justify-content: center; flex: 0 0 auto; }
.kp-head h2 { margin: 0; font-size: 22px; color: var(--blue); }
.kp-meta { color: var(--muted); font-size: 13px; margin-top: 2px; }
.sub-title { margin: 16px 0 8px; font-size: 15px; font-weight: 700; color: #334155; }
.kp-summary { margin-top: 14px; padding: 10px 14px; background: #f4f8fc; border-radius: 9px; font-size: 14px; color: #334155; }
.footer { text-align: center; color: #8a98a8; font-size: 12px; margin: 10px 0 28px; }
@media (max-width: 600px) { .hero { padding: 24px 18px 40px; } .hero h1 { font-size: 24px; } .card { padding: 16px; } }
@media print { body { background: #fff; } .card { box-shadow: none; } }
</style>
</head>
<body>
<header class="hero">
  <div class="hero-inner">
    <div class="breadcrumb">__COURSE__ · __CHAPTER__</div>
    <h1>__CHAPTER__ · 章节教学讲解</h1>
    <div class="chips">__CHIPS__</div>
  </div>
</header>
<main class="container">
  <section class="card">
    <h2 class="section-title"><span class="no">1</span>本章学习目标</h2>
    <ul class="clean">__OBJECTIVES__</ul>
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">2</span>章节知识结构</h2>
    <div class="concepts">__OVERVIEW__</div>
  </section>
  <div class="section-label">分知识点讲解</div>
  __BLOCKS__
  <section class="card">
    <h2 class="section-title"><span class="no">3</span>本章小结</h2>
    <p style="margin:0">__SUMMARY__</p>
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">4</span>自测与思考</h2>
    __QUIZ__
  </section>
  <section class="card">
    <h2 class="section-title"><span class="no">5</span>学习建议</h2>
    <div class="advice-box">__ADVICE__</div>
  </section>
  <div class="footer">本页面由路径推荐 Agent 根据本章课程资料自动生成的教学讲解，请结合课件原文核对。</div>
</main>
</body>
</html>"""


def _render_chapter_teaching_html(chapter: Chapter, ctx: dict, points: list[KnowledgePoint],
                                  mastery: dict[str, int], data: dict) -> str:
    course = ctx["course"]
    course_name = html.escape(course.name if course else "")
    chapter_title = html.escape(chapter.title or "")
    objectives = "".join(f"<li>{html.escape(str(x))}</li>" for x in data.get("objectives", []))
    overview = "".join(
        f'<div class="concept"><h3>{html.escape(str(c.get("title", "知识结构")))}</h3>'
        f'<p>{html.escape(str(c.get("content", "")))}</p></div>'
        for c in data.get("overview", [])
    )
    blocks = []
    for idx, sec in enumerate(data.get("knowledgePoints", []), start=1):
        concepts = "".join(
            f'<div class="concept"><h3>{html.escape(str(c.get("title", "核心概念")))}</h3>'
            f'<p>{html.escape(str(c.get("content", "")))}</p></div>'
            for c in sec.get("concepts", [])
        )
        key_points = "".join(f"<li>{html.escape(str(x))}</li>" for x in sec.get("keyPoints", []))
        example = sec.get("example") or {}
        mistakes = "".join(f"<li>{html.escape(str(x))}</li>" for x in sec.get("mistakes", []))
        m = sec.get("mastery", 0)
        status_text = sec.get("statusText") or STATUS_TEXT[_mastery_state(m)]
        blocks.append(
            f'''<section class="card kp-block" id="kp-{idx}">
      <div class="kp-head">
        <div class="kp-no">{idx}</div>
        <div>
          <h2>{html.escape(str(sec.get("name", "")))}</h2>
          <div class="kp-meta">难度 {html.escape(str(sec.get("difficulty", 1)))} · 当前状态：{html.escape(str(status_text))}</div>
        </div>
      </div>
      <div class="sub-title">核心概念</div>
      <div class="concepts">{concepts}</div>
      <div class="sub-title">重点难点</div>
      <ul class="key-points">{key_points}</ul>
      <div class="sub-title">示例讲解</div>
      <div class="example"><h3>{html.escape(str(example.get("title", "示例")))}</h3><p>{html.escape(str(example.get("content", "")))}</p></div>
      <div class="sub-title">常见错误</div>
      <div class="warn-box"><ul class="mistakes">{mistakes or "<li>暂无常见错误提示</li>"}</ul></div>
      <div class="kp-summary">{html.escape(str(sec.get("summary", "")))}</div>
    </section>'''
        )
    summary = html.escape(str(data.get("summary", "")))
    quiz_html = "".join(
        f'<details class="quiz"><summary>{html.escape(str(q.get("question", "")))}</summary>'
        f'<div class="answer">{html.escape(str(q.get("answer", "")) or "参考答案见课程资料")}</div></details>'
        for q in data.get("quiz", [])
    )
    advice = html.escape(str(data.get("advice", "")))
    chips = f'<span class="chip">共 {len(points)} 个知识点</span><span class="chip">章节教学讲解</span>'
    return (_CHAPTER_TEACHING_TEMPLATE
            .replace("__CHAPTER__", chapter_title)
            .replace("__COURSE__", course_name)
            .replace("__CHIPS__", chips)
            .replace("__OBJECTIVES__", objectives)
            .replace("__OVERVIEW__", overview)
            .replace("__BLOCKS__", "".join(blocks))
            .replace("__SUMMARY__", summary)
            .replace("__QUIZ__", quiz_html or "<p>暂无自测题</p>")
            .replace("__ADVICE__", advice))


def generate_chapter_teaching_html(db: Session, user: User, chapter_id: str) -> dict:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise AppError("章节不存在", 404)
    points = _chapter_points(db, chapter)
    if not points:
        raise AppError("本章节暂无知识点，无法生成教学页面", 404)
    mastery = _mastery_map(db, user, [p.id for p in points])
    try:
        from app.core.bootstrap import current_ai_runtime
        runtime = current_ai_runtime(db)
        cache_key = (
            "chapter", chapter.id,
            tuple(mastery.get(p.id, 0) for p in points),
            runtime.get("provider", "mock"), runtime.get("model", ""),
        )
        if cache_key in _TEACHING_CACHE:
            return dict(_TEACHING_CACHE[cache_key])
    except Exception:
        cache_key = None
    ctx = _chapter_context(db, chapter)
    fallback = _fallback_chapter_teaching_data(chapter, points, mastery, ctx)
    data = _llm_chapter_teaching_data(db, chapter, points, mastery, ctx, fallback, user.id)
    mode = "llm" if data is not None else "template"
    if data is None:
        data = fallback
    content = _render_chapter_teaching_html(chapter, ctx, points, mastery, data)
    safe_title = re.sub(r'[\/:*?"<>|]', "_", chapter.title or "章节")
    result = {
        "chapterId": chapter.id,
        "chapterTitle": chapter.title,
        "knowledgePointIds": [p.id for p in points],
        "title": chapter.title,
        "filename": f"{safe_title}-章节教学页面.html",
        "html": content,
        "mode": mode,
    }
    if cache_key is not None:
        if len(_TEACHING_CACHE) >= 64:
            _TEACHING_CACHE.clear()
        _TEACHING_CACHE[cache_key] = result
    return result
