from __future__ import annotations

from pathlib import Path
from typing import List

import pandas as pd

from lead_mining.core.types import LeadRecord


OUTPUT_COLUMNS = [
    "线索来源",
    "平台",
    "抓取时间",
    "关联内容链接",
    "用户昵称",
    "评论原文",
    "提取需求",
    "意向评分",
    "建议触达话术",
    "关联竞品",
]


def export_leads(leads: List[LeadRecord], excel_path: str, csv_path: str) -> None:
    rows = [
        {
            "线索来源": x.source,
            "平台": x.platform,
            "抓取时间": x.crawl_time,
            "关联内容链接": x.content_link,
            "用户昵称": x.nickname,
            "评论原文": x.comment_text,
            "提取需求": x.extracted_need_json,
            "意向评分": x.intent_score,
            "建议触达话术": x.suggested_script,
            "关联竞品": x.competitor,
        }
        for x in leads
    ]
    df = pd.DataFrame(rows, columns=OUTPUT_COLUMNS)
    _ensure_parent(excel_path)
    _ensure_parent(csv_path)
    df.to_excel(excel_path, index=False)
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")


def _ensure_parent(path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
