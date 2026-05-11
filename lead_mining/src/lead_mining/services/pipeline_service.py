from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from lead_mining.core.types import LeadRecord, RawComment
from lead_mining.services.intent_service import extract_need, need_to_json, score_intent
from lead_mining.services.llm_service import LLMService


class LeadPipelineService:
    def __init__(self, cfg: Dict[str, Any]) -> None:
        filters = cfg.get("filters", {}) or {}
        self.regions = filters.get("regions", []) or []
        self.area_min = ((filters.get("area", {}) or {}).get("min"))
        self.area_max = ((filters.get("area", {}) or {}).get("max"))
        self.budget_min = ((filters.get("budget_wan", {}) or {}).get("min"))
        self.budget_max = ((filters.get("budget_wan", {}) or {}).get("max"))
        self.llm = LLMService(cfg.get("llm", {}) or {})

    def build_leads(self, comments: List[RawComment]) -> List[LeadRecord]:
        leads: List[LeadRecord] = []
        for c in comments:
            if not (c.comment_text or "").strip():
                continue
            need = extract_need(c.comment_text, self.regions)
            if not self._is_potential_renovation_lead(c.comment_text, need):
                continue
            if not self._pass_filters(need):
                continue
            score = score_intent(c.comment_text, need)
            script = self.llm.generate_script(need, c.comment_text)
            leads.append(
                LeadRecord(
                    source=c.source,
                    platform=c.platform,
                    crawl_time=c.crawl_time.isoformat(timespec="seconds"),
                    content_link=c.content_link,
                    nickname=c.nickname,
                    comment_text=c.comment_text,
                    extracted_need_json=need_to_json(need),
                    intent_score=score,
                    suggested_script=script,
                    competitor=c.competitor,
                )
            )
        leads.sort(key=lambda x: x.intent_score, reverse=True)
        return leads

    @staticmethod
    def _is_potential_renovation_lead(comment_text: str, need: Dict[str, Any]) -> bool:
        text = comment_text or ""
        intent_terms = (
            "装修",
            "交房",
            "半包",
            "全包",
            "施工",
            "设计",
            "工期",
            "户型",
            "翻新",
            "改造",
            "报价",
            "水电",
        )
        if any(t in text for t in intent_terms):
            return True
        # Structured demand signals also count as weak intent.
        if need.get("area_ping") and need.get("budget_wan"):
            return True
        return False

    def _pass_filters(self, need: Dict[str, Any]) -> bool:
        area = need.get("area_ping")
        budget = need.get("budget_wan")
        region = need.get("region")

        if self.regions and region and region not in self.regions:
            return False
        if area is not None and self.area_min is not None and area < self.area_min:
            return False
        if area is not None and self.area_max is not None and area > self.area_max:
            return False
        if budget is not None and self.budget_min is not None and budget < self.budget_min:
            return False
        if budget is not None and self.budget_max is not None and budget > self.budget_max:
            return False
        return True


def fill_min_records(leads: List[LeadRecord], min_count: int) -> List[LeadRecord]:
    if len(leads) >= min_count:
        return leads
    now = datetime.now().isoformat(timespec="seconds")
    for i in range(len(leads), min_count):
        leads.append(
            LeadRecord(
                source="system_placeholder",
                platform="mixed",
                crawl_time=now,
                content_link="",
                nickname=f"placeholder_{i + 1}",
                comment_text="占位线索：真实抓取不足，等待下一轮采集。",
                extracted_need_json='{"region":"","area_ping":null,"budget_wan":null}',
                intent_score=1,
                suggested_script="您好，欢迎提供户型与预算，我们将给出免费初版方案。",
                competitor="",
            )
        )
    return leads

