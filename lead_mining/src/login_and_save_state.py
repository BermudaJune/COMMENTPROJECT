from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, Tuple

import requests
from playwright.sync_api import sync_playwright


PLATFORM_META: Dict[str, Tuple[str, str]] = {
    "xhs": ("https://www.xiaohongshu.com/explore", "data/cookies/xhs_storage_state.json"),
    "douyin": ("https://www.douyin.com/", "data/cookies/douyin_storage_state.json"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Manual login helper for XHS/Douyin")
    parser.add_argument("--platform", choices=["xhs", "douyin", "all"], default="xhs")
    parser.add_argument("--state-path", default="")
    parser.add_argument("--wait-ms", type=int, default=180000)
    parser.add_argument("--channel", default="", help="Browser channel, e.g. chrome/msedge")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    targets = ["xhs", "douyin"] if args.platform == "all" else [args.platform]

    with sync_playwright() as p:
        for platform in targets:
            url, default_path = PLATFORM_META[platform]
            path_text = args.state_path if (args.state_path and len(targets) == 1) else default_path
            state_path = Path(path_text)
            if not state_path.is_absolute():
                state_path = project_root / state_path
            state_path.parent.mkdir(parents=True, exist_ok=True)

            launch_args = {"headless": False}
            if args.channel.strip():
                launch_args["channel"] = args.channel.strip()
            browser = p.chromium.launch(**launch_args)
            context = browser.new_context()
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            print(f"[info] {platform}: opened {url}")
            print(f"[info] {platform}: please complete login/captcha in {args.wait_ms} ms.")
            page.wait_for_timeout(args.wait_ms)
            context.storage_state(path=str(state_path))
            print(f"[done] {platform}: saved storage state -> {state_path}")
            context.close()
            browser.close()
            _print_login_check(platform, state_path)


def _print_login_check(platform: str, state_path: Path) -> None:
    if platform != "xhs":
        print(f"[check] {platform}: please verify by running crawler page status check.")
        return
    try:
        obj = json.loads(state_path.read_text(encoding="utf-8"))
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
        if int(data.get("code", -1)) != 0:
            print(f"[check] xhs: login invalid, code={data.get('code')}")
            return
        guest = bool((data.get("data") or {}).get("guest", True))
        if guest:
            print("[check] xhs: still guest=true, please login again in browser before closing.")
        else:
            uid = str((data.get("data") or {}).get("user_id", ""))
            print(f"[check] xhs: login ok, user_id={uid}")
    except Exception as exc:
        print(f"[check] xhs: verify failed: {exc}")


if __name__ == "__main__":
    main()
