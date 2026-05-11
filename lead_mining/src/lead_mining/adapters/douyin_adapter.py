from __future__ import annotations

import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Tuple

from bs4 import BeautifulSoup

from lead_mining.adapters.base import BaseAdapter
from lead_mining.core.http_client import RequestManager
from lead_mining.core.parser import parse_douyin_render_data
from lead_mining.core.types import CrawlIssue, RawComment


class DouyinAdapter(BaseAdapter):
    def __init__(self, cfg: Dict[str, Any], request_manager: RequestManager) -> None:
        self.cfg = cfg
        self.request_manager = request_manager
        self.max_records = int(cfg.get("max_records", 20))
        self.keywords = cfg.get("keywords", []) or []

    def collect(self) -> Tuple[List[RawComment], List[CrawlIssue]]:
        issues: List[CrawlIssue] = []
        out: List[RawComment] = []
        keywords = self.keywords or ["装修"]

        for kw in keywords:
            if len(out) >= self.max_records:
                break
            url = f"https://www.douyin.com/discover/{urllib.parse.quote(str(kw))}"
            res = self.request_manager.get(url)
            if not res.ok:
                issues.append(CrawlIssue("douyin", "request_failed", f"{kw}: {res.error}"))
                continue
            if res.anti_crawl:
                issues.append(
                    CrawlIssue("douyin", "anti_crawl_detected", f"{kw}: status={res.status_code}")
                )

            render_data = parse_douyin_render_data(res.text)
            if render_data:
                comments = self._extract_comment_like_data(render_data, kw, url)
                out.extend(comments)
                if comments:
                    continue

            # Fallback: capture visible video links only; mark waiting for RPA.
            out.extend(self._extract_visible_links_as_pending(res.text, kw))

        if not out:
            issues.append(
                CrawlIssue(
                    "douyin",
                    "empty_result",
                    "Public anonymous pages are strongly anti-crawl. Mark as RPA fallback.",
                )
            )
        return out[: self.max_records], issues

    def _extract_comment_like_data(
        self, render_data: Dict[str, Any], keyword: str, page_link: str
    ) -> List[RawComment]:
        results: List[RawComment] = []
        now = datetime.now()

        stack: List[Any] = [render_data]
        seen = 0
        while stack and seen < 12000 and len(results) < 10:
            current = stack.pop()
            seen += 1
            if isinstance(current, dict):
                if {"nickname", "text"} <= set(current.keys()):
                    text = str(current.get("text") or "").strip()
                    if text:
                        results.append(
                            RawComment(
                                source=f"douyin_render_data:{keyword}",
                                platform="douyin",
                                crawl_time=now,
                                content_link=page_link,
                                nickname=str(current.get("nickname") or ""),
                                comment_text=text,
                                comment_time=str(current.get("create_time") or ""),
                                competitor="",
                                meta={"mode": "render_data"},
                            )
                        )
                for value in current.values():
                    stack.append(value)
            elif isinstance(current, list):
                stack.extend(current[:20])
        return results

    def _extract_visible_links_as_pending(self, html: str, keyword: str) -> List[RawComment]:
        soup = BeautifulSoup(html, "html.parser")
        out: List[RawComment] = []
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/video/" not in href:
                continue
            full = href if href.startswith("http") else f"https://www.douyin.com{href}"
            if full in seen:
                continue
            seen.add(full)
            out.append(
                RawComment(
                    source=f"douyin_pending:{keyword}",
                    platform="douyin",
                    crawl_time=datetime.now(),
                    content_link=full,
                    nickname="",
                    comment_text="",
                    comment_time="",
                    competitor="",
                    meta={"mode": "pending_rpa"},
                )
            )
            if len(out) >= 5:
                break
        return out

