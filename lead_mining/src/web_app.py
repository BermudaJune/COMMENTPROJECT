from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import requests
from flask import Flask, redirect, render_template, request, send_file, url_for

from lead_mining.adapters.douyin_adapter import DouyinAdapter
from lead_mining.adapters.douyin_playwright_adapter import DouyinPlaywrightAdapter
from lead_mining.adapters.xiaohongshu_adapter import XiaohongshuAdapter
from lead_mining.adapters.xiaohongshu_playwright_adapter import XiaohongshuPlaywrightAdapter
from lead_mining.core.config import load_config
from lead_mining.core.http_client import RequestManager
from lead_mining.core.types import CrawlIssue, RawComment
from lead_mining.exporters.file_exporter import OUTPUT_COLUMNS, export_leads
from lead_mining.fetchers.mediacrawler_fetcher import MediaCrawlerFetcher
from lead_mining.fetchers.real_comment_fetcher import FetchRequest
from lead_mining.services.pipeline_service import LeadPipelineService


BASE_DIR = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = BASE_DIR / "templates"
OUTPUT_DIR = BASE_DIR / "data" / "output"
RUN_OUTPUT_DIR = OUTPUT_DIR / "runs"

app = Flask(__name__, template_folder=str(TEMPLATE_DIR))

HOT_KEYWORDS = [
    "装修公司推荐",
    "装修避坑",
    "全包装修",
    "半包装修",
    "旧房翻新",
    "新房装修",
    "装修预算",
    "装修报价",
    "装修设计",
    "交房装修",
]


@app.errorhandler(Exception)
def handle_unexpected_error(exc: Exception):
    if os.environ.get("WEB_APP_DEBUG_ERRORS", "1") == "1":
        detail = traceback.format_exc()
        return f"<h3>Internal Server Error</h3><pre>{detail}</pre>", 500
    return "Internal Server Error", 500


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


def parse_datetime(value: str) -> Optional[datetime]:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def parse_keywords(text: str) -> List[str]:
    raw = (text or "").strip()
    if not raw:
        return []
    parts = re.split(r"[\n,，;；]+", raw)
    out: List[str] = []
    for item in parts:
        kw = item.strip()
        if kw:
            out.append(kw)
    return out


def parse_text_list(text: str) -> List[str]:
    raw = (text or "").strip()
    if not raw:
        return []
    parts = re.split(r"[\n,，；;]+", raw)
    out: List[str] = []
    for item in parts:
        val = item.strip()
        if not val:
            continue
        if "请输入" in val or "示例" in val:
            continue
        if "example" in val.lower():
            continue
        out.append(val)
    return out


def parse_comment_time(raw: str, crawl_time: datetime) -> datetime:
    text = (raw or "").strip()
    if not text:
        return crawl_time
    try:
        # unix timestamp (seconds/ms)
        num = int(text)
        if num > 10_000_000_000:
            num = num // 1000
        return datetime.fromtimestamp(num)
    except Exception:
        pass
    dt = parse_datetime(text)
    return dt or crawl_time


def build_runtime_config(form: Dict[str, str], platforms: List[str]) -> Dict[str, Any]:
    cfg = load_config("config/pipeline.yaml")

    keywords = parse_keywords(form.get("keywords") or "")
    if keywords:
        cfg["keywords"] = keywords
    competitors = cfg.setdefault("competitor_accounts", {})
    competitors["xiaohongshu"] = parse_text_list(form.get("xhs_creators") or "")
    competitors["douyin"] = parse_text_list(form.get("douyin_creators") or "")

    mode = form.get("mode") or "real"
    cfg["mode"] = mode
    cfg["max_records"] = int(form.get("max_records") or cfg.get("max_records", 30))
    cfg["min_output_records"] = 0 if mode == "real" else int(cfg.get("min_output_records", 5))

    crawler_cfg = cfg.setdefault("crawler", {})
    crawler_cfg["use_playwright"] = form.get("use_playwright") == "on"
    xhs_cfg = crawler_cfg.setdefault("xiaohongshu", {})
    dy_cfg = crawler_cfg.setdefault("douyin", {})
    xhs_cfg["headless"] = form.get("xhs_headless") == "on"
    dy_cfg["headless"] = form.get("dy_headless") == "on"
    xhs_cfg["manual_login_on_risk"] = form.get("xhs_manual_login") == "on"

    cfg["_run_platforms"] = platforms or ["xiaohongshu", "douyin"]

    llm_cfg = cfg.setdefault("llm", {})
    llm_cfg["enabled"] = form.get("llm_enabled") == "on"
    if form.get("llm_model"):
        llm_cfg["model"] = form.get("llm_model")
    if form.get("llm_base_url"):
        llm_cfg["base_url"] = form.get("llm_base_url")
    if form.get("llm_api_key"):
        llm_cfg["api_key"] = form.get("llm_api_key")

    cfg["_start_time"] = form.get("start_time", "").strip()
    cfg["_end_time"] = form.get("end_time", "").strip()
    return cfg


def run_pipeline(cfg: Dict[str, Any]) -> Dict[str, Any]:
    comments: List[RawComment] = []
    issues: List[CrawlIssue] = []
    platforms = set(cfg.get("_run_platforms", []))
    use_playwright = bool((cfg.get("crawler", {}) or {}).get("use_playwright", False))
    fetcher_type = str((cfg.get("real_fetcher", {}) or {}).get("type", "")).strip().lower()

    if fetcher_type == "mediacrawler":
        requests: List[FetchRequest] = []
        if "xiaohongshu" in platforms:
            requests.append(
                FetchRequest(
                    platform="xiaohongshu",
                    keywords=cfg.get("keywords", []) or [],
                    competitor_accounts=((cfg.get("competitor_accounts", {}) or {}).get("xiaohongshu", []) or []),
                    start_time=cfg.get("_start_time", ""),
                    end_time=cfg.get("_end_time", ""),
                )
            )
        if "douyin" in platforms:
            requests.append(
                FetchRequest(
                    platform="douyin",
                    keywords=cfg.get("keywords", []) or [],
                    competitor_accounts=((cfg.get("competitor_accounts", {}) or {}).get("douyin", []) or []),
                    start_time=cfg.get("_start_time", ""),
                    end_time=cfg.get("_end_time", ""),
                )
            )
        rows, its = MediaCrawlerFetcher(cfg).fetch_multi(requests)
        comments.extend(rows)
        issues.extend(its)
        platforms = set()

    if "xiaohongshu" in platforms:
        if use_playwright:
            rows, its = XiaohongshuPlaywrightAdapter(cfg).collect()
        else:
            rm = RequestManager(
                interval_seconds=float(cfg.get("request_interval_seconds", 1.8)),
                timeout_seconds=int(cfg.get("request_timeout_seconds", 20)),
            )
            rows, its = XiaohongshuAdapter(cfg, rm).collect()
        comments.extend(rows)
        issues.extend(its)

    if "douyin" in platforms:
        if use_playwright:
            rows, its = DouyinPlaywrightAdapter(cfg).collect()
        else:
            rm = RequestManager(
                interval_seconds=float(cfg.get("request_interval_seconds", 1.8)),
                timeout_seconds=int(cfg.get("request_timeout_seconds", 20)),
            )
            rows, its = DouyinAdapter(cfg, rm).collect()
        comments.extend(rows)
        issues.extend(its)

    # crawl time window filter
    start_dt = parse_datetime(cfg.get("_start_time", ""))
    end_dt = parse_datetime(cfg.get("_end_time", ""))
    if end_dt and end_dt.hour == 0 and end_dt.minute == 0 and end_dt.second == 0:
        end_dt = end_dt.replace(hour=23, minute=59, second=59)
    filtered: List[RawComment] = []
    for c in comments:
        t = parse_comment_time(c.comment_time or "", c.crawl_time)
        if start_dt and t < start_dt:
            continue
        if end_dt and t > end_dt:
            continue
        filtered.append(c)
    comments = filtered

    comments = comments[: int(cfg.get("max_records", 30))]
    leads = LeadPipelineService(cfg).build_leads(comments)
    leads = leads[: int(cfg.get("max_records", 30))]

    RUN_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    excel_name = f"leads_{stamp}.xlsx"
    csv_name = f"leads_{stamp}.csv"
    excel_path = RUN_OUTPUT_DIR / excel_name
    csv_path = RUN_OUTPUT_DIR / csv_name
    export_leads(leads, str(excel_path), str(csv_path))

    if leads:
        preview_df = pd.DataFrame(
            [
                {
                    "线索来源": x.source,
                    "平台": x.platform,
                    "抓取时间": x.crawl_time,
                    "关联内容链接": x.content_link,
                    "用户昵称": x.nickname,
                    "评论原文": x.comment_text,
                    "提取需求": x.extracted_need_json,
                    "意向评分": x.intent_score,
                    "建议触达话术": x.suggested_script,
                    "关联竞品": x.competitor,
                }
                for x in leads
            ],
            columns=OUTPUT_COLUMNS,
        ).head(50)
    else:
        preview_df = pd.DataFrame(columns=OUTPUT_COLUMNS)

    return {
        "lead_count": len(leads),
        "comment_count": len(comments),
        "excel_name": excel_name,
        "csv_name": csv_name,
        "issues": [f"{i.platform}: {i.reason} {i.detail}".strip() for i in issues],
        "diagnosis": build_diagnosis(issues, len(comments), len(leads)),
        "preview_html": preview_df.to_html(index=False, classes="preview-table", escape=False),
    }


def build_diagnosis(issues: List[CrawlIssue], comment_count: int, lead_count: int) -> List[str]:
    tips: List[str] = []
    if comment_count == 0:
        tips.append("本次未抓到评论数据（0条），优先检查登录态和验证码页。")
    if lead_count == 0 and comment_count > 0:
        tips.append("抓到评论但线索为0，可能被意向过滤或时间段过滤掉了。")

    for i in issues:
        reason = i.reason
        if reason in {"login_material_missing", "state_not_logged_in", "login_required"}:
            tips.append(f"{i.platform} 登录态无效：请点击“准备登录态”后重试。")
        elif reason in {"security_page", "captcha_page", "note_security_page"}:
            tips.append(f"{i.platform} 命中风控/验证码：请关闭无头模式并人工通过验证后再跑。")
        elif reason == "no_video_links":
            tips.append("抖音搜索页没有解析到视频卡片，通常是验证码页或页面结构变更。")
        elif reason == "empty_result":
            tips.append(f"{i.platform} 返回空结果：可能是当前IP风控或关键词过窄。")
        elif reason == "semi_automated":
            tips.append("抖音当前属于半自动方案，建议人工验证后再执行采集。")

    uniq: List[str] = []
    seen = set()
    for t in tips:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq[:10]


def get_login_status() -> Dict[str, Dict[str, str]]:
    status: Dict[str, Dict[str, str]] = {
        "xiaohongshu": {"state": "unknown", "message": ""},
        "douyin": {"state": "unknown", "message": ""},
    }

    # Xiaohongshu: call user/me with cookies from storage state
    xhs_path = BASE_DIR / "data" / "cookies" / "xhs_storage_state.json"
    if not xhs_path.exists():
        status["xiaohongshu"] = {"state": "missing", "message": "未找到登录态文件 xhs_storage_state.json"}
    else:
        try:
            obj = json.loads(xhs_path.read_text(encoding="utf-8"))
            cookies = {
                c["name"]: c["value"]
                for c in obj.get("cookies", [])
                if "xiaohongshu.com" in c.get("domain", "")
            }
            resp = requests.get(
                "https://edith.xiaohongshu.com/api/sns/web/v2/user/me",
                headers={"User-Agent": "Mozilla/5.0"},
                cookies=cookies,
                timeout=20,
            )
            data = resp.json()
            if int(data.get("code", -1)) == 0:
                guest = bool((data.get("data") or {}).get("guest", True))
                if guest:
                    status["xiaohongshu"] = {"state": "guest", "message": "游客态（guest=true），建议重新登录保存状态。"}
                else:
                    uid = str((data.get("data") or {}).get("user_id", ""))
                    status["xiaohongshu"] = {"state": "ok", "message": f"已登录，user_id={uid}"}
            else:
                status["xiaohongshu"] = {"state": "invalid", "message": f"接口返回 code={data.get('code')}，登录态失效。"}
        except Exception as e:
            status["xiaohongshu"] = {"state": "invalid", "message": f"检测失败：{e}"}

    # Douyin: heuristic by cookie presence in storage state
    dy_path = BASE_DIR / "data" / "cookies" / "douyin_storage_state.json"
    if not dy_path.exists():
        status["douyin"] = {"state": "missing", "message": "未找到登录态文件 douyin_storage_state.json"}
    else:
        try:
            obj = json.loads(dy_path.read_text(encoding="utf-8"))
            cookies = [
                c.get("name", "")
                for c in obj.get("cookies", [])
                if "douyin.com" in c.get("domain", "")
            ]
            login_like = {"sessionid", "sessionid_ss", "passport_auth_status", "passport_auth_mix_state"}
            hit = [c for c in cookies if c in login_like]
            if hit:
                status["douyin"] = {"state": "ok", "message": f"检测到登录相关Cookie：{', '.join(hit)}"}
            else:
                status["douyin"] = {"state": "guest", "message": "未检测到明显登录Cookie，可能仍是游客态。"}
        except Exception as e:
            status["douyin"] = {"state": "invalid", "message": f"检测失败：{e}"}

    return status


def default_form_values() -> Dict[str, Any]:
    cfg = load_config("config/pipeline.yaml")
    kw = cfg.get("keywords", []) or HOT_KEYWORDS
    cp = cfg.get("competitor_accounts", {}) or {}
    return {
        "mode": cfg.get("mode", "real"),
        "keywords": "\n".join(kw),
        "xhs_creators": "\n".join((cp.get("xiaohongshu", []) or [])),
        "douyin_creators": "\n".join((cp.get("douyin", []) or [])),
        "max_records": cfg.get("max_records", 30),
        "platforms": ["xiaohongshu", "douyin"],
        "use_playwright": bool((cfg.get("crawler", {}) or {}).get("use_playwright", True)),
        "xhs_headless": bool(((cfg.get("crawler", {}) or {}).get("xiaohongshu", {}) or {}).get("headless", True)),
        "dy_headless": bool(((cfg.get("crawler", {}) or {}).get("douyin", {}) or {}).get("headless", True)),
        "xhs_manual_login": bool(((cfg.get("crawler", {}) or {}).get("xiaohongshu", {}) or {}).get("manual_login_on_risk", False)),
        "llm_enabled": bool((cfg.get("llm", {}) or {}).get("enabled", False)),
        "llm_model": (cfg.get("llm", {}) or {}).get("model", "gpt-4o-mini"),
        "llm_base_url": (cfg.get("llm", {}) or {}).get("base_url", ""),
        "start_time": "",
        "end_time": "",
    }


@app.route("/", methods=["GET"])
def index():
    return render_template(
        "index.html",
        form=default_form_values(),
        result=None,
        login_msg="",
        login_status=get_login_status(),
    )


@app.route("/run", methods=["POST"])
def run_job():
    form = request.form.to_dict(flat=True)
    platforms = request.form.getlist("platforms")
    form["platforms"] = platforms
    cfg = build_runtime_config(form, platforms)
    result = run_pipeline(cfg)
    values = default_form_values()
    values.update(form)
    values["platforms"] = platforms
    values["use_playwright"] = form.get("use_playwright") == "on"
    values["xhs_headless"] = form.get("xhs_headless") == "on"
    values["dy_headless"] = form.get("dy_headless") == "on"
    values["xhs_manual_login"] = form.get("xhs_manual_login") == "on"
    values["llm_enabled"] = form.get("llm_enabled") == "on"
    return render_template(
        "index.html",
        form=values,
        result=result,
        login_msg="",
        login_status=get_login_status(),
    )


@app.route("/prepare_login", methods=["POST"])
def prepare_login():
    platform = request.form.get("prepare_platform", "all")
    wait_ms = request.form.get("prepare_wait_ms", "180000")
    channel = request.form.get("prepare_channel", "").strip()
    cmd = [sys.executable, str(BASE_DIR / "src" / "login_and_save_state.py"), "--platform", platform, "--wait-ms", wait_ms]
    if channel:
        cmd.extend(["--channel", channel])
    subprocess.run(cmd, check=True)
    msg = f"已完成 {platform} 登录态保存。"
    return render_template(
        "index.html",
        form=default_form_values(),
        result=None,
        login_msg=msg,
        login_status=get_login_status(),
    )


@app.route("/check_status", methods=["GET"])
def check_status():
    return render_template(
        "index.html",
        form=default_form_values(),
        result=None,
        login_msg="已刷新登录状态。",
        login_status=get_login_status(),
    )


@app.route("/download/<path:filename>", methods=["GET"])
def download(filename: str):
    target = (RUN_OUTPUT_DIR / filename).resolve()
    if RUN_OUTPUT_DIR.resolve() not in target.parents:
        return "invalid file", 400
    if not target.exists():
        return "file not found", 404
    return send_file(target, as_attachment=True)


if __name__ == "__main__":
    os.chdir(BASE_DIR)
    load_simple_env(BASE_DIR.parent / ".env")
    load_simple_env(BASE_DIR / ".env")
    app.run(host="127.0.0.1", port=5055, debug=False)
