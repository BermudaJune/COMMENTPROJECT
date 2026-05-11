from __future__ import annotations

import json
import os
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from playwright.sync_api import Page, sync_playwright

from lead_mining.adapters.base import BaseAdapter
from lead_mining.core.types import CrawlIssue, RawComment


class DouyinPlaywrightAdapter(BaseAdapter):
    """
    Semi-automated crawler for Douyin.
    Search pages often require captcha/manual verification.
    """

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        crawler_cfg = (cfg.get("crawler", {}) or {}).get("douyin", {}) or {}
        self.max_records = int(cfg.get("max_records", 20))
        self.keywords = cfg.get("keywords", []) or ["装修"]
        self.headless = bool(crawler_cfg.get("headless", False))
        self.browser_channel = str(crawler_cfg.get("browser_channel", "")).strip() or None
        self.page_timeout_ms = int(crawler_cfg.get("page_timeout_ms", 60000))
        self.manual_wait_ms = int(crawler_cfg.get("manual_wait_ms", 120000))
        self.storage_state_path = str(
            crawler_cfg.get("storage_state_path", "data/cookies/douyin_storage_state.json")
        )
        self.cookie_env = str(crawler_cfg.get("cookie_env", "DOUYIN_COOKIE")).strip()

    def collect(self) -> Tuple[List[RawComment], List[CrawlIssue]]:
        comments: List[RawComment] = []
        issues: List[CrawlIssue] = []

        if not self._has_login_material():
            issues.append(
                CrawlIssue(
                    "douyin",
                    "login_material_missing",
                    f"Missing storage state ({self.storage_state_path}) and env cookie ({self.cookie_env}).",
                )
            )

        with sync_playwright() as p:
            launch_args: Dict[str, Any] = {
                "headless": self.headless,
                "args": ["--disable-blink-features=AutomationControlled"],
            }
            if self.browser_channel:
                launch_args["channel"] = self.browser_channel
            browser = p.chromium.launch(**launch_args)

            context_kwargs: Dict[str, Any] = {
                "user_agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
                ),
                "locale": "zh-CN",
            }
            state_path = self._state_path()
            if state_path.exists():
                context_kwargs["storage_state"] = str(state_path)
            context = browser.new_context(**context_kwargs)
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            if not state_path.exists():
                cookie_text = os.getenv(self.cookie_env, "").strip()
                if cookie_text:
                    context.add_cookies(self._parse_cookie_header(cookie_text))

            page = context.new_page()
            page.set_default_timeout(self.page_timeout_ms)
            events: List[Dict[str, Any]] = []
            page.on(
                "response",
                lambda r: self._capture_comment_api(r.url, r.status, r.text, events),
            )

            for kw in self.keywords:
                if len(comments) >= self.max_records:
                    break
                search_url = f"https://www.douyin.com/search/{urllib.parse.quote(str(kw))}"
                page.goto(search_url, wait_until="domcontentloaded")
                page.wait_for_timeout(3500)
                if self._is_captcha_page(page):
                    issues.append(
                        CrawlIssue(
                            "douyin",
                            "captcha_page",
                            (
                                f"{kw}: captcha/verification page. "
                                f"{'Headless mode cannot solve it.' if self.headless else 'Please solve manually in opened browser.'}"
                            ),
                        )
                    )
                    if self.headless:
                        continue
                    page.wait_for_timeout(self.manual_wait_ms)
                    if self._is_captcha_page(page):
                        continue

                links = page.eval_on_selector_all(
                    "a[href*='/video/']",
                    "els => els.map(e => e.href)",
                )
                links = self._uniq_links(links)
                if not links:
                    issues.append(CrawlIssue("douyin", "no_video_links", kw))
                    continue

                for link in links[:2]:
                    page.goto(link, wait_until="domcontentloaded")
                    page.wait_for_timeout(3000)
                    page.mouse.wheel(0, 2500)
                    page.wait_for_timeout(1500)
                    comments.extend(self._from_api_events(events, link))
                    if len(comments) >= self.max_records:
                        break

            state_path.parent.mkdir(parents=True, exist_ok=True)
            context.storage_state(path=str(state_path))
            context.close()
            browser.close()

        if not comments:
            issues.append(
                CrawlIssue(
                    "douyin",
                    "semi_automated",
                    "No comments captured. Use non-headless mode, solve captcha, then rerun.",
                )
            )
        return comments[: self.max_records], issues

    @staticmethod
    def _capture_comment_api(
        url: str, status: int, text_reader, events: List[Dict[str, Any]]
    ) -> None:
        if "comment/list" not in url and "aweme/v1/web/comment/list" not in url:
            return
        try:
            body = text_reader()
            data = json.loads(body)
        except Exception:
            return
        events.append({"url": url, "status": status, "data": data})

    @staticmethod
    def _from_api_events(events: List[Dict[str, Any]], link: str) -> List[RawComment]:
        rows: List[RawComment] = []
        for event in events[-5:]:
            comments = (
                event.get("data", {}).get("comments")
                or event.get("data", {}).get("data", {}).get("comments")
                or []
            )
            for c in comments:
                text = str(c.get("text") or "").strip()
                if not text:
                    continue
                user = c.get("user") or c.get("user_info") or {}
                rows.append(
                    RawComment(
                        source="douyin_playwright_comment",
                        platform="douyin",
                        crawl_time=datetime.now(),
                        content_link=link,
                        nickname=str(user.get("nickname") or ""),
                        comment_text=text,
                        comment_time=str(c.get("create_time") or c.get("create_time_fmt") or ""),
                        competitor="",
                        meta={"mode": "playwright_api"},
                    )
                )
                if len(rows) >= 20:
                    return rows
        return rows

    @staticmethod
    def _uniq_links(links: List[str]) -> List[str]:
        out: List[str] = []
        seen = set()
        for link in links:
            if not link or "/video/" not in link:
                continue
            key = link.split("?")[0]
            if key in seen:
                continue
            seen.add(key)
            out.append(link)
        return out

    @staticmethod
    def _is_captcha_page(page: Page) -> bool:
        title = page.title() or ""
        url = page.url or ""
        return ("验证码中间页" in title) or ("captcha" in url.lower())

    @staticmethod
    def _parse_cookie_header(cookie_text: str) -> List[Dict[str, Any]]:
        cookies: List[Dict[str, Any]] = []
        parts = [x.strip() for x in cookie_text.split(";") if "=" in x]
        for part in parts:
            name, value = part.split("=", 1)
            cookies.append(
                {
                    "name": name.strip(),
                    "value": value.strip(),
                    "domain": ".douyin.com",
                    "path": "/",
                    "httpOnly": False,
                    "secure": True,
                }
            )
        return cookies

    def _state_path(self) -> Path:
        path = Path(self.storage_state_path)
        if not path.is_absolute():
            path = Path.cwd() / path
        return path

    def _has_login_material(self) -> bool:
        if self._state_path().exists():
            return True
        cookie_text = os.getenv(self.cookie_env, "").strip()
        return bool(cookie_text)

