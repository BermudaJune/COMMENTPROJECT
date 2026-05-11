from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from playwright.sync_api import BrowserContext, Page, sync_playwright

from lead_mining.adapters.base import BaseAdapter
from lead_mining.core.types import CrawlIssue, RawComment


class XiaohongshuPlaywrightAdapter(BaseAdapter):
    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        crawler_cfg = (cfg.get("crawler", {}) or {}).get("xiaohongshu", {}) or {}
        self.max_records = int(cfg.get("max_records", 20))
        self.keywords = cfg.get("keywords", []) or ["装修"]
        self.headless = bool(crawler_cfg.get("headless", False))
        self.browser_channel = str(crawler_cfg.get("browser_channel", "")).strip() or None
        self.max_notes_per_keyword = int(crawler_cfg.get("max_notes_per_keyword", 3))
        self.max_comments_per_note = int(crawler_cfg.get("max_comments_per_note", 15))
        self.page_timeout_ms = int(crawler_cfg.get("page_timeout_ms", 60000))
        self.storage_state_path = str(
            crawler_cfg.get("storage_state_path", "data/cookies/xhs_storage_state.json")
        )
        self.cookie_env = str(crawler_cfg.get("cookie_env", "XHS_COOKIE")).strip()
        self.manual_login_on_risk = bool(crawler_cfg.get("manual_login_on_risk", True))
        self.manual_wait_ms = int(crawler_cfg.get("manual_wait_ms", 120000))
        self.auto_prepare_login = bool(crawler_cfg.get("auto_prepare_login", False))

    def collect(self) -> Tuple[List[RawComment], List[CrawlIssue]]:
        comments: List[RawComment] = []
        issues: List[CrawlIssue] = []
        comment_events: Dict[str, List[Dict[str, Any]]] = {}
        search_notes: Dict[str, List[str]] = {}

        if not self._has_login_material():
            issues.append(
                CrawlIssue(
                    "xiaohongshu",
                    "login_material_missing",
                    (
                        f"Missing storage state ({self.storage_state_path}) and env cookie ({self.cookie_env}). "
                        "Please login and save state first."
                    ),
                )
            )
            if self.auto_prepare_login:
                self._interactive_prepare_login()

        if self._has_state_file() and not self._is_state_logged_in():
            issues.append(
                CrawlIssue(
                    "xiaohongshu",
                    "state_not_logged_in",
                    f"{self.storage_state_path} exists but user/me is not logged in (or still guest).",
                )
            )
            if self.auto_prepare_login:
                self._interactive_prepare_login()

        with sync_playwright() as p:
            context = self._build_context(p)
            page = context.new_page()
            page.set_default_timeout(self.page_timeout_ms)
            page.on(
                "response",
                lambda resp: self._capture_comment_api(
                    resp.url, resp.status, resp.text, comment_events, issues
                ),
            )
            page.on(
                "response",
                lambda resp: self._capture_search_notes_api(resp.url, resp.text, search_notes),
            )

            for keyword in self.keywords:
                if len(comments) >= self.max_records:
                    break
                note_links = self._collect_note_links_by_keyword(
                    page, str(keyword), search_notes, issues
                )
                if not note_links:
                    continue

                for note_link in note_links[: self.max_notes_per_keyword]:
                    if len(comments) >= self.max_records:
                        break
                    records = self._collect_comments_from_note(
                        page, note_link, comment_events, issues
                    )
                    comments.extend(records)
                    if records:
                        page.wait_for_timeout(1200)

            self._save_storage_state(context)
            context.close()

        if not comments:
            issues.append(
                CrawlIssue(
                    platform="xiaohongshu",
                    reason="empty_result",
                    detail=(
                        "No comments captured. Common reasons: account not logged in, IP risk control, "
                        "or page-level anti-crawl."
                    ),
                )
            )
        return comments[: self.max_records], issues

    def _build_context(self, playwright_obj) -> BrowserContext:
        launch_args: Dict[str, Any] = {
            "headless": self.headless,
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        if self.browser_channel:
            launch_args["channel"] = self.browser_channel
        browser = playwright_obj.chromium.launch(**launch_args)

        storage_state_file = self._state_path()
        context_kwargs: Dict[str, Any] = {
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
            ),
            "locale": "zh-CN",
        }
        if storage_state_file.exists():
            context_kwargs["storage_state"] = str(storage_state_file)
        context = browser.new_context(**context_kwargs)
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        cookie_text = os.getenv(self.cookie_env, "").strip()
        if cookie_text and not storage_state_file.exists():
            cookies = self._parse_cookie_header(cookie_text)
            if cookies:
                context.add_cookies(cookies)
        return context

    def _collect_note_links_by_keyword(
        self,
        page: Page,
        keyword: str,
        search_notes: Dict[str, List[str]],
        issues: List[CrawlIssue],
    ) -> List[str]:
        url = f"https://www.xiaohongshu.com/search_result?keyword={urllib.parse.quote(keyword)}"
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(3500)

        if self._is_security_page(page):
            if self.manual_login_on_risk and not self.headless:
                issues.append(
                    CrawlIssue("xiaohongshu", "security_page", f"{keyword}: waiting manual solve")
                )
                page.wait_for_timeout(self.manual_wait_ms)
            else:
                issues.append(CrawlIssue("xiaohongshu", "security_page", f"{keyword}: {page.url}"))
                return []

        links = page.eval_on_selector_all(
            "a[href*='/explore/']",
            "els => els.map(e => e.href)",
        )
        page.mouse.wheel(0, 4000)
        page.wait_for_timeout(1800)
        more_links = page.eval_on_selector_all(
            "a[href*='/explore/']",
            "els => els.map(e => e.href)",
        )
        api_links = search_notes.get(keyword, [])
        all_links = self._uniq_links(links + more_links + api_links)
        return all_links[: self.max_notes_per_keyword]

    def _collect_comments_from_note(
        self,
        page: Page,
        note_link: str,
        comment_events: Dict[str, List[Dict[str, Any]]],
        issues: List[CrawlIssue],
    ) -> List[RawComment]:
        note_id = self._extract_note_id(note_link)
        if not note_id:
            return []

        page.goto(note_link, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        if self._is_security_page(page):
            issues.append(CrawlIssue("xiaohongshu", "note_security_page", note_link))
            return []

        page.mouse.wheel(0, 2200)
        page.wait_for_timeout(2000)

        records: List[RawComment] = []
        candidates = comment_events.get(note_id, [])
        for event in candidates[-3:]:
            comments = self._extract_comments_from_api_payload(event.get("json_data"))
            for c in comments:
                records.append(
                    RawComment(
                        source="xhs_playwright_comment",
                        platform="xiaohongshu",
                        crawl_time=datetime.now(),
                        content_link=note_link,
                        nickname=str(c.get("nickname", "")),
                        comment_text=str(c.get("content", "")),
                        comment_time=str(c.get("create_time", "")),
                        competitor="",
                        meta={"note_id": note_id, "mode": "playwright_api"},
                    )
                )
                if len(records) >= self.max_comments_per_note:
                    return records

        if not records:
            records.extend(self._extract_comments_from_dom(page, note_link, note_id))
        return records[: self.max_comments_per_note]

    def _extract_comments_from_dom(
        self, page: Page, note_link: str, note_id: str
    ) -> List[RawComment]:
        js = """
        () => {
          const out = [];
          const nodes = Array.from(document.querySelectorAll('[class*="comment"]'));
          for (const n of nodes) {
            const t = (n.textContent || '').trim();
            if (!t || t.length < 5) continue;
            if (t.includes('点赞') && t.length < 12) continue;
            out.push(t);
            if (out.length >= 20) break;
          }
          return out;
        }
        """
        texts = page.evaluate(js) or []
        rows: List[RawComment] = []
        for idx, text in enumerate(texts):
            cleaned = re.sub(r"\s+", " ", str(text)).strip()
            if len(cleaned) < 5:
                continue
            rows.append(
                RawComment(
                    source="xhs_playwright_dom_comment",
                    platform="xiaohongshu",
                    crawl_time=datetime.now(),
                    content_link=note_link,
                    nickname=f"dom_user_{idx + 1}",
                    comment_text=cleaned,
                    comment_time="",
                    competitor="",
                    meta={"note_id": note_id, "mode": "playwright_dom"},
                )
            )
            if len(rows) >= self.max_comments_per_note:
                break
        return rows

    def _capture_comment_api(
        self,
        url: str,
        status: int,
        text_reader,
        comment_events: Dict[str, List[Dict[str, Any]]],
        issues: List[CrawlIssue],
    ) -> None:
        if "api/sns/web/v2/comment/page" not in url:
            return
        note_id = self._extract_query_value(url, "note_id")
        if not note_id:
            return
        try:
            body = text_reader()
            data = json.loads(body)
        except Exception:
            return
        if int(data.get("code", 0)) == -101:
            issues.append(
                CrawlIssue("xiaohongshu", "login_required", f"comment api blocked for note {note_id}")
            )
            return
        comment_events.setdefault(note_id, []).append(
            {"status": status, "url": url, "json_data": data, "ts": time.time()}
        )

    @staticmethod
    def _capture_search_notes_api(
        url: str,
        text_reader,
        search_notes: Dict[str, List[str]],
    ) -> None:
        if "/api/sns/web/v1/search/notes" not in url:
            return
        keyword = XiaohongshuPlaywrightAdapter._extract_query_value(url, "keyword")
        if not keyword:
            return
        try:
            payload = json.loads(text_reader())
        except Exception:
            return
        items = ((payload.get("data") or {}).get("items") or [])
        links: List[str] = []
        for item in items:
            note = item.get("note_card") or item.get("noteCard") or {}
            note_id = str(note.get("id") or note.get("note_id") or "").strip()
            xsec = str(note.get("xsec_token") or note.get("xsecToken") or "").strip()
            if not note_id:
                continue
            link = f"https://www.xiaohongshu.com/explore/{note_id}"
            if xsec:
                link = f"{link}?xsec_token={urllib.parse.quote(xsec)}&xsec_source=pc_search"
            links.append(link)
        if links:
            search_notes[keyword] = links

    @staticmethod
    def _extract_comments_from_api_payload(
        payload: Optional[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        if not payload:
            return []
        raw_list = ((payload.get("data") or {}).get("comments") or [])
        out: List[Dict[str, Any]] = []
        for item in raw_list:
            user = item.get("user_info") or {}
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            out.append(
                {
                    "nickname": str(user.get("nickname") or user.get("user_name") or ""),
                    "content": content,
                    "create_time": str(item.get("create_time") or ""),
                }
            )
        return out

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
                    "domain": ".xiaohongshu.com",
                    "path": "/",
                    "httpOnly": False,
                    "secure": True,
                }
            )
        return cookies

    @staticmethod
    def _extract_query_value(url: str, key: str) -> str:
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        return str((query.get(key) or [""])[0]).strip()

    @staticmethod
    def _extract_note_id(link: str) -> str:
        match = re.search(r"/explore/([0-9a-zA-Z]+)", link)
        return match.group(1) if match else ""

    @staticmethod
    def _uniq_links(links: List[str]) -> List[str]:
        out: List[str] = []
        seen = set()
        for link in links:
            if not link or "/explore/" not in link:
                continue
            normalized = link.split("?")[0]
            if normalized in seen:
                continue
            seen.add(normalized)
            out.append(link)
        return out

    @staticmethod
    def _is_security_page(page: Page) -> bool:
        title = (page.title() or "").strip()
        url = page.url or ""
        return ("安全限制" in title) or ("website-login/error" in url)

    def _save_storage_state(self, context: BrowserContext) -> None:
        path = self._state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        context.storage_state(path=str(tmp))
        # Avoid overwriting a good state with guest/invalid state.
        if self._is_state_logged_in_with_path(tmp):
            tmp.replace(path)
        else:
            tmp.unlink(missing_ok=True)

    def _state_path(self) -> Path:
        path = Path(self.storage_state_path)
        if not path.is_absolute():
            path = Path.cwd() / path
        return path

    def _has_state_file(self) -> bool:
        return self._state_path().exists()

    def _has_login_material(self) -> bool:
        if self._has_state_file():
            return True
        cookie_text = os.getenv(self.cookie_env, "").strip()
        return bool(cookie_text)

    def _is_state_logged_in(self) -> bool:
        return self._is_state_logged_in_with_path(self._state_path())

    def _is_state_logged_in_with_path(self, path: Path) -> bool:
        if not path.exists():
            return False
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            cookies = {
                c["name"]: c["value"]
                for c in obj.get("cookies", [])
                if "xiaohongshu.com" in c.get("domain", "")
            }
            if not cookies:
                return False
            resp = requests.get(
                "https://edith.xiaohongshu.com/api/sns/web/v2/user/me",
                headers={"User-Agent": "Mozilla/5.0"},
                cookies=cookies,
                timeout=20,
            )
            if not resp.ok:
                return False
            data = resp.json()
            if int(data.get("code", -1)) != 0:
                return False
            guest = bool((data.get("data") or {}).get("guest", True))
            return not guest
        except Exception:
            return False

    def _interactive_prepare_login(self) -> None:
        with sync_playwright() as p:
            launch_args: Dict[str, Any] = {"headless": False}
            if self.browser_channel:
                launch_args["channel"] = self.browser_channel
            browser = p.chromium.launch(**launch_args)
            context = browser.new_context()
            page = context.new_page()
            page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded")
            page.wait_for_timeout(self.manual_wait_ms)
            self._state_path().parent.mkdir(parents=True, exist_ok=True)
            context.storage_state(path=str(self._state_path()))
            context.close()
            browser.close()

