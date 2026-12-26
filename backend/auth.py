"""LINE 登入與 session。

- session：itsdangerous 簽章 cookie（gps_session），存 caregiver_id / line_user_id / 顯示資料。
- live：標準 LINE Login OAuth2（authorize → token → profile）。
- mock：本機免 LINE Channel，用 .env 指定或自動抓一位已綁定的 chats 測試。
"""
from __future__ import annotations

import secrets
from urllib.parse import urlencode

import httpx
from itsdangerous import BadSignature, URLSafeSerializer

from config import settings

COOKIE_NAME = "gps_session"
_serializer = URLSafeSerializer(settings.session_secret, salt="gps-session")

_LINE_AUTH = "https://access.line.me/oauth2/v2.1/authorize"
_LINE_TOKEN = "https://api.line.me/oauth2/v2.1/token"
_LINE_PROFILE = "https://api.line.me/v2/profile"


def dump_session(data: dict) -> str:
    return _serializer.dumps(data)


def load_session(cookie: str | None) -> dict | None:
    if not cookie:
        return None
    try:
        return _serializer.loads(cookie)
    except BadSignature:
        return None


# ---------- LINE OAuth (live) ----------

def build_authorize_url(state: str) -> str:
    q = {
        "response_type": "code",
        "client_id": settings.line_channel_id,
        "redirect_uri": settings.line_callback_url,
        "state": state,
        "scope": "profile openid",
    }
    return f"{_LINE_AUTH}?{urlencode(q)}"


def new_state() -> str:
    return secrets.token_urlsafe(16)


async def exchange_code_for_profile(code: str) -> dict:
    """code → access_token → LINE profile（{userId, displayName, pictureUrl}）。"""
    async with httpx.AsyncClient(timeout=20) as client:
        tok = await client.post(
            _LINE_TOKEN,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.line_callback_url,
                "client_id": settings.line_channel_id,
                "client_secret": settings.line_channel_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        tok.raise_for_status()
        access_token = tok.json()["access_token"]
        prof = await client.get(_LINE_PROFILE, headers={"Authorization": f"Bearer {access_token}"})
        prof.raise_for_status()
        return prof.json()
