"""證書四項資料：受證人、證書名稱含等級、發證單位、發證日期。

待填：GEMINI_API_KEY。金鑰空白時丟出 GeminiPending。
"""
from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

from config import settings
from contract_gemini import GeminiError, GeminiPending, _extract_text, _mime_kind

_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
_PROMPT = (
    "這是一張照顧相關證書，可能是圖片或 PDF。"
    "請讀出四項：受證人、證書名稱含等級、發證單位、發證日期。"
    "只回傳 JSON，不要其他文字："
    '{"holder":"","title":"","level":"","issuer":"","issued_on":""}。'
    "title 填證書名稱，level 填等級，例如丙級；沒有等級就留空。"
    "issued_on 盡量用 YYYY-MM-DD；若是民國年請換成西元。"
    "讀不到的欄位留空字串。"
)


def _parse_fields(raw: str) -> dict[str, str]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    data: dict[str, Any] = {}
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            data = parsed
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, dict):
                    data = parsed
            except json.JSONDecodeError:
                data = {}
    title = str(data.get("title") or "").strip()
    level = str(data.get("level") or "").strip()
    title_level = f"{title} {level}".strip()
    return {
        "受證人": str(data.get("holder") or "").strip(),
        "發證單位": str(data.get("issuer") or "").strip(),
        "主名稱": title,
        "級別": level,
        "主名稱與級別": title_level,
        "專業領域": "",
        "發證日期": str(data.get("issued_on") or "").strip(),
        "ocr_text": text,
    }


async def extract_cert_fields(file_bytes: bytes, mime: str, caregiver_name: str = "") -> dict[str, str]:
    if not settings.gemini_ready:
        raise GeminiPending("Gemini API key 尚未設定，證書辨識待填")

    body = {
        "model": settings.gemini_model,
        "input": [
            {
                "type": _mime_kind(mime),
                "data": base64.b64encode(file_bytes).decode("ascii"),
                "mime_type": mime,
            },
            {"type": "text", "text": _PROMPT},
        ],
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": {
                "type": "object",
                "properties": {
                    "holder": {"type": "string"},
                    "title": {"type": "string"},
                    "level": {"type": "string"},
                    "issuer": {"type": "string"},
                    "issued_on": {"type": "string"},
                },
                "required": ["holder", "title", "level", "issuer", "issued_on"],
            },
        },
    }
    headers = {
        "x-goog-api-key": settings.gemini_api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            res = await client.post(_GEMINI_URL, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise GeminiError("證書讀取連線失敗，請稍後再試") from exc
    if res.status_code >= 400:
        raise GeminiError("證書讀取失敗，請確認檔案清楚後再傳一次")
    try:
        payload = res.json()
    except ValueError as exc:
        raise GeminiError("證書讀取結果無法使用") from exc
    fields = _parse_fields(_extract_text(payload if isinstance(payload, dict) else {}))
    if not fields["受證人"] and caregiver_name:
        fields["受證人"] = caregiver_name
    return fields
