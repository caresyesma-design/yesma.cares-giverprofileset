"""用 Cloudflare Workers AI Gemma 4 讀證書圖片。"""
from __future__ import annotations

import base64
import json
import re
import tomllib
from pathlib import Path
from typing import Any

import httpx

from cert_classify import BOARD_ROWS, FIXED_SHORT_NAMES, category_guide_text, category_short_name, classify_cert
from config import settings

_MODEL = "@cf/google/gemma-4-26b-a4b-it"
_WRANGLER_PATHS = (
    Path.home() / ".wrangler" / "config" / "default.toml",
    Path.home() / "AppData" / "Roaming" / "xdg.config" / ".wrangler" / "config" / "default.toml",
)
_PROMPT = (
    "這是證書或結業證明照片。一張圖裡可能有一份或多份文件。"
    "請讀出圖上每一份文件，只回傳 JSON，不要其他文字："
    '{"certs":[{"類別":"","受證人":"","證書名稱":"","等級":"","發證單位":"","發證日期":"","課程時數":""}]}。'
    "類別必須依下列類別名與描述判斷，只能填類別名：\n"
    + category_guide_text()
    + "\n"
    "先對照各類的名稱、描述與相關內容，再決定類別；不要只因為出現證書、結業、合格這類通用字就歸類。"
    "證書名稱填圖上的完整名稱，需包含課程、證照或訓練的專名，不可只填通用文件種類。"
    "等級填圖上的級別文字，沒有就留空。"
    "課程時數填圖上的時數或學分原文，沒有就留空。"
    "發證日期填圖上的發證、生效或結業日期原文，沒有就留空。"
    "圖上有幾份文件，certs 就有幾筆。"
    "讀不到的欄位留空字串。不要猜測圖上看不到的內容。"
)


class CertReadError(Exception):
    """證書讀取失敗。"""


def _wrangler_oauth_token() -> str:
    for path in _WRANGLER_PATHS:
        if not path.is_file():
            continue
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        token = str(data.get("oauth_token") or "").strip()
        if token:
            return token
    return ""


def _candidate_tokens() -> list[str]:
    tokens: list[str] = []
    for token in (settings.api_token, _wrangler_oauth_token()):
        text = str(token or "").strip()
        if text and text not in tokens and text not in settings._PLACEHOLDERS:
            tokens.append(text)
    return tokens


def _message_text(payload: dict[str, Any]) -> str:
    result = payload.get("result") if isinstance(payload, dict) else None
    if isinstance(result, str):
        return result
    if not isinstance(result, dict):
        return ""
    choices = result.get("choices") or []
    if choices and isinstance(choices[0], dict):
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text") or ""))
                elif isinstance(item, str):
                    parts.append(item)
            joined = "".join(parts).strip()
            if joined:
                return joined
    return str(result.get("response") or result.get("text") or "")


def _parse_json(raw: str) -> dict[str, Any]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"certs": parsed}
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.S)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {}
    return {}


def _clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text in {"未載明", "無", "沒有", "null", "None"} else text


def format_cert_line(fields: dict[str, str]) -> str:
    category = fields.get("類別名稱") or fields.get("類別") or ""
    holder = fields.get("受證人") or "未載明"
    title = fields.get("主名稱") or "未載明"
    level = fields.get("級別") or ""
    name = title if not level or level in title else f"{title} {level}"
    issuer = fields.get("發證單位") or "未載明"
    issued = fields.get("發證日期") or "未載明"
    hours = fields.get("課程時數") or "未載明"
    return f"{{{category}}}|{holder}|{name}|{issuer}|{issued}|{hours}"


def _normalize_cert(item: dict[str, Any], caregiver_name: str, raw: str) -> dict[str, str]:
    title = _clean(item.get("證書名稱") or item.get("title"))
    level = _clean(item.get("等級") or item.get("level"))
    holder = _clean(item.get("受證人") or item.get("holder")) or caregiver_name
    issuer = _clean(item.get("發證單位") or item.get("issuer"))
    issued = _clean(item.get("發證日期") or item.get("issued_on"))
    hours = _clean(item.get("課程時數") or item.get("hours"))
    guessed = _clean(item.get("類別") or item.get("category"))
    category_id = "unsorted"
    short = ""
    if guessed in FIXED_SHORT_NAMES or guessed == "還沒對上類別":
        for row in BOARD_ROWS:
            if row.get("short") == guessed or row.get("name") == guessed:
                category_id = str(row.get("id") or "unsorted")
                short = str(row.get("short") or "")
                break
    if category_id == "unsorted":
        category_id = classify_cert(title, level, issuer, guessed, hours)
        short = category_short_name(category_id)
    title_level = f"{title} {level}".strip()
    return {
        "受證人": holder,
        "發證單位": issuer,
        "主名稱": title,
        "級別": level,
        "主名稱與級別": title_level,
        "專業領域": "",
        "發證日期": issued,
        "課程時數": hours,
        "ocr_text": raw,
        "類別": category_id,
        "類別名稱": short,
        "格式字串": "",
    }


async def extract_certs(file_bytes: bytes, mime: str, caregiver_name: str = "") -> list[dict[str, str]]:
    if mime == "application/pdf":
        raise CertReadError("請上傳證書照片")
    tokens = _candidate_tokens()
    if not tokens:
        raise CertReadError("證書讀取尚未設定完成")
    data_uri = f"data:{mime};base64,{base64.b64encode(file_bytes).decode('ascii')}"
    body = {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _PROMPT},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            }
        ],
        "max_completion_tokens": 1200,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    url = f"https://api.cloudflare.com/client/v4/accounts/{settings.account_id}/ai/run/{_MODEL}"
    last_error = "證書讀取失敗，請確認照片清楚後再傳一次"
    payload: dict[str, Any] | None = None
    async with httpx.AsyncClient(timeout=180.0) as client:
        for token in tokens:
            try:
                res = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json=body,
                )
            except httpx.HTTPError as exc:
                last_error = "證書讀取連線失敗，請稍後再試"
                continue
            if res.status_code in {401, 403}:
                last_error = "證書讀取權限不足"
                continue
            if res.status_code >= 400:
                last_error = "證書讀取失敗，請確認照片清楚後再傳一次"
                continue
            try:
                parsed = res.json()
            except ValueError:
                last_error = "證書讀取結果無法使用"
                continue
            if isinstance(parsed, dict) and parsed.get("success") is False:
                last_error = "證書讀取失敗，請確認照片清楚後再傳一次"
                continue
            payload = parsed if isinstance(parsed, dict) else {}
            break
    if payload is None:
        raise CertReadError(last_error)
    raw = _message_text(payload)
    data = _parse_json(raw)
    items = data.get("certs")
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list) or not items:
        if any(data.get(key) for key in ("受證人", "證書名稱", "holder", "title")):
            items = [data]
        else:
            raise CertReadError("讀不到證書文字，請再拍清楚一點")
    out: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        fields = _normalize_cert(item, caregiver_name, raw)
        if not (fields["主名稱"] or fields["受證人"] or fields["發證單位"]):
            continue
        fields["格式字串"] = format_cert_line(fields)
        out.append(fields)
    if not out:
        raise CertReadError("讀不到證書文字，請再拍清楚一點")
    return out
