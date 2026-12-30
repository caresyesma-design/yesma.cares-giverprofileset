"""環境設定（從 .env 讀取）。"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent
FRONTEND_DIR = ROOT_DIR / "frontend" / "static"

load_dotenv(BACKEND_DIR / ".env")


def _req(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


class Settings:
    # Cloudflare D1
    account_id: str = _req("CLOUDFLARE_ACCOUNT_ID")
    api_token: str = _req("CLOUDFLARE_API_TOKEN")
    d1_cares: str = _req("D1_CARES_DATABASE_ID", "b161d158-a9c3-4aa9-b8fa-d90356ca3e64")
    d1_linebot: str = _req("D1_LINEBOT_DATABASE_ID", "498866ed-6c81-43f3-b12b-3172e1708280")

    # Session
    session_secret: str = _req("AUTH_SESSION_SECRET", "dev-insecure-secret-change-me")

    # LINE
    line_auth_mode: str = _req("LINE_AUTH_MODE", "mock").strip().lower()
    line_channel_id: str = _req("LINE_CHANNEL_ID")
    line_channel_secret: str = _req("LINE_CHANNEL_SECRET")
    line_callback_url: str = _req("LINE_CALLBACK_URL", "http://127.0.0.1:8000/auth/line/callback")
    mock_line_user_id: str = _req("MOCK_LINE_USER_ID")
    mock_caregiver_id: str = _req("MOCK_CAREGIVER_ID")

    # Server
    host: str = _req("HOST", "127.0.0.1")
    port: int = int(_req("PORT", "8000") or "8000")

    # Gemini：合約開始服務年份辨識。待填 GEMINI_API_KEY。
    gemini_api_key: str = _req("GEMINI_API_KEY")
    gemini_model: str = _req("GEMINI_MODEL", "gemini-helium") or "gemini-helium"

    # .env.example 的預留值；視為「尚未設定」
    _PLACEHOLDERS = {
        "", "your_account_id", "your_api_token", "change-me",
        "change-me-to-a-long-random-string", "your_gemini_api_key",
    }

    @property
    def d1_ready(self) -> bool:
        return (self.account_id not in self._PLACEHOLDERS
                and self.api_token not in self._PLACEHOLDERS)

    @property
    def gemini_ready(self) -> bool:
        return self.gemini_api_key not in self._PLACEHOLDERS


settings = Settings()
