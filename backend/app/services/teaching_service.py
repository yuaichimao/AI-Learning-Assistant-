import html
import re

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import (
    Chapter,
    Course,
    CourseResource,
    KnowledgePoint,
    LearningRecord,
    ResourceKnowledgePoint,
    User,
)
from app.providers import MockProvider, ProviderError
from app.services import qa_service

STATUS_TEXT = {"todo": "未掌握", "review": "不熟练", "mastered": "熟练"}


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
