import copy
import re
import time
import uuid

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import (
    AICallLog,
    AIConversation,
    ChatMessage,
    Course,
    CourseResource,
    KnowledgePoint,
    LearningRecord,
)
from app.providers import DeepSeekProvider, MockProvider, ProviderError
from app.services import qa_service, recommend_service, resource_service
from app.services.compliance import check_compliance
from app.services.retrieval_service import RetrievalService

PATH_KEYWORDS = ["学习路径", "学习顺序", "先学什么", "怎么学", "学习计划", "学习路线", "推荐路径", "规划学习"]
PROFILE_KEYWORDS = ["学习画像", "掌握情况", "我掌握", "薄弱", "学习进度", "已学", "没掌握", "不会哪些"]
RESOURCE_KEYWORDS = ["资料库", "有哪些资料", "有什么资料", "有哪些课件", "教学资料", "资源列表", "资料列表"]
WEB_KEYWORDS = ["联网搜索", "联网查", "网上搜", "网络搜索", "上网查", "搜索一下", "搜一下", "帮我搜", "查最新", "最新消息", "百度一下", "google", "网页搜索", "网上查"]


class AgentService:
    """轻量对话式 Agent：意图识别 + 工具调用 + 检索增强 + 模型组织回答。"""

    def __init__(self, db: Session, user):
        self.db = db
        self.user = user

    @staticmethod
    def detect_intent(question: str) -> str:
        q = (question or "").lower()
        if any(k in q for k in PATH_KEYWORDS):
            return "path"
        if any(k in q for k in PROFILE_KEYWORDS):
            return "profile"
        if any(k in q for k in RESOURCE_KEYWORDS):
            return "resources"
        if any(k in q for k in WEB_KEYWORDS):
            return "web_search"
        return "qa"

    def _log_blocked(self, message: str) -> None:
        """合规拦截也写入 AI 调用日志，便于管理员追溯。"""
        try:
            provider = qa_service._resolve_provider(self.db)
            self.db.add(AICallLog(
                id=f"l_{uuid.uuid4().hex[:10]}",
                user_id=self.user.id,
                agent="chat",
                scene="qa",
                provider=getattr(provider, "name", "mock") or "mock",
                model=getattr(provider, "model", "mock") or "mock",
                latency_ms=0,
                status="blocked",
                error=(message or "合规检查未通过")[:1000],
            ))
            self.db.commit()
        except Exception:
            self.db.rollback()

    def _prepare(self, course_id: str | None, question: str, session_id: str | None = None) -> dict:
        try:
            check_compliance(question)
        except AppError as exc:
            self._log_blocked(exc.message)
            raise
        if not course_id:
            raise AppError("请选择课程", 400)
        course = self.db.get(Course, course_id)
        if not course:
            raise AppError("课程不存在", 404)

        intent = self.detect_intent(question)
        conversation = self.db.get(AIConversation, session_id) if session_id else None
        if conversation is not None and (conversation.student_id != self.user.id or conversation.course_id != course_id):
            raise AppError("会话不存在", 404)

        history = []
        if conversation is None:
            conversation = AIConversation(
                id=f"c_{uuid.uuid4().hex[:10]}",
                student_id=self.user.id,
                course_id=course_id,
                title=question[:30],
            )
            self.db.add(conversation)
            self.db.flush()
        else:
            rows = (
                self.db.query(ChatMessage)
                .filter(ChatMessage.conversation_id == conversation.id)
                .order_by(ChatMessage.created_at.desc())
                .limit(40)
                .all()
            )
            rows.reverse()
            older = [r.content.strip() for r in rows[:-8] if r.role == "user" and r.content and r.content.strip()][-4:]
            if older:
                history.append({"role": "context", "content": "更早关注过的问题：" + "；".join(x[:80] for x in older)})
            history += [{"role": r.role, "content": (r.content or "")[:800]} for r in rows[-8:]]

        self.db.add(ChatMessage(
            id=f"m_{uuid.uuid4().hex[:10]}_u",
            conversation_id=conversation.id,
            role="user",
            content=question,
        ))

        provider = qa_service._resolve_provider(self.db)
        started = time.perf_counter()
        if intent == "path":
            prompt, notice, sources, status = self._tool_path(course, question, history)
        elif intent == "profile":
            prompt, notice, sources, status = self._tool_profile(course, question, history)
        elif intent == "resources":
            prompt, notice, sources, status = self._tool_resources(course, question, history)
        else:
            prompt, notice, sources, status = self._qa_or_web(course, question, intent, history, provider)
        return {
            "conversation": conversation,
            "course": course,
            "provider": provider,
            "prompt": prompt,
            "notice": notice,
            "sources": sources,
            "status": status,
            "intent": intent,
            "started": started,
        }

    def _log_call(self, provider, intent: str, started: float, status: str, error: str = "") -> None:
        self.db.add(AICallLog(
            id=f"l_{uuid.uuid4().hex[:10]}",
            user_id=self.user.id,
            agent="chat",
            scene=intent,
            provider=provider.name,
            model=getattr(provider, "model", "mock"),
            latency_ms=int((time.perf_counter() - started) * 1000),
            status=status,
            error=error,
        ))
        self.db.commit()

    def _save_assistant(self, conversation, content: str, sources: list) -> None:
        self.db.add(ChatMessage(
            id=f"m_{uuid.uuid4().hex[:10]}_a",
            conversation_id=conversation.id,
            role="assistant",
            content=content,
            sources=sources,
        ))
        self.db.commit()

    def answer(self, course_id: str | None, question: str, session_id: str | None = None) -> dict:
        ctx = self._prepare(course_id, question, session_id)
        provider = ctx["provider"]
        started = ctx["started"]
        try:
            answer = provider.generate(ctx["prompt"])
        except ProviderError as exc:
            self._log_call(provider, ctx["intent"], started, "error", str(exc))
            raise AppError("AI 服务暂时不可用，请稍后重试", 503)
        self._log_call(provider, ctx["intent"], started, "ok")
        self._save_assistant(ctx["conversation"], answer, ctx["sources"])
        return {
            "answer": answer,
            "sources": ctx["sources"],
            "conversationId": ctx["conversation"].id,
            "provider": provider.name,
            "knowledgeStatus": ctx["status"],
            "notice": ctx["notice"],
            "intent": ctx["intent"],
        }

    def _thinking_steps(self, ctx: dict) -> list[str]:
        intent_text = {
            "path": "生成学习路径", "profile": "查询学习画像", "resources": "查询资料库",
            "web_search": "网络搜索", "qa": "课程问答",
        }.get(ctx["intent"], ctx["intent"])
        steps = [f"识别意图：{intent_text}"]
        if ctx["intent"] in ("qa", "web_search"):
            status = ctx["status"]
            if status == "selected":
                steps.append(f"检索《{ctx['course'].name}》课程知识库，命中 {len(ctx['sources'])} 份资料")
            elif status == "expanded":
                steps.append(ctx["notice"] or f"扩大检索其他课程知识库，命中 {len(ctx['sources'])} 份资料")
            elif status == "web":
                steps.append(ctx["notice"] or "调用 Tavily 网络搜索获取参考资料")
            elif status == "uncovered":
                steps.append("知识库未覆盖，将结合通用知识回答")
            if getattr(ctx["provider"], "name", "mock") != "mock":
                steps.append("已执行查询扩展与候选片段重排")
        else:
            steps.append(ctx["notice"] or "调用对应工具完成查询")
        steps.append("正在生成回答…")
        return steps

    def stream_answer(self, course_id: str | None, question: str, session_id: str | None = None):
        """SSE 流式回答：先推送阶段/工具思考信息，再逐段推送模型生成内容。"""
        yield {"type": "status", "message": "正在分析问题并检索课程资料…"}
        try:
            ctx = self._prepare(course_id, question, session_id)
        except AppError as exc:
            yield {"type": "error", "message": exc.message}
            return

        provider = ctx["provider"]
        started = ctx["started"]
        yield {
            "type": "meta",
            "conversationId": ctx["conversation"].id,
            "courseId": ctx["course"].id,
            "courseName": ctx["course"].name,
            "intent": ctx["intent"],
            "knowledgeStatus": ctx["status"],
            "notice": ctx["notice"],
            "sources": ctx["sources"],
            "provider": provider.name,
        }
        for step in self._thinking_steps(ctx):
            yield {"type": "thinking", "delta": step + "\n"}
        yield {"type": "status", "message": "正在生成回答…"}

        parts = []
        try:
            stream_fn = getattr(provider, "stream_generate", None)
            if stream_fn:
                for kind, delta in stream_fn(ctx["prompt"]):
                    if kind == "reasoning":
                        yield {"type": "thinking", "delta": delta}
                    else:
                        parts.append(delta)
                        yield {"type": "content", "delta": delta}
            else:
                text = provider.generate(ctx["prompt"])
                parts.append(text)
                yield {"type": "content", "delta": text}
        except ProviderError as exc:
            self._log_call(provider, ctx["intent"], started, "error", str(exc))
            yield {"type": "error", "message": "AI 服务暂时不可用，请稍后重试"}
            return

        full = "".join(parts)
        self._log_call(provider, ctx["intent"], started, "ok")
        self._save_assistant(ctx["conversation"], full, ctx["sources"])
        yield {"type": "done", "answer": full, "conversationId": ctx["conversation"].id}

    # ---------- 工具 ----------
    @staticmethod
    def _tool_prompt(question: str, tool_name: str, context: str, history) -> str:
        hist = qa_service._history_text(history)
        return (
            "你是 AI 课程学习助手，以聊天方式回答学生问题。系统刚刚调用了工具，"
            f"工具名称：{tool_name}，工具结果如下。请根据工具结果用自然语言回答学生问题，"
            "不要编造工具结果之外的数据。\n"
            f"工具结果：\n{context}\n\n{hist}学生问题：{question}"
        )

    @staticmethod
    def _web_prompt(question: str, results: list[dict], history) -> str:
        hist = qa_service._history_text(history)
        lines = []
        for i, r in enumerate(results, start=1):
            lines.append(f"[{i + 1}] {r['title']}（{r['url']}）：{(r.get('content') or '')[:400]}")
        return (
            "你是 AI 课程学习助手，以聊天方式回答学生问题。下面是从网络搜索获取的参考资料，"
            "请结合这些资料回答并注明来源；资料不足时可以结合通用知识补充。\n"
            f"网络资料：\n" + "\n".join(lines) + f"\n\n{hist}学生问题：{question}"
        )

    def _tool_path(self, course: Course, question: str, history) -> tuple:
        data = recommend_service.generate_path(self.db, self.user, course.id)
        items = data.get("items", [])
        if items:
            lines = [f"{it['order']}. {it['knowledgePointName']}：{it['reason']}" for it in items]
        else:
            lines = ["当前课程知识点均已掌握，暂无新的学习路径。"]
        context = "已生成学习路径：\n" + "\n".join(lines)
        notice = f"已根据学习画像和先修关系生成学习路径（{len(items)} 个知识点），可前往“学习路径”页面查看章节路线图和分阶段计划。"
        return self._tool_prompt(question, "生成学习路径", context, history), notice, [], "path"

    def _tool_profile(self, course: Course, question: str, history) -> tuple:
        kps = (
            self.db.query(KnowledgePoint)
            .filter(KnowledgePoint.course_id == course.id)
            .order_by(KnowledgePoint.order_no)
            .all()
        )
        records = {
            r.knowledge_point_id: r.mastery
            for r in self.db.query(LearningRecord).filter(LearningRecord.student_id == self.user.id).all()
        }
        mastered = [k.name for k in kps if records.get(k.id, 0) >= 60]
        todo = [k.name for k in kps if records.get(k.id, 0) < 60]
        context = (
            f"课程：{course.name}\n"
            f"已掌握知识点：{'、'.join(mastered) if mastered else '暂无'}\n"
            f"未掌握/待学习知识点：{'、'.join(todo) if todo else '暂无'}"
        )
        notice = f"已读取你在《{course.name}》的学习画像"
        return self._tool_prompt(question, "查询学习画像", context, history), notice, [], "profile"

    def _tool_resources(self, course: Course, question: str, history) -> tuple:
        items = resource_service.list_library(self.db, course.id, "")
        if not items:
            context = f"《{course.name}》资料库暂无已审核资料。"
            notice = f"《{course.name}》资料库暂无资料"
            return self._tool_prompt(question, "查询资料库", context, history), notice, [], "resources"
        lines = [
            f"- {r['title']}（{r['chapterTitle']}，知识库版本 v{r['kbVersion']}）：{r['summary']}"
            for r in items[:8]
        ]
        context = f"《{course.name}》资料库共有 {len(items)} 份已审核资料：\n" + "\n".join(lines)
        sources = [
            {
                "resourceId": r["id"],
                "title": r["title"],
                "snippet": r["summary"][:80],
                "courseId": r["courseId"],
                "courseName": r["courseName"],
                "type": "resource",
            }
            for r in items[:5]
        ]
        notice = f"已从《{course.name}》资料库找到 {len(items)} 份已审核资料"
        return self._tool_prompt(question, "查询资料库", context, history), notice, sources, "resources"

    def _tavily_search(self, query: str) -> tuple[list[dict] | None, str]:
        from app.core.bootstrap import current_web_search_runtime

        runtime = current_web_search_runtime(self.db)
        if not runtime["enabled"] or not runtime["api_key"]:
            return None, "not_configured"
        try:
            resp = httpx.post(
                runtime["base_url"],
                json={
                    "api_key": runtime["api_key"],
                    "query": query,
                    "search_depth": "basic",
                    "max_results": 5,
                },
                timeout=min(get_settings().llm_timeout, 20.0),
            )
            resp.raise_for_status()
            results = []
            for item in resp.json().get("results", []):
                url = item.get("url") or ""
                if url:
                    results.append({
                        "title": item.get("title") or url,
                        "url": url,
                        "content": item.get("content") or "",
                    })
            return results[:5], ""
        except Exception as exc:
            return None, str(exc)

    @staticmethod
    def _web_sources(results: list[dict]) -> list[dict]:
        return [
            {
                "resourceId": f"web_{i}",
                "title": r["title"],
                "snippet": (r.get("content") or "")[:120],
                "url": r["url"],
                "courseName": "网络搜索",
                "type": "web",
            }
            for i, r in enumerate(results)
        ]

    # ---------- 检索增强：查询扩展 + 模型重排 ----------
    @staticmethod
    def _parse_keywords(text: str) -> list[str]:
        text = re.sub(r"^.*?[:：]", "", (text or "").strip())
        parts = re.split(r"[\s,，、;；\n]+", text)
        keywords = []
        for p in parts:
            p = p.strip(" -•·\"'“”")
            if 1 < len(p) <= 24 and p not in keywords and p not in {"关键词", "同义词"}:
                keywords.append(p)
            if len(keywords) >= 4:
                break
        return keywords

    @staticmethod
    def _with_timeout(provider, seconds: float):
        """给查询扩展/重排生成一个较短超时的 Provider 副本，避免增强步骤拖慢主回答。"""
        if not hasattr(provider, "timeout"):
            return provider
        copied = copy.copy(provider)
        copied.timeout = seconds
        return copied

    def _expand_query(self, provider, question: str, history=None) -> list[str]:
        """用同一个对话模型结合上下文扩写检索关键词；Mock 模式跳过。"""
        if getattr(provider, "name", "mock") == "mock":
            return []
        hist = qa_service._history_text(history[-4:]) if history else ""
        prompt = (
            "你是检索词扩展工具。请结合最近的对话，把最后的学生问题改写成 3 到 5 个用于检索课程课件的关键词或同义词，"
            "要保留问题真正问的主题（例如上一轮问栈和队列，这一轮问数据结构里有没有，就要包含栈、队列、数据结构），"
            "只输出关键词，用空格分隔，不要解释。\n"
            f"{hist}学生问题：{question}"
        )
        try:
            return self._parse_keywords(provider.generate(prompt))
        except Exception:
            return []

    def _mentioned_courses(self, text: str) -> list:
        """识别问题里直接提到的课程名，例如学生选着计组但问数据结构。"""
        t = (text or "").lower()
        aliases = {"计组": "计算机组成原理", "os": "操作系统", "c++": "C++程序设计", "cpp": "C++程序设计"}
        found = []
        for course in self.db.query(Course).order_by(Course.id).all():
            name = course.name or ""
            if name.lower() in t:
                found.append(course)
                continue
            for alias, target in aliases.items():
                if target == name and alias in t:
                    found.append(course)
                    break
        return found

    @staticmethod
    def _search_multi(course_id: str, queries: list[str], resources: list, top_k: int = 8) -> list:
        """多路关键词检索：原问题和扩展关键词分别检索后合并去重。"""
        merged = {}
        retrieval = RetrievalService()
        for q in queries:
            if not q:
                continue
            chunks = retrieval.search(course_id, q, top_k=top_k, resources=resources)
            for chunk in chunks:
                key = (chunk.resource_id, chunk.text)
                if key in merged:
                    merged[key].score += chunk.score
                else:
                    merged[key] = chunk
        ordered = sorted(merged.values(), key=lambda c: c.score, reverse=True)
        return ordered[:top_k]

    def _rerank_chunks(self, provider, question: str, chunks: list, top_k: int = 5) -> list:
        """候选片段多于 top_k 时，让同一个对话模型按相关度挑选。"""
        if len(chunks) <= top_k or getattr(provider, "name", "mock") == "mock":
            return chunks[:top_k]
        lines = []
        for i, c in enumerate(chunks, start=1):
            lines.append(f"{i}. {c.title}：{c.text[:120]}")
        prompt = (
            "你是检索结果排序工具。请根据学生问题，从下面候选资料中选出最相关的 5 段，"
            "按相关度从高到低只输出数字编号，用逗号分隔，不要解释。\n"
            f"学生问题：{question}\n候选资料：\n" + "\n".join(lines)
        )
        try:
            text = provider.generate(prompt)
            numbers = [int(x) for x in re.findall(r"\d+", text)]
        except Exception:
            return chunks[:top_k]
        picked, seen = [], set()
        for n in numbers:
            if 1 <= n <= len(chunks) and n not in seen:
                picked.append(chunks[n - 1])
                seen.add(n)
            if len(picked) >= top_k:
                break
        for i, c in enumerate(chunks, start=1):
            if len(picked) >= top_k:
                break
            if i not in seen:
                picked.append(c)
                seen.add(i)
        return picked

    @staticmethod
    def _needs_expansion(chunks, threshold: float = 0.45) -> bool:
        """本地检索已明确命中时跳过查询扩展，只有未命中或匹配很弱才额外调模型。"""
        if not chunks:
            return True
        return max((c.score for c in chunks), default=0.0) < threshold

    @staticmethod
    def _should_rerank(chunks, top_k: int = 5) -> bool:
        """候选前几名分数接近时才让模型重排；本地排序区分度明显时直接取前 top_k。"""
        if len(chunks) <= top_k:
            return False
        top = chunks[0].score
        kth = chunks[top_k - 1].score
        if top <= 0:
            return False
        return kth >= top * 0.75

    def _qa_or_web(self, course: Course, question: str, intent: str, history, provider=None) -> tuple:
        # 明确要求联网搜索时，优先尝试网络搜索
        if intent == "web_search":
            results, error = self._tavily_search(question)
            if results:
                return (
                    self._web_prompt(question, results, history),
                    "已使用 Tavily 网络搜索获取参考资料",
                    self._web_sources(results),
                    "web",
                )

        all_resources = self.db.query(CourseResource).filter(CourseResource.status == "approved").all()
        course_resources = [r for r in all_resources if ((r.chapter.course_id if r.chapter else "") or r.course_id or "") == course.id]
        resource_map = {r.id: r for r in all_resources}

        base_queries = [question]
        # 追问时把上一轮学生问题也作为检索词，避免“那它呢 / 数据结构里是不是也有”丢失主题
        if history:
            last_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
            if last_user and any(w in question for w in ["它", "这个", "那个", "那", "还有", "也", "刚才", "上面", "前面", "是不是", "为什么"]):
                base_queries.append(last_user)
        base_queries = list(dict.fromkeys(base_queries))

        mentioned = self._mentioned_courses(question)
        mentioned_ids = {c.id for c in mentioned}

        def retrieve(query_list):
            scope_local = "selected"
            notice_local = ""
            kb_local = f"《{course.name}》知识库"
            found: list = []
            # 1) 问题里明确提到其他课程名称时，优先检索被提到的课程知识库
            if mentioned_ids:
                mentioned_resources = [
                    r for r in all_resources if ((r.chapter.course_id if r.chapter else "") or r.course_id or "") in mentioned_ids
                ]
                found = self._search_multi("", query_list, mentioned_resources, top_k=8)
                if found:
                    names = [c.name for c in mentioned]
                    kb_local = "、".join(f"《{n}》" for n in names) + "知识库"
                    if course.id not in mentioned_ids or len(mentioned_ids) > 1:
                        scope_local = "expanded"
                        notice_local = f"问题中提到了{kb_local}，已优先检索该课程知识库"
            # 2) 否则先查当前所选课程，并与其他课程比较相关度
            if not found:
                selected_chunks = self._search_multi(course.id, query_list, course_resources, top_k=8)
                all_chunks = self._search_multi("", query_list, all_resources, top_k=8)
                selected_top = max((c.score for c in selected_chunks), default=0.0)
                all_top = max((c.score for c in all_chunks), default=0.0)
                if selected_chunks and all_top <= selected_top * 1.35:
                    found = selected_chunks
                elif selected_chunks and all_top > selected_top * 1.35:
                    other_chunks = []
                    for c in all_chunks:
                        r = resource_map.get(c.resource_id)
                        rid_course = ((r.chapter.course_id if r.chapter else "") or r.course_id or "") if r else ""
                        if rid_course and rid_course != course.id:
                            other_chunks.append(c)
                    if other_chunks:
                        found = other_chunks
                        scope_local = "expanded"
                        names = []
                        for c in found:
                            r = resource_map.get(c.resource_id)
                            rid_course = ((r.chapter.course_id if r.chapter else "") or r.course_id or "") if r else ""
                            co = self.db.get(Course, rid_course) if rid_course else None
                            if co and co.name not in names:
                                names.append(co.name)
                        kb_local = "、".join(f"《{n}》" for n in names) + "知识库"
                        notice_local = f"所选课程《{course.name}》匹配度较低，已优先引用{kb_local}中更相关的内容"
                    else:
                        found = selected_chunks
                else:
                    # 所选课程没有命中，扩大检索全部课程
                    if all_chunks:
                        found = all_chunks
                        scope_local = "expanded"
                        names = []
                        for c in found:
                            r = resource_map.get(c.resource_id)
                            rid_course = ((r.chapter.course_id if r.chapter else "") or r.course_id or "") if r else ""
                            co = self.db.get(Course, rid_course) if rid_course else None
                            if co and co.name not in names:
                                names.append(co.name)
                        kb_local = "、".join(f"《{n}》" for n in names) + "知识库"
                        notice_local = f"所选课程《{course.name}》知识库未命中，已扩大检索到{kb_local}"
            return found, scope_local, notice_local, kb_local

        chunks, scope, notice, kb_desc = retrieve(base_queries)
        # 本地检索已命中且分数足够时不再做一次 LLM 查询扩展；未命中/弱命中才扩展后重查
        if provider is not None and getattr(provider, "name", "mock") != "mock" and self._needs_expansion(chunks):
            expanded = self._expand_query(self._with_timeout(provider, 25.0), question, history)
            if expanded:
                expanded_queries = list(dict.fromkeys(base_queries + expanded))
                new_chunks, new_scope, new_notice, new_kb = retrieve(expanded_queries)
                if new_chunks:
                    chunks, scope, notice, kb_desc = new_chunks, new_scope, new_notice, new_kb
        if chunks:
            if self._should_rerank(chunks, top_k=5):
                chunks = self._rerank_chunks(self._with_timeout(provider, 25.0), question, chunks, top_k=5)
            else:
                chunks = chunks[:5]
            sources = qa_service._sources_with_course(self.db, chunks, resource_map)
            prompt = qa_service.build_prompt(question, chunks, kb_desc, history)
            return prompt, notice, sources, scope

        # 本地知识库未命中：尝试网络搜索补充，再不行才用通用知识回答并提示知识库未覆盖
        results, error = self._tavily_search(question)
        if results:
            return (
                self._web_prompt(question, results, history),
                f"所选课程《{course.name}》知识库未命中，且其他课程知识库也无相关资料，已通过网络搜索获取参考资料",
                self._web_sources(results),
                "web",
            )
        notice = "知识库未覆盖，以下回答基于通用知识生成，请注意核对"
        if error and error != "not_configured":
            notice += "（网络搜索暂不可用）"
        elif error == "not_configured" and intent == "web_search":
            notice = "网络搜索未配置，知识库未覆盖，以下回答基于通用知识生成，请注意核对"
        prompt = qa_service.build_prompt(question, [], "", history)
        return prompt, notice, [], "uncovered"
