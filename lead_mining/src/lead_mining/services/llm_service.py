from __future__ import annotations

import os
from typing import Any, Dict

import requests


class LLMService:
    def __init__(self, llm_cfg: Dict[str, Any]) -> None:
        self.cfg = llm_cfg or {}
        self.enabled = bool(self.cfg.get("enabled", False))
        self.provider = str(self.cfg.get("provider", "openai_compatible")).strip()
        api_key_env = str(self.cfg.get("api_key_env", "OPENAI_API_KEY")).strip()
        base_url_env = str(self.cfg.get("base_url_env", "LLM_BASE_URL")).strip()
        self.api_key = str(self.cfg.get("api_key", "")).strip() or os.getenv(api_key_env, "").strip()
        self.base_url = (
            str(self.cfg.get("base_url", "")).strip()
            or os.getenv(base_url_env, "").strip()
            or "https://api.openai.com"
        ).rstrip("/")
        self.model = str(self.cfg.get("model", "gpt-4o-mini"))
        self.timeout = int(self.cfg.get("timeout_seconds", 30))

    def generate_script(self, need: Dict[str, Any], comment_text: str) -> str:
        if not self.enabled:
            return self._rule_based_script(need)
        try:
            if self.provider == "openai_compatible":
                return self._call_openai_compatible(need, comment_text)
        except Exception:
            pass
        return self._rule_based_script(need)

    def _call_openai_compatible(self, need: Dict[str, Any], comment_text: str) -> str:
        if not self.api_key:
            return self._rule_based_script(need)

        prompt = (
            "你是一名装修销售顾问。请根据用户评论输出 1 句不超过 60 字、礼貌且非骚扰的首触达话术。"
            f"\n用户评论：{comment_text}\n结构化需求：{need}"
        )
        url = f"{self.base_url}/v1/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "你是专业装修顾问，请输出简洁中文话术。"},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.3,
            "max_tokens": 120,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        return (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
            or self._rule_based_script(need)
        )

    @staticmethod
    def _rule_based_script(need: Dict[str, Any]) -> str:
        region = need.get("region") or "您所在城市"
        area = f"{need.get('area_ping')}平" if need.get("area_ping") else "您的户型"
        budget = f"{need.get('budget_wan')}万预算" if need.get("budget_wan") else "预算范围"
        return f"您好，我们可按{region}{area}提供1份{budget}装修方案和报价清单，方便发您参考吗？"

