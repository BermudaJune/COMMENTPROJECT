from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any, Dict, Optional

from bs4 import BeautifulSoup


def parse_xhs_initial_state(html: str) -> Optional[Dict[str, Any]]:
    marker = "window.__INITIAL_STATE__="
    start_idx = html.find(marker)
    if start_idx < 0:
        return None
    obj_start = html.find("{", start_idx)
    if obj_start < 0:
        return None
    obj_end = _find_balanced_json_end(html, obj_start)
    if obj_end < 0:
        return None
    raw = html[obj_start:obj_end]
    raw = re.sub(r"\bundefined\b", "null", raw)
    return json.loads(raw)


def parse_douyin_render_data(html: str) -> Optional[Dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    script = soup.find("script", attrs={"id": "RENDER_DATA", "type": "application/json"})
    if not script or not script.text:
        return None
    decoded = urllib.parse.unquote(script.text)
    return json.loads(decoded)


def _find_balanced_json_end(text: str, start_index: int) -> int:
    level = 0
    for idx, ch in enumerate(text[start_index:], start=start_index):
        if ch == "{":
            level += 1
        elif ch == "}":
            level -= 1
            if level == 0:
                return idx + 1
    return -1

