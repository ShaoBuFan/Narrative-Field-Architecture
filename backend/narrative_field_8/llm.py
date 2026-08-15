"""LLM 接口：DeepSeek（OpenAI 兼容）封装，含 JSON 重试与流式。"""
import json
import os
from openai import OpenAI
from .config import CONFIG, DEEPSEEK_MODEL, DEEPSEEK_URL

# ══════════════════════════════════════════════════════════════
# 4. DeepSeekLLM  ──  LLM 接口
# ══════════════════════════════════════════════════════════════

class DeepSeekLLM:
    """
    DeepSeek API 封装（OpenAI 兼容协议）。

    chat_json 在 JSON 解析失败时重试一次，并注入格式纠正提示。

    API key 解析顺序（先到先用）：
      1. 构造参数 api_key（显式传入优先）
      2. 环境变量 DEEPSEEK_API_KEY
      3. 环境变量 OPENAI_API_KEY（兼容 OpenAI 系工具链）
      4. settings.json → llm.api_key
    """

    def __init__(self, api_key: str | None = None, base_url: str = DEEPSEEK_URL):
        resolved: str | None = (api_key
                    or os.environ.get("DEEPSEEK_API_KEY")
                    or os.environ.get("OPENAI_API_KEY")
                    or CONFIG.llm.api_key)
        if not resolved:
            raise SystemExit(
                "未找到 API key：请设置环境变量 DEEPSEEK_API_KEY，"
                "或在 settings.json 的 llm.api_key 填入。"
            )
        self._client = OpenAI(api_key=resolved, base_url=base_url)

    def chat(self, system: str, user: str, temperature: float = 0.7) -> str:
        r = self._client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[{"role": "system", "content": system},
                      {"role": "user",   "content": user}],
            temperature=temperature,
        )
        return r.choices[0].message.content or ""

    def chat_stream(self, system: str, user: str, temperature: float = 0.7):
        """流式版 chat：逐块 yield delta 文本。供 SSE 对白打字机效果使用。"""
        r = self._client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[{"role": "system", "content": system},
                      {"role": "user",   "content": user}],
            temperature=temperature,
            stream=True,
        )
        for chunk in r:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta

    def chat_json(self, system: str, user: str, temperature: float = 0.3) -> dict:
        raw = self.chat(system + "\n只输出纯 JSON，不加 markdown。", user, temperature)
        try:
            return self._parse_json(raw)
        except json.JSONDecodeError:
            raw2 = self.chat(
                system + "\n你上次的输出不是合法 JSON。请只输出纯 JSON 对象，不含任何额外文字。",
                user, temperature=0.0,
            )
            return self._parse_json(raw2)

    @classmethod
    def _parse_json(cls, raw: str) -> dict:
        """剥 markdown 围栏后解析 JSON。chat_json 与流式累积共用。"""
        return json.loads(cls._strip_fences(raw))

    @staticmethod
    def _strip_fences(raw: str) -> str:
        raw = raw.strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:])
            if raw.endswith("```"):
                raw = raw[:raw.rfind("```")]
        return raw.strip()
