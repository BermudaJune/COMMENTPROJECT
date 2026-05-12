from __future__ import annotations

import csv
import json
import os
import shutil
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from lead_mining.core.types import CrawlIssue, RawComment
from lead_mining.fetchers.real_comment_fetcher import FetchRequest, RealCommentFetcher


ANTI_CRAWL_HINTS = (
    "频控",
    "限流",
    "风控",
    "captcha",
    "验证",
    "verify",
    "too many requests",
)


class MediaCrawlerFetcher(RealCommentFetcher):
    """
    Integration wrapper for MediaCrawler:
    https://github.com/NanmiCoder/MediaCrawler
    """

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        mc_cfg = cfg.get("mediacrawler", {}) or {}
        self.repo_path = Path(mc_cfg.get("path", "third_party/MediaCrawler"))
        if not self.repo_path.is_absolute():
            self.repo_path = Path.cwd() / self.repo_path
        python_bin_cfg = str(mc_cfg.get("python_bin", "") or "").strip()
        if not python_bin_cfg or python_bin_cfg.lower() in {"python", "python3", "py"}:
            self.python_bin = sys.executable
        else:
            self.python_bin = python_bin_cfg
        self.login_type = str(mc_cfg.get("login_type", "qrcode"))
        self.save_data_option = str(mc_cfg.get("save_data_option", "json"))
        self.max_retries = int(mc_cfg.get("max_retries", 3))
        self.base_retry_sleep = float(mc_cfg.get("base_retry_sleep_seconds", 10))
        self.enable_get_comments = bool(mc_cfg.get("enable_get_comments", True))
        self.enable_get_sub_comments = bool(mc_cfg.get("enable_get_sub_comments", False))
        self.max_notes_count = int(mc_cfg.get("max_notes_count", 50))
        self.batches_per_keyword = int(mc_cfg.get("batches_per_keyword", 1))
        self.kw_batch_size = int(mc_cfg.get("keyword_batch_size", 3))
        self.enable_cdp_mode = bool(mc_cfg.get("enable_cdp_mode", False))
        self.cdp_connect_existing = bool(mc_cfg.get("cdp_connect_existing", False))
        self.headless = bool(mc_cfg.get("headless", False))

    def fetch(self, request: FetchRequest) -> Tuple[List[RawComment], List[CrawlIssue]]:
        return self.fetch_multi([request])

    def fetch_multi(self, requests: List[FetchRequest]) -> Tuple[List[RawComment], List[CrawlIssue]]:
        all_comments: List[RawComment] = []
        issues: List[CrawlIssue] = []

        if not self._has_mediacrawler():
            issues.append(
                CrawlIssue(
                    platform="multi",
                    reason="mediacrawler_missing",
                    detail=(
                        f"MediaCrawler not found at {self.repo_path}. "
                        "Please clone NanmiCoder/MediaCrawler to this path."
                    ),
                )
            )
            return all_comments, issues

        self._prepare_mediacrawler_config()

        for req in requests:
            platform = req.platform.lower().strip()
            mc_platform = "xhs" if platform == "xiaohongshu" else "dy" if platform == "douyin" else ""
            if not mc_platform:
                issues.append(CrawlIssue(platform=platform, reason="unsupported_platform", detail=platform))
                continue

            keyword_comments, keyword_issues = self._run_keyword_mode(mc_platform, req)
            all_comments.extend(keyword_comments)
            issues.extend(keyword_issues)

            account_comments, account_issues = self._run_creator_mode(mc_platform, req)
            all_comments.extend(account_comments)
            issues.extend(account_issues)

        return all_comments, issues

    def _run_keyword_mode(self, mc_platform: str, req: FetchRequest) -> Tuple[List[RawComment], List[CrawlIssue]]:
        comments: List[RawComment] = []
        issues: List[CrawlIssue] = []
        platform = req.platform
        keywords = [k.strip() for k in req.keywords if k.strip()]
        if not keywords:
            return comments, issues

        batches = list(_chunks(keywords, self.kw_batch_size))
        batches = batches[: max(1, self.batches_per_keyword)]
        for batch in batches:
            self._cleanup_browser_profile_lock(mc_platform)
            started_at = datetime.now()
            args = [
                self.python_bin,
                "main.py",
                "--platform",
                mc_platform,
                "--lt",
                self.login_type,
                "--type",
                "search",
                "--keywords",
                ",".join(batch),
                "--save_data_option",
                self.save_data_option,
            ]
            ok, output, err_detail = self._run_with_retry(args)
            if not ok:
                issues.append(
                    CrawlIssue(
                        platform=platform,
                        reason="mediacrawler_search_failed",
                        detail=f"keywords={batch}; err={err_detail}",
                    )
                )
                continue

            parsed = self._collect_recent_comments(
                started_at=started_at,
                platform=platform,
                source=f"mediacrawler_keyword:{'|'.join(batch)}",
            )
            comments.extend(parsed)
            if not parsed:
                issues.append(
                    CrawlIssue(
                        platform=platform,
                        reason="search_empty",
                        detail=f"keywords={batch}",
                    )
                )
        return comments, issues

    def _run_creator_mode(self, mc_platform: str, req: FetchRequest) -> Tuple[List[RawComment], List[CrawlIssue]]:
        comments: List[RawComment] = []
        issues: List[CrawlIssue] = []
        platform = req.platform
        creators = [_sanitize_creator_id(c) for c in req.competitor_accounts]
        creators = [c for c in creators if c]
        if not creators:
            return comments, issues

        self._cleanup_browser_profile_lock(mc_platform)
        started_at = datetime.now()
        args = [
            self.python_bin,
            "main.py",
            "--platform",
            mc_platform,
            "--lt",
            self.login_type,
            "--type",
            "creator",
            "--creator_id",
            ",".join(creators),
            "--save_data_option",
            self.save_data_option,
        ]
        ok, output, err_detail = self._run_with_retry(args)
        if not ok:
            issues.append(
                CrawlIssue(
                    platform=platform,
                    reason="mediacrawler_creator_failed",
                    detail=f"creators={creators}; err={err_detail}",
                )
            )
            return comments, issues

        parsed = self._collect_recent_comments(
            started_at=started_at,
            platform=platform,
            source=f"mediacrawler_creator:{'|'.join(creators)}",
        )
        comments.extend(parsed)
        if not parsed:
            issues.append(
                CrawlIssue(platform=platform, reason="creator_empty", detail=f"creators={creators}")
            )
        return comments, issues

    def _run_with_retry(self, args: List[str]) -> Tuple[bool, str, str]:
        last_output = ""
        last_error = ""
        base_env = os.environ.copy()
        # Bypass broken system proxy defaults (common on local dev machines without proxy daemon)
        base_env.setdefault("NO_PROXY", "*")
        base_env.setdefault("no_proxy", "*")
        for i in range(self.max_retries):
            proc = subprocess.run(
                args,
                cwd=str(self.repo_path),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                env=base_env,
            )
            out = (proc.stdout or "") + "\n" + (proc.stderr or "")
            last_output = out
            if proc.returncode == 0:
                return True, out, ""

            last_error = f"returncode={proc.returncode}; output={_compact_output(out)}"
            if self._looks_like_anti_crawl(out) and i < self.max_retries - 1:
                sleep_s = self.base_retry_sleep * (i + 1)
                time.sleep(sleep_s)
                continue
            break
        return False, last_output, last_error

    def _prepare_mediacrawler_config(self) -> None:
        """
        MediaCrawler docs indicate comments are controlled in base_config.py:
        ENABLE_GET_COMMENTS / ENABLE_GET_SUB_COMMENTS / CRAWLER_MAX_NOTES_COUNT.
        We patch these safely so integration works out-of-box.
        """
        config_file = self.repo_path / "config" / "base_config.py"
        if not config_file.exists():
            return
        text = config_file.read_text(encoding="utf-8", errors="ignore")
        text = re.sub(
            r"(?m)^ENABLE_GET_COMMENTS\s*=.*$",
            f"ENABLE_GET_COMMENTS = {str(self.enable_get_comments)}",
            text,
        )
        text = re.sub(
            r"(?m)^ENABLE_GET_SUB_COMMENTS\s*=.*$",
            f"ENABLE_GET_SUB_COMMENTS = {str(self.enable_get_sub_comments)}",
            text,
        )
        text = re.sub(
            r"(?m)^CRAWLER_MAX_NOTES_COUNT\s*=.*$",
            f"CRAWLER_MAX_NOTES_COUNT = {self.max_notes_count}",
            text,
        )
        text = re.sub(
            r"(?m)^ENABLE_CDP_MODE\s*=.*$",
            f"ENABLE_CDP_MODE = {str(self.enable_cdp_mode)}",
            text,
        )
        text = re.sub(
            r"(?m)^CDP_CONNECT_EXISTING\s*=.*$",
            f"CDP_CONNECT_EXISTING = {str(self.cdp_connect_existing)}",
            text,
        )
        text = re.sub(
            r"(?m)^HEADLESS\s*=.*$",
            f"HEADLESS = {str(self.headless)}",
            text,
        )
        text = re.sub(
            r"(?m)^CDP_HEADLESS\s*=.*$",
            f"CDP_HEADLESS = {str(self.headless)}",
            text,
        )
        config_file.write_text(text, encoding="utf-8")

    def _cleanup_browser_profile_lock(self, mc_platform: str) -> None:
        """
        Release stale profile lock for Playwright persistent context.
        This avoids "TargetClosedError" caused by an already-open Chromium profile session.
        """
        profile_name = f"{mc_platform}_user_data_dir"
        profile_dir = self.repo_path / "browser_data" / profile_name
        if not profile_dir.exists():
            return

        # 1) kill chromium/chrome processes that hold this specific user-data-dir
        if os.name == "nt":
            p = str(profile_dir).replace("\\", "\\\\")
            ps = (
                "$target='{0}';"
                "Get-CimInstance Win32_Process | "
                "Where-Object {{ $_.Name -eq 'chrome.exe' -and $_.CommandLine -like ('*' + $target + '*') }} | "
                "ForEach-Object {{ try {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }} catch {{ }} }}"
            ).format(p)
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)

        # 2) remove singleton lock files
        for name in ("SingletonLock", "SingletonCookie", "SingletonSocket", "DevToolsActivePort"):
            try:
                fp = profile_dir / name
                if fp.exists():
                    if fp.is_dir():
                        shutil.rmtree(fp, ignore_errors=True)
                    else:
                        fp.unlink(missing_ok=True)
            except Exception:
                pass

    def _collect_recent_comments(
        self,
        started_at: datetime,
        platform: str,
        source: str,
    ) -> List[RawComment]:
        candidates = self._recent_output_files(started_at)
        rows: List[RawComment] = []
        for f in candidates:
            rows.extend(self._parse_output_file(f, platform, source))
        # Deduplicate by link+nickname+text
        uniq: List[RawComment] = []
        seen = set()
        for r in rows:
            key = (r.content_link, r.nickname, r.comment_text)
            if key in seen:
                continue
            seen.add(key)
            uniq.append(r)
        return uniq

    def _recent_output_files(self, started_at: datetime) -> List[Path]:
        data_dir = self.repo_path / "data"
        if not data_dir.exists():
            return []
        suffixes = {".json", ".jsonl", ".csv"}
        files = [
            p
            for p in data_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in suffixes and datetime.fromtimestamp(p.stat().st_mtime) >= started_at
        ]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return files[:80]

    def _parse_output_file(self, path: Path, platform: str, source: str) -> List[RawComment]:
        try:
            if path.suffix.lower() == ".jsonl":
                items = [json.loads(line) for line in path.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip()]
            elif path.suffix.lower() == ".json":
                obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(obj, list):
                    items = obj
                elif isinstance(obj, dict):
                    # best effort flatten known payloads
                    items = []
                    for k in ("comments", "data", "items", "list"):
                        v = obj.get(k)
                        if isinstance(v, list):
                            items.extend(v)
                    if not items:
                        items = [obj]
                else:
                    items = []
            else:
                with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                    reader = csv.DictReader(f)
                    items = list(reader)
        except Exception:
            return []

        rows: List[RawComment] = []
        for it in items:
            row = self._normalize_item(it, platform, source)
            if row:
                rows.append(row)
        return rows

    def _normalize_item(self, item: Dict[str, Any], platform: str, source: str) -> Optional[RawComment]:
        text = _pick(
            item,
            [
                "comment",
                "content",
                "text",
                "desc",
                "comment_text",
            ],
        )
        if not text:
            return None

        nickname = _pick(item, ["nickname", "user_name", "author_name", "user_nickname"])
        if not nickname:
            nickname = _pick(item.get("user", {}) if isinstance(item.get("user"), dict) else {}, ["nickname", "name"])
        create_time = _pick(item, ["create_time", "create_time_str", "publish_time", "time", "pub_time"])
        link = _pick(item, ["note_url", "aweme_url", "url", "item_url", "share_url", "content_link"])
        if not link:
            note_id = _pick(item, ["note_id", "aweme_id", "item_id", "id"])
            if note_id:
                if platform == "xiaohongshu":
                    link = f"https://www.xiaohongshu.com/explore/{note_id}"
                elif platform == "douyin":
                    link = f"https://www.douyin.com/video/{note_id}"
        return RawComment(
            source=source,
            platform=platform,
            crawl_time=datetime.now(),
            content_link=link or "",
            nickname=nickname or "",
            comment_text=str(text).strip(),
            comment_time=str(create_time or ""),
            competitor="",
            meta={"mode": "mediacrawler"},
        )

    def _has_mediacrawler(self) -> bool:
        return (self.repo_path / "main.py").exists()

    @staticmethod
    def _looks_like_anti_crawl(text: str) -> bool:
        sample = (text or "").lower()
        return any(k.lower() in sample for k in ANTI_CRAWL_HINTS)


def _pick(data: Dict[str, Any], keys: Iterable[str]) -> str:
    for k in keys:
        v = data.get(k)
        if v is None:
            continue
        s = str(v).strip()
        if s:
            return s
    return ""


def _chunks(items: List[str], n: int) -> Iterable[List[str]]:
    n = max(1, n)
    for i in range(0, len(items), n):
        yield items[i : i + n]


def _compact_output(text: str, max_len: int = 700) -> str:
    s = re.sub(r"\s+", " ", (text or "")).strip()
    if len(s) <= max_len:
        return s
    return s[:max_len] + "..."


def _sanitize_creator_id(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    lower = value.lower()
    if "请输入" in value or "示例" in value:
        return ""
    if "example" in lower or "creator id" in lower or "creator_id" in lower:
        return ""
    return value
