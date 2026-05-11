from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Tuple

from lead_mining.core.types import CrawlIssue, RawComment


class BaseAdapter(ABC):
    @abstractmethod
    def collect(self) -> Tuple[List[RawComment], List[CrawlIssue]]:
        raise NotImplementedError

