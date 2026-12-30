"""Cloudflare D1 REST 客戶端（本機後端直連 D1）。

用帳號層級 API Token 呼叫 D1 query 端點：
  POST /accounts/{account_id}/d1/database/{database_id}/query
body: { sql, params }
"""
from __future__ import annotations

import os
import sqlite3
from typing import Any, Sequence

import httpx

from config import settings

_API_BASE = "https://api.cloudflare.com/client/v4"

# 本地 SQLite 備援檔（與本檔同目錄）：D1 的 chats 讀不到時改查這裡。
LOCAL_SQLITE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "local.sqlite")

# chats 表結構與 LineBot_prod 完全對齊（欄位名、型別、主鍵一致）。
_LOCAL_CHATS_DDL = """
CREATE TABLE IF NOT EXISTS "chats" (
    id TEXT PRIMARY KEY,
    line_nickname TEXT,
    name TEXT NOT NULL,
    custom_name TEXT,
    caregiver_id TEXT,
    picture_url TEXT,
    category TEXT NOT NULL DEFAULT '',
    caregiver_level TEXT,
    caregiver_regions TEXT,
    caregiver_busy TEXT,
    caregiver_hours TEXT,
    category_id TEXT
)
"""

# 個人加值每日歷史：本機可寫，之後可同步到 D1。同一人／需求／國內外／同一天只留最後一次。
_LOCAL_VALUE_HISTORY_DDL = """
CREATE TABLE IF NOT EXISTS "value_history" (
    caregiver_id TEXT NOT NULL,
    demand TEXT NOT NULL,
    scope TEXT NOT NULL,
    net INTEGER NOT NULL,
    recorded_on TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (caregiver_id, demand, scope, recorded_on)
)
"""

_LOCAL_CERT_PHOTOS_DDL = """
CREATE TABLE IF NOT EXISTS "cert_photos" (
    id TEXT PRIMARY KEY,
    caregiver_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    holder TEXT NOT NULL DEFAULT '',
    issuer TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    level TEXT NOT NULL DEFAULT '',
    field TEXT NOT NULL DEFAULT '',
    issued_on TEXT NOT NULL DEFAULT '',
    ocr_text TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    original_name TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
)
"""

_LOCAL_CERT_APPEALS_DDL = """
CREATE TABLE IF NOT EXISTS "cert_appeals" (
    id TEXT PRIMARY KEY,
    caregiver_id TEXT NOT NULL,
    cert_id TEXT NOT NULL,
    from_category TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    resolved_category TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    resolved_at TEXT NOT NULL DEFAULT ''
)
"""

_LOCAL_NOTICES_DDL = """
CREATE TABLE IF NOT EXISTS "notices" (
    id TEXT PRIMARY KEY,
    audience TEXT NOT NULL,
    caregiver_id TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    ref_id TEXT NOT NULL DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
)
"""

_LOCAL_CERT_LEGACY_DDL = """
CREATE TABLE IF NOT EXISTS "cert_legacy" (
    caregiver_id TEXT PRIMARY KEY,
    original_text TEXT NOT NULL DEFAULT ''
)
"""

_LOCAL_SERVICE_CONTRACT_DDL = """
CREATE TABLE IF NOT EXISTS "service_contracts" (
    caregiver_id TEXT PRIMARY KEY,
    filename TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT '',
    start_year TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    gemini_raw TEXT NOT NULL DEFAULT '',
    original_name TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
)
"""


def ensure_local_db() -> str:
    """建立／確保本地 SQLite 檔與 chats、value_history 表存在，回傳檔案路徑。"""
    conn = sqlite3.connect(LOCAL_SQLITE_PATH)
    try:
        conn.execute(_LOCAL_CHATS_DDL)
        conn.execute(_LOCAL_VALUE_HISTORY_DDL)
        conn.execute(_LOCAL_CERT_PHOTOS_DDL)
        conn.execute(_LOCAL_CERT_LEGACY_DDL)
        conn.execute(_LOCAL_SERVICE_CONTRACT_DDL)
        conn.execute(_LOCAL_CERT_APPEALS_DDL)
        conn.execute(_LOCAL_NOTICES_DDL)
        cols = [row[1] for row in conn.execute("PRAGMA table_info(service_contracts)")]
        if "original_name" not in cols:
            conn.execute("ALTER TABLE service_contracts ADD COLUMN original_name TEXT NOT NULL DEFAULT ''")
        cert_cols = [row[1] for row in conn.execute("PRAGMA table_info(cert_photos)")]
        for col in ("category", "original_name", "mime"):
            if col not in cert_cols:
                conn.execute(f"ALTER TABLE cert_photos ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
        conn.commit()
    finally:
        conn.close()
    return LOCAL_SQLITE_PATH


def _local_linebot_query(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    """對本地 SQLite 跑同一段 SQL（D1 即 SQLite，語法一致）。檔案/表不存在時回空。"""
    if not os.path.exists(LOCAL_SQLITE_PATH):
        return []
    try:
        conn = sqlite3.connect(LOCAL_SQLITE_PATH)
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.execute(sql, list(params) if params else [])
            return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


class D1Error(RuntimeError):
    pass


async def _query(database_id: str, sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    if not settings.d1_ready:
        raise D1Error("尚未設定 CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN（請複製 .env.example 成 .env 並填入）")
    url = f"{_API_BASE}/accounts/{settings.account_id}/d1/database/{database_id}/query"
    headers = {"Authorization": f"Bearer {settings.api_token}", "Content-Type": "application/json"}
    body: dict[str, Any] = {"sql": sql}
    if params:
        body["params"] = list(params)
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(url, headers=headers, json=body)
    try:
        data = resp.json()
    except Exception:
        raise D1Error(f"D1 回應非 JSON（HTTP {resp.status_code}）：{resp.text[:200]}")
    if resp.status_code >= 400 or not data.get("success", False):
        errs = data.get("errors") or [{"message": resp.text[:200]}]
        raise D1Error(f"D1 查詢失敗（HTTP {resp.status_code}）：{errs}")
    result = data.get("result") or []
    if not result:
        return []
    return result[0].get("results") or []


# 月嫂資料欄位順序：證照緊接在相關證照名稱後面、可4小時前面。
MONTHSAO_COLUMNS = (
    "caregiver_id", "註冊日期", "姓名", "自訂接案日期", "客服接案日期",
    "月嫂級別", "月嫂調等日期", "盟學院會員", "會員期限", "手機", "生日",
    "連絡電話", "LINEID", "Email", "居住地址", "級別", "會員期限1",
    "服務起始年", "是否有保母證", "是否有良民證", "受訓單位名稱",
    "相關證照名稱", "證照", "可4小時", "可9小時", "可24小時", "備註",
    "_key", "create_datetime", "update_datetime",
    "托育保母級別", "育嬰師級別", "幼兒管家級別", "aid",
)

# ---------- cares 資料庫 ----------

async def cares_query(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    return await _query(settings.d1_cares, sql, params)


async def cares_execute(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    """寫入（INSERT/UPDATE/DELETE）亦走同一端點。"""
    return await _query(settings.d1_cares, sql, params)


# ---------- LineBot_prod 資料庫 ----------

async def linebot_query(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    """先查 D1 chats；D1 失敗或查無資料時，退回本地 SQLite 備援（backend/local.sqlite）。"""
    rows: list[dict] = []
    try:
        rows = await _query(settings.d1_linebot, sql, params)
        if rows:
            return rows
    except D1Error:
        rows = []
    local = _local_linebot_query(sql, params)
    return local if local else rows


async def linebot_query_d1(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    """只查 D1 LineBot_prod（不退回本地；失敗丟 D1Error）。"""
    return await _query(settings.d1_linebot, sql, params)


async def linebot_execute_d1(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    """對 D1 LineBot_prod 寫入（INSERT/UPDATE；失敗丟 D1Error）。"""
    return await _query(settings.d1_linebot, sql, params)


def local_linebot_query(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    """只查本地 SQLite 備援。"""
    return _local_linebot_query(sql, params)


def local_linebot_execute(sql: str, params: Sequence[Any] | None = None) -> None:
    """對本地 SQLite 備援寫入（INSERT/UPDATE）。"""
    ensure_local_db()
    conn = sqlite3.connect(LOCAL_SQLITE_PATH)
    try:
        conn.execute(sql, list(params) if params else [])
        conn.commit()
    finally:
        conn.close()
