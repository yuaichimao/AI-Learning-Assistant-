import json
import time

import httpx

from app.core.config import Settings, get_settings


class ProviderError(Exception):
    pass


class LLMProvider:
    name = "base"

    def generate(self, prompt: str, max_tokens: int | None = None) -> str:
        raise NotImplementedError


class DeepSeekProvider(LLMProvider):
    name = "deepseek"

    def __init__(self, settings: Settings):
        self.base_url = settings.llm_base_url.rstrip("/")
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model
        self.timeout = settings.llm_timeout

    def generate(self, prompt: str, max_tokens: int | None = None) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        try:
            resp = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
        except Exception as exc:  # network, timeout, malformed response
            raise ProviderError(f"LLM 调用失败: {exc}") from exc

    def stream_generate(self, prompt: str):
        """按 SSE 读取流式回答，逐段产出 ('content'|'reasoning', text)。"""
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "stream": True,
        }
        try:
            with httpx.stream("POST", url, headers=headers, json=payload, timeout=self.timeout) as resp:
                resp.raise_for_status()
                for raw in resp.iter_lines():
                    if not raw:
                        continue
                    line = raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else raw
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue
                    choices = obj.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    if reasoning:
                        yield ("reasoning", reasoning)
                    content = delta.get("content")
                    if content:
                        yield ("content", content)
        except Exception as exc:
            raise ProviderError(f"LLM 流式调用失败: {exc}") from exc


class MockProvider(LLMProvider):
    name = "mock"

    def stream_generate(self, prompt: str):
        full = self.generate(prompt)
        step = 4
        for i in range(0, len(full), step):
            yield ("content", full[i:i + step])
            time.sleep(0.01)

    def generate(self, prompt: str, max_tokens: int | None = None) -> str:
        if "知识库未覆盖" in prompt:
            return "（Mock 模式）知识库未覆盖，以下为基于通用知识的示例回答：这个问题可以从基本概念和学习方法入手分析，配置 DeepSeek API 后可获得正式回答。"
        if "网络资料：" in prompt:
            context = prompt.split("网络资料：", 1)[1].split("学生问题：", 1)[0].strip()
            first = context[:150].replace("\n", " ")
            return f"（Mock 模式）根据网络搜索结果整理的示例回答：{first}"
        if "工具结果：" in prompt:
            context = prompt.split("工具结果：", 1)[1].split("学生问题：", 1)[0].strip()
            first = context[:150].replace("\n", " ")
            return f"（Mock 模式）根据工具结果整理的示例回答：{first}"
        if "课程资料：" in prompt:
            context = prompt.split("课程资料：", 1)[1].split("学生问题：", 1)[0].strip()
            first = context[:150].replace("\n", " ")
            return f"（Mock 模式）根据课程资料生成的示例回答：{first}"
        if "学生问题：" in prompt:
            question = prompt.split("学生问题：", 1)[1].strip()
            return f"（Mock 模式）已收到问题：{question}。配置 DeepSeek API 后可获得正式回答。"
        return "（Mock 模式）根据课程资料生成的示例回答"


def get_provider(settings: Settings | None = None) -> LLMProvider:
    settings = settings or get_settings()
    if settings.llm_enabled and settings.llm_api_key:
        return DeepSeekProvider(settings)
    return MockProvider()
