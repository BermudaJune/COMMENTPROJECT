from __future__ import annotations

import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Tuple

from lead_mining.adapters.base import BaseAdapter
from lead_mining.core.http_client import RequestManager
from lead_mining.core.parser import parse_xhs_initial_state
from lead_mining.core.types import CrawlIssue, RawComment


class XiaohongshuAdapter(BaseAdapter):
    def __init__(self, cfg: Dict[str, Any], request_manager: RequestManager) -> None:
        self.cfg = cfg
        self.request_manager = request_manager
        self.max_records = int(cfg.get("max_records", 20))
        self.keywords = cfg.get("keywords", []) or []

    def collect(self) -> Tuple[List[RawComment], List[CrawlIssue]]:
        issues: List[CrawlIssue] = []
        out: List[RawComment] = []

        # MVP strategy:
        # 1) fetch public explore page
        # 2) read note ids and tokens from SSR data
        # 3) open each note detail page and try comment list
        # 4) if comment list unavailable (common for no-login), degrade to visible note desc/title
        home = self.request_manager.get("https://www.xiaohongshu.com/explore")
        if not home.ok:
            issues.append(CrawlIssue("xiaohongshu", "request_failed", home.error))
            return out, issues
        if home.anti_crawl:
            issues.append(CrawlIssue("xiaohongshu", "anti_crawl_detected", f"status={home.status_code}"))

        state = parse_xhs_initial_state(home.text)
        if not state:
            issues.append(CrawlIssue("xiaohongshu", "parse_failed", "window.__INITIAL_STATE__ not found"))
            return out, issues

        feeds = state.get("feed", {}).get("feeds", []) or []
        for feed in feeds:
            if len(out) >= self.max_records:
                break
            item = self._collect_one(feed)
            if item:
                out.extend(item)

        if not out:
            issues.append(
                CrawlIssue(
                    "xiaohongshu",
                    "empty_result",
                    "No visible comments available from no-login public pages; fallback data may be blocked by anti-crawl.",
                )
            )
        return out[: self.max_records], issues

    def _collect_one(self, feed: Dict[str, Any]) -> List[RawComment]:
        note_id = str(feed.get("id", "")).strip()
        xsec_token = str(feed.get("xsecToken", "")).strip()
        if not note_id:
            return []
        link = f"https://www.xiaohongshu.com/explore/{note_id}"
        if xsec_token:
            link = (
                f"{link}?xsec_token={urllib.parse.quote(xsec_token)}&xsec_source=pc_feed"
            )

        detail = self.request_manager.get(link)
        if not detail.ok:
            return []
        state = parse_xhs_initial_state(detail.text)
        if not state:
            return []

        note_detail_map = state.get("note", {}).get("noteDetailMap", {}) or {}
        note_data = note_detail_map.get(note_id) or next(iter(note_detail_map.values()), {})
        note = note_data.get("note", {}) or {}
        comments_data = note_data.get("comments", {}) or {}
        comments = comments_data.get("list", []) or []
        crawl_time = datetime.now()

        records: List[RawComment] = []
        if comments:
            for comment in comments:
                user = comment.get("user_info", {}) or {}
                records.append(
                    RawComment(
                        source="xhs_public_comment",
                        platform="xiaohongshu",
                        crawl_time=crawl_time,
                        content_link=link,
                        nickname=str(user.get("nickname") or ""),
                        comment_text=str(comment.get("content") or ""),
                        comment_time=str(comment.get("create_time") or ""),
                        competitor="",
                        meta={"note_id": note_id, "mode": "comment"},
                    )
                )
            return records

        # Public no-login often cannot directly obtain comment list.
        # Degrade to visible note content so pipeline remains available.
        user = note.get("user", {}) or feed.get("noteCard", {}).get("user", {}) or {}
        text = (note.get("desc") or note.get("title") or "").strip()
        if not text:
            text = str(feed.get("noteCard", {}).get("displayTitle") or "").strip()
        if not text:
            return []

        records.append(
            RawComment(
                source="xhs_public_note_fallback",
                platform="xiaohongshu",
                crawl_time=crawl_time,
                content_link=link,
                nickname=str(user.get("nickname") or ""),
                comment_text=text,
                comment_time=self._normalize_time(note.get("time")),
                competitor="",
                meta={"note_id": note_id, "mode": "note_fallback"},
            )
        )
        return records

    @staticmethod
    def _normalize_time(raw_time: Any) -> str:
        if not raw_time:
            return ""
        try:
            value = int(raw_time)
            if value > 10_000_000_000:
                value = value // 1000
            return datetime.fromtimestamp(value).isoformat(timespec="seconds")
        except Exception:
            return str(raw_time)

