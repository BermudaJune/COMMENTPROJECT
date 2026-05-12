from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from lead_mining.core.types import CrawlIssue, RawComment


@dataclass
class FetchRequest:
    platform: str
    keywords: List[str]
    competitor_accounts: List[str]
    start_time: Optional[str] = None
    end_time: Optional[str] = None


class RealCommentFetcher(ABC):
    @abstractmethod
    def fetch(self, request: FetchRequest) -> Tuple[List[RawComment], List[CrawlIssue]]:
        raise NotImplementedError

    @abstractmethod
    def fetch_multi(self, requests: List[FetchRequest]) -> Tuple[List[RawComment], List[CrawlIssue]]:
        raise NotImplementedError

