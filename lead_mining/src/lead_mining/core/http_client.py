from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, Optional

import requests


ANTI_CRAWL_CODES = {403, 429, 444}
ANTI_CRAWL_MARKERS = (
    "验证码",
    "验证",
    "anti",
    "forbidden",
    "访问受限",
    "jsvmprt",
)


@dataclass
class HttpResult:
    ok: bool
    status_code: int
    text: str
    anti_crawl: bool
    error: str = ""


class RequestManager:
    def __init__(self, interval_seconds: float = 1.5, timeout_seconds: int = 20) -> None:
        self.interval_seconds = max(interval_seconds, 0.5)
        self.timeout_seconds = timeout_seconds
        self._last_request_at = 0.0
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "zh-CN,zh;q=0.9",
            }
        )

    def get(self, url: str, headers: Optional[Dict[str, str]] = None) -> HttpResult:
        self._sleep_if_needed()
        try:
            response = self.session.get(url, headers=headers, timeout=self.timeout_seconds)
            text = response.text or ""
            anti_crawl = response.status_code in ANTI_CRAWL_CODES or self._looks_like_anti_crawl(text)
            return HttpResult(
                ok=response.ok,
                status_code=response.status_code,
                text=text,
                anti_crawl=anti_crawl,
            )
        except requests.RequestException as exc:
            return HttpResult(
                ok=False,
                status_code=0,
                text="",
                anti_crawl=False,
                error=str(exc),
            )
        finally:
            self._last_request_at = time.time()

    def _sleep_if_needed(self) -> None:
        elapsed = time.time() - self._last_request_at
        if elapsed < self.interval_seconds:
            time.sleep(self.interval_seconds - elapsed)

    @staticmethod
    def _looks_like_anti_crawl(text: str) -> bool:
        sample = (text or "")[:1500].lower()
        return any(marker.lower() in sample for marker in ANTI_CRAWL_MARKERS)

