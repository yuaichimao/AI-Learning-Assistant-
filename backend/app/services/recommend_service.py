import html
import json
import math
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
    User,
)
from app.providers import MockProvider, ProviderError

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
                selected_chapter_ids: set[str]) -> str:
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
            suffix = "" if pre.id in candidate_ids else "（已熟练）"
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
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(raw[start:end + 1])
    except Exception:
        return None


def _agent_plan(db: Session, course: Course, selected_titles: list[str], candidates: list[KnowledgePoint],
                mastery: dict, kp_chapter: dict, chapters: dict, default_items: list[dict]) -> tuple[list[KnowledgePoint], dict, str, str]:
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
            reason = _reason_for(p, m, point_map, candidate_ids, cid, ch_title, selected_set)
            default_items.append({
                "knowledgePointId": p.id,
                "masteryStatus": "review" if m >= REVIEW_THRESHOLD else "todo",
                "reason": reason,
            })

        agent_points, agent_reasons, advice, agent_mode = _agent_plan(
            db, course, selected_titles, candidates, mastery, kp_chapter, chapter_map, default_items
        )

        items = []
        for idx, p in enumerate(agent_points, start=1):
            m = mastery.get(p.id, 0)
            cid = kp_chapter.get(p.id, "")
            ch_title = chapter_map.get(cid, {}).get("title", "")
            fallback = _reason_for(p, m, point_map, candidate_ids, cid, ch_title, selected_set)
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
        chapter = (
            db.query(Chapter)
            .filter(Chapter.course_id == kp.course_id)
            .order_by(Chapter.order_no, Chapter.id)
            .all()
        )
        chapter = next((c for c in chapter if c.order_no == kp.order_no), chapter[0] if chapter else None)
    if not resources and chapter:
        resources = db.query(CourseResource).filter(
            CourseResource.chapter_id == chapter.id,
            CourseResource.status == "approved",
        ).all()
    return {
        "course": course,
        "chapter": chapter,
        "resources": resources,
        "content": "\n".join((r.content or "") for r in resources)[:6000],
    }


def _fallback_html(kp: KnowledgePoint, ctx: dict, mastery: int) -> str:
    course = ctx["course"]
    chapter = ctx["chapter"]
    content = ctx["content"].strip()
    paras = [p.strip() for p in re.split(r"\n+", content) if p.strip()][:8]
    excerpt = "".join(f"<p>{html.escape(p[:320])}</p>" for p in paras) or "<p>暂无课程资料正文，请结合课堂笔记补充。</p>"
    state = "未掌握" if mastery < 30 else ("不熟练" if mastery < 80 else "熟练")
    tips = {
        "未掌握": "建议先阅读核心概念，再结合课件中的例子完成一次复述和练习。",
        "不熟练": "建议先回顾易错点，再通过例题或代码练习巩固，并在一周内复习一次。",
        "熟练": "建议快速回顾并尝试综合应用，可把时间投入到后续知识点。",
    }[state]
    course_name = course.name if course else ""
    chapter_title = chapter.title if chapter else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(kp.name)} - 教学页面</title>
<style>
body {{ margin: 0; padding: 32px; background: #f4f8fc; color: #1f2937; font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif; line-height: 1.85; }}
.page {{ max-width: 860px; margin: 0 auto; background: #fff; border-radius: 16px; padding: 32px 38px; box-shadow: 0 8px 28px rgba(24, 58, 92, .12); }}
h1 {{ margin: 0 0 8px; color: #174267; font-size: 28px; }}
h2 {{ margin: 26px 0 10px; color: #1f4e79; font-size: 19px; border-left: 4px solid #2f6ea3; padding-left: 10px; }}
.meta {{ color: #64748b; font-size: 13px; margin-bottom: 18px; }}
.tag {{ display: inline-block; padding: 2px 10px; border-radius: 12px; background: #eef5fc; color: #1f4e79; font-size: 12px; margin-right: 6px; }}
.card {{ background: #f8fbfe; border: 1px solid #dce8f3; border-radius: 10px; padding: 14px 18px; }}
ul {{ padding-left: 22px; }}
.excerpt p {{ margin: 8px 0; }}
.small {{ color: #8a98a8; font-size: 12px; }}
</style>
</head>
<body>
<div class="page">
  <h1>{html.escape(kp.name)}</h1>
  <div class="meta">{html.escape(course_name)} · {html.escape(chapter_title)} · 难度 {kp.difficulty or 1} · 当前状态：{state}</div>
  <span class="tag">学习目标</span>
  <div class="card">
    <ul>
      <li>理解「{html.escape(kp.name)}」的基本概念和适用场景。</li>
      <li>能够结合课程资料说明其关键步骤、性质或实现要点。</li>
      <li>能够完成相关基础练习，并判断常见错误。</li>
    </ul>
  </div>
  <h2>核心内容</h2>
  <div class="excerpt">{excerpt}</div>
  <h2>学习建议</h2>
  <div class="card">{html.escape(tips)}</div>
  <h2>自测与思考</h2>
  <div class="card">
    <ul>
      <li>用自己的话解释「{html.escape(kp.name)}」的核心思想。</li>
      <li>结合课件中的例子，说明该知识点的关键步骤或易错点。</li>
      <li>如果换一个题目条件，这个知识点应如何应用？</li>
    </ul>
  </div>
  <p class="small">本页面由课程学习助手根据课程资料自动生成，请结合课件原文核对。</p>
</div>
</body>
</html>"""


def _extract_html(text: str) -> str | None:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:html)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
    lower = raw.lower()
    start = lower.find("<!doctype")
    if start < 0:
        start = lower.find("<html")
    end = lower.rfind("</html>")
    if start >= 0 and end > start:
        raw = raw[start:end + 7]
    if "<html" not in raw.lower() or "</html>" not in raw.lower():
        return None
    raw = re.sub(r"<script\b[^>]*>.*?</script>", "", raw, flags=re.IGNORECASE | re.DOTALL)
    return raw


def _llm_html(db: Session, kp: KnowledgePoint, ctx: dict, mastery: int) -> str | None:
    try:
        from app.services import qa_service
        provider = qa_service._resolve_provider(db)
        if isinstance(provider, MockProvider):
            return None
        provider.timeout = min(float(getattr(provider, "timeout", 45) or 45), 45.0)
        course = ctx["course"]
        chapter = ctx["chapter"]
        state = "未掌握" if mastery < 30 else ("不熟练" if mastery < 80 else "熟练")
        prompt = (
            "你是课程教学页面生成助手。请根据下面的课程资料，为指定知识点生成一个完整、可直接打开的 HTML 教学页面。\n"
            f"课程：{course.name if course else ''}\n章节：{chapter.title if chapter else ''}\n"
            f"知识点：{kp.name}\n难度：{kp.difficulty or 1}\n学生当前状态：{state}\n"
            "要求：\n"
            "1. 页面包含学习目标、核心概念、重点难点、例子或练习、小结和自测题；\n"
            "2. 使用内联 style 写 CSS，不引用外部 CSS/JS/字体，不使用 JavaScript；\n"
            "3. 内容要围绕课程资料，不要编造资料之外的事实；\n"
            "4. 只输出完整 HTML 代码，从 <!DOCTYPE html> 到 </html>，不要输出解释或 Markdown 代码块。\n"
            f"课程资料节选：\n{ctx['content'][:5000]}"
        )
        raw = provider.generate(prompt)
        return _extract_html(raw)
    except (ProviderError, AppError, Exception):
        return None


def generate_teaching_html(db: Session, user: User, kp_id: str) -> dict:
    kp = db.get(KnowledgePoint, kp_id)
    if not kp:
        raise AppError("知识点不存在", 404)
    ctx = _kp_context(db, kp)
    record = db.query(LearningRecord).filter(
        LearningRecord.student_id == user.id,
        LearningRecord.knowledge_point_id == kp.id,
    ).first()
    mastery = record.mastery if record else 0
    mode = "llm"
    content = _llm_html(db, kp, ctx, mastery)
    if not content:
        content = _fallback_html(kp, ctx, mastery)
        mode = "template"
    return {
        "knowledgePointId": kp.id,
        "title": kp.name,
        "filename": f"{kp.name}-教学页面.html",
        "html": content,
        "mode": mode,
    }
