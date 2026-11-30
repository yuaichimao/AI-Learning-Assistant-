import hashlib
import math
import re
from dataclasses import dataclass

from app.core.config import get_settings

_CHUNK_SIZE = 240
_ASCII_RE = re.compile(r"[a-zA-Z0-9_]{2,}")
_CN_RE = re.compile(r"[\u4e00-\u9fff]")
EMBED_DIM = 128
STOP_TOKENS = {
    "什么", "怎么", "怎样", "区别", "不同", "哪些", "如何", "为什么", "可以", "一个", "这个", "那个",
    "以及", "或者", "是否", "的是", "是什", "么区", "么样", "一样", "分别", "介绍", "一下", "请问",
    "告诉", "我们", "你们", "他们", "就是", "不是", "有什", "有什么", "有哪", "哪些", "的话", "关于",
}


@dataclass
class Chunk:
    resource_id: str
    title: str
    text: str
    score: float = 0.0

    def as_source(self) -> dict:
        return {"resourceId": self.resource_id, "title": self.title, "snippet": self.text[:80]}


def split_chunks(content: str, size: int = _CHUNK_SIZE) -> list[str]:
    """把短行合并成约 240 字的片段，避免 PPT 每行都变成孤立片段。"""
    lines = [p.strip() for p in re.split(r"\n+", content or "") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for line in lines:
        while len(line) > size:
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.append(line[:size])
            line = line[size:]
        if not line:
            continue
        if buf and len(buf) + len(line) + 1 > size:
            chunks.append(buf)
            buf = line
        elif buf:
            buf = buf + "\n" + line
        else:
            buf = line
    if buf:
        chunks.append(buf)
    return chunks

def tokenize(text: str) -> list[str]:
    tokens = [w.lower() for w in _ASCII_RE.findall(text)]
    cn = "".join(_CN_RE.findall(text))
    tokens += [cn[i:i + 2] for i in range(len(cn) - 1)]
    return tokens


def hash_embedding(text: str, dim: int = EMBED_DIM) -> list[float]:
    """确定性哈希向量，避免本地/离线环境依赖 Embedding 模型下载。"""
    vec = [0.0] * dim
    for token in tokenize(text):
        digest = hashlib.md5(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else vec


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class RetrievalService:
    def __init__(self, use_chroma: bool | None = None):
        settings = get_settings()
        self.use_chroma = settings.use_chroma if use_chroma is None else use_chroma
        self._collection = None

    def _get_collection(self):
        if self._collection is not None:
            return self._collection
        import chromadb

        settings = get_settings()
        client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
        self._collection = client.get_or_create_collection(settings.chroma_collection)
        return self._collection

    def search(self, course_id: str, question: str, top_k: int = 5, resources=None) -> list[Chunk]:
        """优先用 Chroma；不可用或未开启时回退本地关键词检索。"""
        if self.use_chroma:
            try:
                return self._search_chroma(course_id, question, top_k)
            except Exception:
                pass
        return self._search_local(course_id, question, top_k, resources or [])

    def _search_chroma(self, course_id: str | None, question: str, top_k: int) -> list[Chunk]:
        collection = self._get_collection()
        kwargs = {
            "query_embeddings": [hash_embedding(question)],
            "n_results": top_k,
        }
        if course_id:
            kwargs["where"] = {"course_id": course_id}
        res = collection.query(**kwargs)
        chunks: list[Chunk] = []
        for doc, meta, dist in zip(
            res.get("documents", [[]])[0],
            res.get("metadatas", [[]])[0],
            res.get("distances", [[]])[0],
        ):
            chunks.append(Chunk(meta["resource_id"], meta["title"], doc, 1.0 - float(dist)))
        return chunks

    def _search_local(self, course_id: str, question: str, top_k: int, resources) -> list[Chunk]:
        q_tokens = {t for t in tokenize(question) if t not in STOP_TOKENS}
        if not q_tokens:
            return []
        scored: list[Chunk] = []
        for resource in resources:
            if getattr(resource, "status", "approved") != "approved":
                continue
            title_tokens = set(tokenize(resource.title or ""))
            for text in split_chunks(resource.content or ""):
                body_tokens = set(tokenize(text))
                body_hit = q_tokens & body_tokens
                title_hit = q_tokens & title_tokens
                if not body_hit and not title_hit:
                    continue
                # 正文命中为主，标题命中给一半权重加分，避免整章片段同分
                score = (sum(len(t) for t in body_hit) + 0.5 * sum(len(t) for t in title_hit)) / (len(q_tokens) + 1)
                scored.append(Chunk(resource.id, resource.title, text, round(score, 4)))
        scored.sort(key=lambda c: c.score, reverse=True)
        return scored[:top_k]
