"""服務合約日期辨識：上傳後呼叫 Gemini，取出開始服務年份。

待填：GEMINI_API_KEY
使用者稍後會提供 backend/.env。尚未設定金鑰時，上傳流程仍可完成，
辨識會回傳 pending，不會假裝讀出年份。
"""
from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

from config import settings

_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
_YEAR_RE = re.compile(r"^(19|20)\d{2}$")
_DATE_RE = re.compile(r"(19|20)\d{2}")
_PROMPT = (
    "這是一份照顧服務合約，可能是圖片或 PDF。"
    "請找出合約的開始服務日期，也就是服務起始日、到職日或合約開始日。"
    "只回傳 JSON，不要其他文字："
    '{"start_date":"YYYY-MM-DD","start_year":"YYYY"}。'
    "若只有年份，start_date 可留空，start_year 仍填西元年。"
    "若是民國年，請換成西元年。找不到日期時兩個欄位都留空字串。"
)


class GeminiPending(Exception):
    """金鑰尚未填入，辨識流程停在待填狀態。"""


class GeminiError(Exception):
    """Gemini 呼叫失敗或回傳無法使用。"""


def gemini_ready() -> bool:
    return settings.gemini_ready


def _mime_kind(mime: str) -> str:
    return "document" if mime == "application/pdf" else "image"


def _extract_text(payload: dict[str, Any]) -> str:
    chunks: list[str] = []
    for step in payload.get("steps") or []:
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        for block in step.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                chunks.append(str(block.get("text") or ""))
    if chunks:
        return "\n".join(chunks).strip()
    output = payload.get("output_text")
    return str(output or "").strip()


def _parse_year(raw: str) -> dict[str, str]:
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
    start_date = str(data.get("start_date") or "").strip()
    start_year = str(data.get("start_year") or "").strip()
    if not _YEAR_RE.match(start_year):
        found = _DATE_RE.search(start_date) or _DATE_RE.search(text)
        start_year = found.group(0) if found else ""
    if start_year and not _YEAR_RE.match(start_year):
        start_year = ""
    return {"start_date": start_date, "start_year": start_year, "raw": text}


async def extract_start_year(file_bytes: bytes, mime: str) -> dict[str, str]:
    """把合約檔送給 Gemini，回傳 start_date / start_year。

    待填：GEMINI_API_KEY。金鑰空白時丟出 GeminiPending。
    """
    # 待填：GEMINI_API_KEY
    if not settings.gemini_ready:
        raise GeminiPending("Gemini API key 尚未設定，年份辨識待填")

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
                    "start_date": {"type": "string"},
                    "start_year": {"type": "string"},
                },
                "required": ["start_date", "start_year"],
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
        raise GeminiError("合約日期辨識連線失敗，請稍後再試") from exc
    if res.status_code >= 400:
        raise GeminiError("合約日期辨識失敗，請確認檔案清楚後再傳一次")
    try:
        payload = res.json()
    except ValueError as exc:
        raise GeminiError("合約日期辨識結果無法讀取") from exc
    parsed = _parse_year(_extract_text(payload if isinstance(payload, dict) else {}))
    if not parsed["start_year"]:
        raise GeminiError("合約裡找不到開始服務日期，請換一份清楚的合約再傳")
    return parsed
