from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import List
from datetime import datetime

from lead_mining.adapters.douyin_adapter import DouyinAdapter
from lead_mining.adapters.douyin_playwright_adapter import DouyinPlaywrightAdapter
from lead_mining.adapters.mock_adapter import MockAdapter
from lead_mining.adapters.xiaohongshu_playwright_adapter import XiaohongshuPlaywrightAdapter
from lead_mining.adapters.xiaohongshu_adapter import XiaohongshuAdapter
from lead_mining.core.config import load_config
from lead_mining.core.http_client import RequestManager
from lead_mining.core.types import CrawlIssue, RawComment
from lead_mining.exporters.file_exporter import export_leads
from lead_mining.fetchers.mediacrawler_fetcher import MediaCrawlerFetcher
from lead_mining.fetchers.real_comment_fetcher import FetchRequest
from lead_mining.services.pipeline_service import LeadPipelineService, fill_min_records


def main() -> None:
    parser = argparse.ArgumentParser(description="Douyin/XHS lead mining MVP")
    parser.add_argument(
        "--config",
        default="config/pipeline.yaml",
        help="Path to YAML config, relative to project root.",
    )
    parser.add_argument(
        "--prepare-login",
        choices=["none", "xhs", "douyin", "all"],
        default="none",
        help="Open browser to login and save storage state, then exit.",
    )
    parser.add_argument(
        "--login-wait-ms",
        type=int,
        default=180000,
        help="Wait time for manual login when --prepare-login is enabled.",
    )
    parser.add_argument(
        "--browser-channel",
        default="",
        help="Browser channel for login window (optional): chrome/msedge.",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    os.chdir(project_root)
    load_simple_env(project_root.parent / ".env")
    load_simple_env(project_root / ".env")
    cfg = load_config(args.config)
    if args.prepare_login != "none":
        run_prepare_login(args.prepare_login, args.login_wait_ms, args.browser_channel)
        return

    mode = str(cfg.get("mode", "mixed")).lower()
    rm = RequestManager(
        interval_seconds=float(cfg.get("request_interval_seconds", 1.8)),
        timeout_seconds=int(cfg.get("request_timeout_seconds", 20)),
    )

    comments: List[RawComment] = []
    issues: List[CrawlIssue] = []
    min_output = int(cfg.get("min_output_records", 5))
    max_records = int(cfg.get("max_records", 20))
    crawler_cfg = cfg.get("crawler", {}) or {}
    use_playwright = bool(crawler_cfg.get("use_playwright", False))
    fetcher_type = str((cfg.get("real_fetcher", {}) or {}).get("type", "")).strip().lower()

    if mode in {"real", "mixed"}:
        if fetcher_type == "mediacrawler":
            mc_platforms = ((cfg.get("mediacrawler", {}) or {}).get("platforms", ["xiaohongshu", "douyin"]) or [])
            requests = []
            for platform in mc_platforms:
                p = str(platform).strip().lower()
                if p not in {"xiaohongshu", "douyin"}:
                    continue
                requests.append(
                    FetchRequest(
                        platform=p,
                        keywords=cfg.get("keywords", []) or [],
                        competitor_accounts=((cfg.get("competitor_accounts", {}) or {}).get(p, []) or []),
                    )
                )
            real_items, real_issues = MediaCrawlerFetcher(cfg).fetch_multi(requests)
            comments.extend(real_items)
            issues.extend(real_issues)
        elif use_playwright:
            xhs_items, xhs_issues = XiaohongshuPlaywrightAdapter(cfg).collect()
            dy_items, dy_issues = DouyinPlaywrightAdapter(cfg).collect()
            comments.extend(xhs_items)
            comments.extend(dy_items)
            issues.extend(xhs_issues + dy_issues)
        else:
            xhs_items, xhs_issues = XiaohongshuAdapter(cfg, rm).collect()
            dy_items, dy_issues = DouyinAdapter(cfg, rm).collect()
            comments.extend(xhs_items)
            comments.extend(dy_items)
            issues.extend(xhs_issues + dy_issues)

    lead_pipeline = LeadPipelineService(cfg)

    if mode == "mock":
        mock_items, mock_issues = MockAdapter().collect()
        comments.extend(mock_items)
        issues.extend(mock_issues)

    comments = comments[:max_records]
    leads = lead_pipeline.build_leads(comments)

    if mode == "mixed" and len(leads) < min_output:
        mock_items, mock_issues = MockAdapter().collect()
        comments_for_retry = comments + mock_items
        issues.extend(mock_issues)
        leads = lead_pipeline.build_leads(comments_for_retry)

    leads = leads[:max_records]
    if mode != "real":
        leads = fill_min_records(leads, min_output)

    outputs = cfg.get("outputs", {}) or {}
    excel_path = _resolve_output_path(outputs.get("excel_path", "data/output/leads_{date}.xlsx"))
    csv_path = _resolve_output_path(outputs.get("csv_path", "data/output/leads_{date}.csv"))
    export_leads(leads, excel_path=excel_path, csv_path=csv_path)

    print(f"[done] comments_collected={len(comments)} leads_exported={len(leads)}")
    real_comment_count = len([x for x in comments if (x.comment_text or "").strip()])
    print(f"[done] real_comment_records={real_comment_count}")
    print(f"[done] excel={excel_path}")
    print(f"[done] csv={csv_path}")
    if issues:
        print("[issues]")
        for issue in issues:
            detail = f" | {issue.detail}" if issue.detail else ""
            print(f"- {issue.platform}: {issue.reason}{detail}")


def load_simple_env(path: Path) -> None:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            row = line.strip()
            if not row or row.startswith("#") or "=" not in row:
                continue
            key, value = row.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def run_prepare_login(target: str, wait_ms: int, browser_channel: str) -> None:
    import subprocess
    import sys

    script_path = Path(__file__).resolve().parent / "login_and_save_state.py"
    platforms = ["xhs", "douyin"] if target == "all" else [target]
    for platform in platforms:
        cmd = [
            sys.executable,
            str(script_path),
            "--platform",
            platform,
            "--wait-ms",
            str(wait_ms),
        ]
        if browser_channel.strip():
            cmd.extend(["--channel", browser_channel.strip()])
        print(f"[login] preparing {platform} state ...")
        subprocess.run(cmd, check=True)


def _resolve_output_path(path_template: str) -> str:
    today = datetime.now().strftime("%Y%m%d")
    return str(path_template).replace("{date}", today)


if __name__ == "__main__":
    main()
