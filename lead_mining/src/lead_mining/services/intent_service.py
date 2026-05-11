from __future__ import annotations

import json
import re
from typing import Any, Dict, List


AREA_RE = re.compile(r"(\d{2,3})\s*平")
BUDGET_RE = re.compile(r"(\d{1,3})\s*([万wW])")


def extract_need(comment_text: str, regions: List[str]) -> Dict[str, Any]:
    text = (comment_text or "").strip()
    area_match = AREA_RE.search(text)
    budget_match = BUDGET_RE.search(text)

    region = ""
    for r in regions:
        if r and r in text:
            region = r
            break

    return {
        "region": region,
        "area_ping": int(area_match.group(1)) if area_match else None,
        "budget_wan": int(budget_match.group(1)) if budget_match else None,
        "style": _detect_style(text),
        "package_type": _detect_package(text),
        "time_hint": _detect_time_hint(text),
        "keywords": [kw for kw in ("交房", "翻新", "全包", "半包", "避坑") if kw in text],
    }


def need_to_json(need: Dict[str, Any]) -> str:
    return json.dumps(need, ensure_ascii=False)


def score_intent(comment_text: str, need: Dict[str, Any]) -> int:
    score = 2
    text = comment_text or ""

    if any(k in text for k in ("求推荐", "有没有", "哪家", "想找")):
        score += 2
    if any(k in text for k in ("全包", "半包", "施工", "设计", "报价")):
        score += 2
    if need.get("area_ping"):
        score += 1
    if need.get("budget_wan"):
        score += 1
    if need.get("region"):
        score += 1
    if need.get("time_hint"):
        score += 1
    return max(1, min(score, 10))


def _detect_style(text: str) -> str:
    for style in ("现代简约", "奶油", "原木", "北欧", "新中式", "轻奢"):
        if style in text:
            return style
    return ""


def _detect_package(text: str) -> str:
    if "全包" in text:
        return "全包"
    if "半包" in text:
        return "半包"
    return ""


def _detect_time_hint(text: str) -> str:
    for token in ("交房", "本月", "下月", "月底", "尽快"):
        if token in text:
            return token
    return ""

