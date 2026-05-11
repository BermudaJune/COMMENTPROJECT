from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Optional


@dataclass
class RawComment:
    source: str
    platform: str
    crawl_time: datetime
    content_link: str
    nickname: str
    comment_text: str
    comment_time: Optional[str]
    competitor: str = ""
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LeadRecord:
    source: str
    platform: str
    crawl_time: str
    content_link: str
    nickname: str
    comment_text: str
    extracted_need_json: str
    intent_score: int
    suggested_script: str
    competitor: str


@dataclass
class CrawlIssue:
    platform: str
    reason: str
    detail: str = ""
