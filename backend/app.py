"""月嫂個人資料維護站（本機後端）。

前端：frontend/static（手機優先，沿用 yesma.cares 配色）。
後端：FastAPI，直連 Cloudflare D1（cares / LineBot_prod）。
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import re
import sys
import uuid
from pathlib import Path

from fastapi import Cookie, Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import auth
import cert_classify
import cert_gemini
import cert_ocr
import cert_workers_ai
import contract_gemini
import d1
import healthcard as hc
import recompute
import repos
from cares_quote import apply_rule_amounts, load_certificate_lexicon, load_defs
from config import FRONTEND_DIR, ROOT_DIR, settings

app = FastAPI(title="月嫂個人資料維護站")
_SCRIPTS_DIR = ROOT_DIR / "scripts"
_START_YEAR_SYNC = _SCRIPTS_DIR / "sync_start_year.py"
_CUSTOM_DATES_SYNC = _SCRIPTS_DIR / "sync_custom_dates.py"
_DATE_RANGE_RE = re.compile(
    r"(\d{4})/(\d{1,2})/(\d{1,2})\s*[~至]\s*(\d{4})/(\d{1,2})/(\d{1,2})"
)

DEFAULT_DEMAND = "月嫂"
DEFAULT_SCOPE = "國內"


def _d1_error_message(e: "d1.D1Error") -> str:
    """把 D1 錯誤轉成給使用者看的白話訊息。"""
    text = str(e).lower()
    if "daily row write limit" in text or "free tier daily row write limit" in text:
        return "今日資料庫寫入次數已達上限，請稍後再試。您的資料仍可正常瀏覽。"
    if "daily row read limit" in text or "free tier daily row read limit" in text:
        return "今日資料庫讀取次數已達上限，請稍後再試。您的資料仍可正常瀏覽。"
    return "連線資料庫時發生問題，請稍後再試。"


# ---------- session ----------

def current_session(gps_session: str | None = Cookie(default=None)) -> dict:
    data = auth.load_session(gps_session)
    if not data or not data.get("caregiver_id"):
        raise HTTPException(status_code=401, detail="not_logged_in")
    return data


def _set_session(resp: Response, data: dict) -> None:
    resp.set_cookie(
        auth.COOKIE_NAME, auth.dump_session(data),
        httponly=True, samesite="lax", max_age=60 * 60 * 24 * 14, path="/",
    )


# ---------- 登入 ----------

@app.get("/auth/line/start")
async def line_start(response: Response):
    if not settings.d1_ready:
        return RedirectResponse(url="/login?error=no_d1", status_code=302)
    if settings.line_auth_mode == "mock":
        try:
            chat = None
            cid = settings.mock_caregiver_id.strip()
            if settings.mock_line_user_id.strip():
                chat = await repos.resolve_by_line_user(settings.mock_line_user_id.strip())
            if chat is None and not cid:
                chat = await repos.any_bound_chat()
            if chat is not None:
                cid = chat.get("caregiver_id")
            if not cid:
                return RedirectResponse(url="/login?error=unbound", status_code=302)
            row = await repos.get_caregiver_row(cid)
        except Exception:
            return RedirectResponse(url="/login?error=d1_fail", status_code=302)
        sess = {
            "caregiver_id": cid,
            "line_user_id": (chat or {}).get("id", ""),
            "name": (row or {}).get("姓名") or (chat or {}).get("name") or "",
            "picture_url": (chat or {}).get("picture_url") or "",
            "line_nickname": (chat or {}).get("line_nickname") or "",
        }
        redirect = RedirectResponse(url="/app", status_code=302)
        _set_session(redirect, sess)
        return redirect

    state = auth.new_state()
    redirect = RedirectResponse(url=auth.build_authorize_url(state), status_code=302)
    redirect.set_cookie("gps_oauth_state", state, httponly=True, samesite="lax", max_age=600, path="/")
    return redirect


@app.get("/auth/line/callback")
async def line_callback(code: str = "", state: str = "",
                        gps_oauth_state: str | None = Cookie(default=None)):
    if not code or not state or state != gps_oauth_state:
        return RedirectResponse(url="/login?error=auth", status_code=302)
    profile = await auth.exchange_code_for_profile(code)
    line_user_id = profile.get("userId", "")
    try:
        chat, bound, _store = await repos.resolve_or_register_chat(
            line_user_id,
            display_name=profile.get("displayName", ""),
            picture_url=profile.get("pictureUrl", ""),
        )
    except d1.D1Error:
        return RedirectResponse(url="/login?error=d1_fail", status_code=302)
    if not bound:
        # 已在 chats 登記（caregiver_id 留空），但尚未綁定月嫂 → 無可顯示的檔案。
        return RedirectResponse(url="/login?error=unbound", status_code=302)
    cid = chat["caregiver_id"]
    row = await repos.get_caregiver_row(cid)
    sess = {
        "caregiver_id": cid,
        "line_user_id": line_user_id,
        "name": (row or {}).get("姓名") or profile.get("displayName") or "",
        "picture_url": profile.get("pictureUrl") or chat.get("picture_url") or "",
        "line_nickname": profile.get("displayName") or chat.get("line_nickname") or "",
    }
    redirect = RedirectResponse(url="/app", status_code=302)
    _set_session(redirect, sess)
    return redirect


# ---------- 測試登入（開發用，切 live 自動停用）----------

class TestLoginIn(BaseModel):
    line_user_id: str = ""
    display_name: str = ""
    picture_url: str = ""
    caregiver_id: str = ""


@app.post("/auth/test-login")
async def test_login(body: TestLoginIn):
    """本機測試登入：走 mock 流程，用提供的測試資料建立 session 並回傳。

    規則：
    - 指定 caregiver_id → 直接以該月嫂登入。
    - 否則給 line_user_id → 走 resolve_or_register_chat（查 chats，綁定就登入、
      未綁定就登記一筆、caregiver_id 留空）。
    - 都沒有 → 退回 .env 的 MOCK_CAREGIVER_ID 以便快速測試。
    僅在 LINE_AUTH_MODE=mock 時啟用（切 live 會回 403）。
    """
    if settings.line_auth_mode != "mock":
        raise HTTPException(status_code=403, detail="test_login_disabled")
    chat: dict | None = None
    bound = False
    store = "d1"
    cid = body.caregiver_id.strip()
    line_user_id = body.line_user_id.strip()
    try:
        if not cid and line_user_id:
            chat, bound, store = await repos.resolve_or_register_chat(
                line_user_id, body.display_name, body.picture_url,
            )
            if bound and chat:
                cid = str(chat.get("caregiver_id") or "").strip()
        # 只有在「完全沒指定」時才退回預設 mock 月嫂；
        # 有提供 line_user_id 就以該帳號為準（未綁定則回 bound=False）。
        if not cid and not line_user_id:
            cid = settings.mock_caregiver_id.strip()
        if not cid:
            # 提供了 userId 但尚未綁定（已登記），或完全沒有可用對象。
            return JSONResponse({"ok": True, "bound": False,
                                 "line_user_id": line_user_id, "store": store})
        row = await repos.get_caregiver_row(cid)
    except d1.D1Error as e:
        raise HTTPException(status_code=503, detail=_d1_error_message(e))
    if not row:
        raise HTTPException(status_code=404, detail="caregiver_not_found")
    sess = {
        "caregiver_id": cid,
        "line_user_id": body.line_user_id or (chat or {}).get("id", ""),
        "name": row.get("姓名") or body.display_name or (chat or {}).get("name") or "",
        "picture_url": body.picture_url or (chat or {}).get("picture_url") or "",
        "line_nickname": body.display_name or (chat or {}).get("line_nickname") or "",
    }
    resp = JSONResponse({"ok": True, "bound": True, "caregiver_id": cid, "name": sess["name"]})
    _set_session(resp, sess)
    return resp


@app.post("/auth/logout")
async def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


# ---------- API ----------

@app.get("/api/me")
async def api_me(sess: dict = Depends(current_session)):
    return {
        "authenticated": True,
        "caregiver_id": sess["caregiver_id"],
        "name": sess.get("name", ""),
        "picture_url": sess.get("picture_url", ""),
        "line_nickname": sess.get("line_nickname", ""),
        "auth_mode": settings.line_auth_mode,
    }


@app.get("/api/profile")
async def api_profile(sess: dict = Depends(current_session)):
    eval_date = _dt.date.today()
    row, rec = await repos.build_rec(sess["caregiver_id"], eval_date)
    if row is None:
        raise HTTPException(status_code=404, detail="caregiver_not_found")
    platform = await repos.get_platform_cases(sess["caregiver_id"], str(row.get("姓名") or ""))
    tenure = repos.recognized_tenure(str(row.get("自訂接案日期") or ""), platform["text"])
    terminations = await repos.get_termination_records(sess["caregiver_id"])
    satisfaction = await repos.get_satisfaction_display(sess["caregiver_id"])
    fields = {c: (row.get(c) or "") for c in repos.PROFILE_FIELDS}
    certs = await repos.certs_for_board(sess["caregiver_id"], row)
    defs = apply_rule_amounts(load_defs(), await repos.get_rule_amount_rows())
    lexicon = load_certificate_lexicon()
    fill_status = hc.field_fill_status(row, rec, defs, lexicon)
    fill_status["平台上接案"] = "complete" if platform["text"] else "empty"
    fill_status["客戶滿意度"] = "complete" if satisfaction["text"] else "empty"
    fill_status["解約紀錄"] = "complete"
    cert_by_demand = hc.cert_status_by_demand(row, rec, defs, lexicon)
    readonly = {
        "caregiver_id": row.get("caregiver_id"),
        "月嫂級別": row.get("月嫂級別") or "",
        "會員期限": row.get("會員期限") or "",
        "盟學院會員": row.get("盟學院會員") or "",
        "update_datetime": row.get("update_datetime") or "",
        "平台上接案": platform["text"],
        "平台上接案筆數": platform["count"],
        "承認年資": tenure["text"],
        "承認年資說明": tenure["note"],
        "解約紀錄": terminations["text"],
        "解約紀錄筆數": terminations["count"],
        "解約原因": terminations["reasons"],
        "解約日期": terminations["dates"],
        "解約統計": terminations["summary"],
        "客戶滿意度": satisfaction["text"],
        "客戶滿意度分數": satisfaction["scores"],
        "客戶滿意度紀錄": satisfaction.get("reviews") or [],
        "客戶滿意度說明": satisfaction["note"],
        "解約紀錄說明": terminations["note"],
    }
    return {
        "fields": fields,
        "readonly": readonly,
        "eval_date": eval_date.isoformat(),
        "fill_status": fill_status,
        "cert_by_demand": cert_by_demand,
        "meta": {
            "editable": list(repos.EDITABLE_FIELDS),
            "pricing_sensitive": list(repos.PRICING_SENSITIVE_FIELDS),
            "readonly_note": "滿意度、解約率、平台上接案由系統與平台顧問維護，無法在此編輯。證書請上傳照片，文字由系統讀取。",
        },
        "certs": certs,
        "cert_board": await repos.cert_board_rows(),
        "notices": repos.list_notices("caregiver", sess["caregiver_id"]),
        "notice_unread": repos.unread_notice_count("caregiver", sess["caregiver_id"]),
        "service_contract": repos.get_service_contract(sess["caregiver_id"]),
        "gemini_ready": settings.gemini_ready,
    }


@app.put("/api/profile")
async def api_profile_update(request: Request, sess: dict = Depends(current_session)):
    body = await request.json()
    fields = body.get("fields") or {}
    if not isinstance(fields, dict):
        raise HTTPException(status_code=400, detail="fields_must_be_object")
    fields.pop("相關證照名稱", None)
    cid = sess["caregiver_id"]
    if "服務起始年" in fields:
        year = str(fields.get("服務起始年") or "").strip()
        pending = repos.get_service_contract(cid) or {}
        if pending.get("status") != "recognized" or str(pending.get("start_year") or "") != year:
            raise HTTPException(status_code=400, detail="請先上傳服務合約，並由系統讀出開始服務年份")
    try:
        upd = await repos.update_caregiver_fields(cid, fields)
        recomputed = await recompute.recompute_caregiver(cid)
    except d1.D1Error as e:
        raise HTTPException(status_code=503, detail=_d1_error_message(e))
    card = await _healthcard(cid, DEFAULT_DEMAND)
    quotes = await repos.get_quotes_for(cid)
    return {"ok": True, "updated": upd, "recomputed_at": recomputed.get("eval_date"), "healthcard": card,
            "quote": quotes, "role_amounts": await repos.get_role_card_amounts(cid),
            "history": await repos.get_value_history_all(cid)}


def _pad_ymd(year: str, month: str, day: str) -> str:
    return f"{int(year):04d}/{int(month):02d}/{int(day):02d}"


def parse_custom_dates(raw: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in _DATE_RANGE_RE.finditer(str(raw or "")):
        start = _pad_ymd(match.group(1), match.group(2), match.group(3))
        end = _pad_ymd(match.group(4), match.group(5), match.group(6))
        item = (start, end)
        if end >= start and item not in seen:
            seen.add(item)
            found.append(item)
    return found


def serialize_custom_dates(ranges: list[tuple[str, str]]) -> str:
    return "\n".join(f"({i:02d}) {start}~{end}" for i, (start, end) in enumerate(ranges, 1))


def merge_custom_dates(existing_raw: str, incoming_raw: str) -> tuple[str, list[tuple[str, str]]]:
    existing = parse_custom_dates(existing_raw)
    incoming = parse_custom_dates(incoming_raw)
    merged = list(existing)
    seen = set(existing)
    added: list[tuple[str, str]] = []
    for item in incoming:
        if item not in seen:
            seen.add(item)
            merged.append(item)
            added.append(item)
    return serialize_custom_dates(merged), added


async def _run_sync_script(script: Path, caregiver_name: str, missing_detail: str, timeout: int = 90) -> dict:
    """D1 儲存成功後，呼叫對應爬蟲更新目標網站。"""
    if not script.is_file():
        raise HTTPException(status_code=500, detail=missing_detail)
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(script),
        "--name",
        caregiver_name,
        cwd=str(_SCRIPTS_DIR),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        raise HTTPException(status_code=504, detail="資料已儲存，但更新網站逾時，請稍後再試。")
    out = (stdout or b"").decode("utf-8", errors="replace")
    err = (stderr or b"").decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise HTTPException(status_code=502, detail="資料已儲存，但還沒更新到網站，請稍後再試。")
    return {"ok": True, "output": out[-800:], "error": err[-400:]}


async def _run_start_year_sync(caregiver_name: str) -> dict:
    return await _run_sync_script(_START_YEAR_SYNC, caregiver_name, "找不到開始服務年份更新程式")


async def _run_custom_dates_sync(caregiver_name: str) -> dict:
    return await _run_sync_script(
        _CUSTOM_DATES_SYNC, caregiver_name, "找不到接案日期更新程式", timeout=120
    )


@app.post("/api/profile/start-year")
async def api_profile_start_year(request: Request, sess: dict = Depends(current_session)):
    """先把開始服務年份存進 D1，成功後再同步到 go.yesma.com.tw。"""
    body = await request.json()
    year = str((body or {}).get("year") or "").strip()
    if not year:
        raise HTTPException(status_code=400, detail="請先上傳服務合約，並由系統讀出開始服務年份")
    cid = sess["caregiver_id"]
    pending = repos.get_service_contract(cid) or {}
    if pending.get("status") != "recognized" or str(pending.get("start_year") or "") != year:
        raise HTTPException(status_code=400, detail="請先上傳服務合約，並由系統讀出開始服務年份")
    try:
        upd = await repos.update_caregiver_fields(cid, {"服務起始年": year})
        recomputed = await recompute.recompute_caregiver(cid)
    except d1.D1Error as e:
        raise HTTPException(status_code=503, detail=_d1_error_message(e))
    row = await repos.get_caregiver_row(cid)
    name = str((row or {}).get("姓名") or sess.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="資料已儲存，但找不到姓名，無法更新網站。")
    sync = await _run_start_year_sync(name)
    card = await _healthcard(cid, DEFAULT_DEMAND)
    quotes = await repos.get_quotes_for(cid)
    return {
        "ok": True,
        "updated": upd,
        "recomputed_at": recomputed.get("eval_date"),
        "healthcard": card,
        "quote": quotes,
        "role_amounts": await repos.get_role_card_amounts(cid),
        "history": await repos.get_value_history_all(cid),
        "site_sync": {"ok": True, "year": year, "name": name, "log": sync.get("output") or ""},
    }


@app.post("/api/profile/custom-dates")
async def api_profile_custom_dates(request: Request, sess: dict = Depends(current_session)):
    """先把自訂接案日期存進 D1（只新增沒有的），成功後再同步到 go.yesma.com.tw。"""
    body = await request.json()
    incoming = str((body or {}).get("dates") or "").strip()
    cid = sess["caregiver_id"]
    row = await repos.get_caregiver_row(cid)
    if row is None:
        raise HTTPException(status_code=404, detail="caregiver_not_found")
    merged, added = merge_custom_dates(str(row.get("自訂接案日期") or ""), incoming)
    try:
        upd = await repos.update_caregiver_fields(cid, {"自訂接案日期": merged})
        recomputed = await recompute.recompute_caregiver(cid)
    except d1.D1Error as e:
        raise HTTPException(status_code=503, detail=_d1_error_message(e))
    name = str(row.get("姓名") or sess.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="資料已儲存，但找不到姓名，無法更新網站。")
    sync = await _run_custom_dates_sync(name)
    card = await _healthcard(cid, DEFAULT_DEMAND)
    quotes = await repos.get_quotes_for(cid)
    return {
        "ok": True,
        "updated": upd,
        "added": [f"{start}~{end}" for start, end in added],
        "dates": merged,
        "recomputed_at": recomputed.get("eval_date"),
        "healthcard": card,
        "quote": quotes,
        "role_amounts": await repos.get_role_card_amounts(cid),
        "history": await repos.get_value_history_all(cid),
        "site_sync": {"ok": True, "name": name, "log": sync.get("output") or ""},
    }


@app.post("/api/profile/role-levels")
async def api_profile_role_levels(request: Request, sess: dict = Depends(current_session)):
    """把四個角色級別存進 D1。網站級別欄位唯讀，不同步到 go.yesma.com.tw。"""
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="資料格式不正確")
    roles = body.get("roles")
    if not isinstance(roles, dict):
        raise HTTPException(status_code=400, detail="角色資料格式不正確")
    cid = sess["caregiver_id"]
    try:
        upd = await repos.update_card_identity(cid, roles, False)
        recomputed = await recompute.recompute_caregiver(cid)
    except ValueError:
        raise HTTPException(status_code=400, detail="角色等級不正確")
    except d1.D1Error as e:
        raise HTTPException(status_code=503, detail=_d1_error_message(e))
    card = await _healthcard(cid, DEFAULT_DEMAND)
    quotes = await repos.get_quotes_for(cid)
    return {
        "ok": True,
        "updated": upd.get("updated") or [],
        "recomputed_at": recomputed.get("eval_date"),
        "healthcard": card,
        "quote": quotes,
        "role_amounts": await repos.get_role_card_amounts(cid),
        "history": await repos.get_value_history_all(cid),
    }


async def _quote_payload(caregiver_id: str) -> dict:
    quotes = await repos.get_quotes_for(caregiver_id)
    return {
        "quotes": quotes,
        "role_amounts": await repos.get_role_card_amounts(caregiver_id),
        "history": await repos.get_value_history_all(caregiver_id),
    }


@app.get("/api/quote")
async def api_quote(sess: dict = Depends(current_session)):
    return await _quote_payload(sess["caregiver_id"])


@app.get("/api/value-history")
async def api_value_history(demand: str = DEFAULT_DEMAND, sess: dict = Depends(current_session)):
    return {
        "demand": demand,
        "history": await repos.get_value_history_months(sess["caregiver_id"], demand),
    }


@app.post("/api/recompute")
async def api_recompute(sess: dict = Depends(current_session)):
    try:
        res = await recompute.recompute_caregiver(sess["caregiver_id"])
    except d1.D1Error as e:
        raise HTTPException(status_code=503, detail=_d1_error_message(e))
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=res.get("error"))
    quotes = await repos.get_quotes_for(sess["caregiver_id"])
    return {
        "ok": True,
        "recomputed_at": res["eval_date"],
        "quotes": quotes,
        "history": await repos.get_value_history_all(sess["caregiver_id"]),
    }


@app.get("/api/healthcard")
async def api_healthcard(demand: str = DEFAULT_DEMAND, sess: dict = Depends(current_session)):
    card = await _healthcard(sess["caregiver_id"], demand)
    if card is None:
        raise HTTPException(status_code=404, detail="caregiver_not_found")
    return card


@app.put("/api/card-identity")
async def api_card_identity(request: Request, sess: dict = Depends(current_session)):
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="資料格式不正確")
    roles = body.get("roles")
    if roles is not None and not isinstance(roles, dict):
        raise HTTPException(status_code=400, detail="角色資料格式不正確")
    join_member = bool(body.get("join_member"))
    try:
        upd = await repos.update_card_identity(sess["caregiver_id"], roles, join_member)
    except ValueError:
        raise HTTPException(status_code=400, detail="角色等級不正確")
    except d1.D1Error as e:
        raise HTTPException(status_code=503, detail=_d1_error_message(e))
    card = await _healthcard(sess["caregiver_id"], DEFAULT_DEMAND)
    return {"ok": True, "updated": upd.get("updated") or [], "healthcard": card}


async def _healthcard(caregiver_id: str, demand: str) -> dict | None:
    eval_date = _dt.date.today()
    row, rec = await repos.build_rec(caregiver_id, eval_date)
    if row is None:
        return None
    defs = apply_rule_amounts(load_defs(), await repos.get_rule_amount_rows())
    lexicon = load_certificate_lexicon()
    card = hc.build_healthcard(row, rec, demand, defs, lexicon, eval_date)
    listed = await repos.member_listed_by_phone(str(row.get("手機") or ""))
    card["header"]["member_listed"] = listed
    card["header"]["member_badge"] = "會員" if listed else "非會員"
    card["header"]["photo_url"] = _photo_url(caregiver_id)
    quotes = await repos.get_quotes_for(caregiver_id)
    card["quote"] = next(
        (q for q in quotes if q["demand"] == demand and q["scope"] == DEFAULT_SCOPE),
        next((q for q in quotes if q["demand"] == demand), None),
    )
    return card


# ---------- 大頭照（本機檔，左側圓形頭像）----------

_PHOTO_DIR = FRONTEND_DIR / "uploads"
_PHOTO_TYPES = {
    b"\xff\xd8\xff": ".jpg",
    b"\x89PNG": ".png",
    b"GIF8": ".gif",
    b"RIFF": ".webp",
}
_MAX_PHOTO = 4 * 1024 * 1024


def _photo_stem(caregiver_id: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]", "", caregiver_id or "")
    if not stem:
        raise HTTPException(status_code=400, detail="bad_caregiver_id")
    return stem


def _photo_url(caregiver_id: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]", "", caregiver_id or "")
    if not stem or not _PHOTO_DIR.is_dir():
        return ""
    for path in _PHOTO_DIR.glob(f"{stem}.*"):
        return f"/static/uploads/{path.name}"
    return ""


@app.post("/api/photo")
async def api_photo(file: UploadFile = File(...), sess: dict = Depends(current_session)):
    data = await file.read()
    if not data or len(data) > _MAX_PHOTO:
        raise HTTPException(status_code=413, detail="照片需小於 4MB")
    ext = next((e for magic, e in _PHOTO_TYPES.items() if data.startswith(magic)), "")
    if ext == ".webp" and data[8:12] != b"WEBP":
        ext = ""
    if not ext:
        raise HTTPException(status_code=400, detail="請上傳 JPG、PNG、GIF 或 WebP 圖片")
    stem = _photo_stem(sess["caregiver_id"])
    _PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    for old in _PHOTO_DIR.glob(f"{stem}.*"):
        old.unlink()
    (_PHOTO_DIR / f"{stem}{ext}").write_bytes(data)
    return {"ok": True, "photo_url": f"/static/uploads/{stem}{ext}"}


@app.delete("/api/photo")
async def api_photo_delete(sess: dict = Depends(current_session)):
    stem = _photo_stem(sess["caregiver_id"])
    if _PHOTO_DIR.is_dir():
        for old in _PHOTO_DIR.glob(f"{stem}.*"):
            old.unlink()
    return {"ok": True, "photo_url": ""}


_CERT_DIR = FRONTEND_DIR / "uploads" / "certs"
_MAX_CERT = 8 * 1024 * 1024


async def _cert_payload(caregiver_id: str) -> dict:
    return {
        "certs": await repos.certs_for_board(caregiver_id),
        "cert_board": await repos.cert_board_rows(),
        "notices": repos.list_notices("caregiver", caregiver_id),
        "notice_unread": repos.unread_notice_count("caregiver", caregiver_id),
    }


def _cert_file_kind(data: bytes) -> tuple[str, str]:
    if data.startswith(b"%PDF"):
        return ".pdf", "application/pdf"
    ext = next((e for magic, e in _PHOTO_TYPES.items() if data.startswith(magic)), "")
    if ext == ".webp" and data[8:12] != b"WEBP":
        ext = ""
    mime = {
        ".jpg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
    }.get(ext, "")
    return ext, mime


def _empty_cert_fields() -> dict[str, str]:
    return {
        "受證人": "",
        "發證單位": "",
        "主名稱": "",
        "級別": "",
        "主名稱與級別": "",
        "專業領域": "",
        "發證日期": "",
        "ocr_text": "",
    }


async def _read_cert_fields(dest: Path, data: bytes, mime: str, caregiver_name: str) -> dict[str, str]:
    try:
        return await cert_gemini.extract_cert_fields(data, mime, caregiver_name)
    except contract_gemini.GeminiPending:
        pass
    except contract_gemini.GeminiError:
        if mime == "application/pdf":
            return _empty_cert_fields()
    if mime == "application/pdf":
        return _empty_cert_fields()
    try:
        ocr_text = cert_ocr.ocr_image(dest)
        return cert_ocr.extract_cert_fields(ocr_text, caregiver_name)
    except Exception:
        return _empty_cert_fields()


@app.get("/api/certs")
async def api_certs(sess: dict = Depends(current_session)):
    return await _cert_payload(sess["caregiver_id"])


@app.post("/api/certs")
async def api_cert_upload(file: UploadFile = File(...), sess: dict = Depends(current_session)):
    data = await file.read()
    if not data or len(data) > _MAX_CERT:
        raise HTTPException(status_code=413, detail="證書檔需小於 8MB")
    ext, mime = _cert_file_kind(data)
    if not ext:
        raise HTTPException(status_code=400, detail="請上傳圖片或 PDF")
    cid = sess["caregiver_id"]
    row = await repos.get_caregiver_row(cid)
    if row is None:
        raise HTTPException(status_code=404, detail="caregiver_not_found")
    photo_id = uuid.uuid4().hex[:16]
    filename = f"{_photo_stem(cid)}/{photo_id}{ext}"
    dest = _CERT_DIR / filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    try:
        extracted = await cert_workers_ai.extract_certs(data, mime, str(row.get("姓名") or ""))
    except cert_workers_ai.CertReadError as e:
        if dest.is_file():
            dest.unlink()
        raise HTTPException(status_code=400, detail=str(e))
    saved_ids: list[str] = []
    lines: list[str] = []
    original_name = str(file.filename or "").strip()
    for index, fields in enumerate(extracted):
        current_id = photo_id if index == 0 else uuid.uuid4().hex[:16]
        fields["original_name"] = original_name
        fields["mime"] = mime
        if not fields.get("類別"):
            fields["類別"] = cert_classify.classify_cert(
                fields.get("主名稱") or "",
                fields.get("級別") or "",
                fields.get("專業領域") or "",
                fields.get("ocr_text") or "",
                fields.get("發證單位") or "",
            )
        repos.save_cert_photo(cid, current_id, filename, fields)
        saved_ids.append(current_id)
        line = str(fields.get("格式字串") or "").strip() or cert_workers_ai.format_cert_line(fields)
        lines.append(line)
    try:
        cert_text = await repos.append_cert_summary(cid, lines)
    except d1.D1Error as e:
        raise HTTPException(status_code=503, detail=_d1_error_message(e))
    payload = await _cert_payload(cid)
    first = extracted[0]
    return {
        "ok": True,
        "cert": next((item for item in payload["certs"] if item["id"] == photo_id), None),
        **payload,
        "complete": cert_ocr.fields_complete(first),
        "extracted": lines,
        "cert_summary": cert_text,
    }


@app.delete("/api/certs/{photo_id}")
async def api_cert_delete(photo_id: str, sess: dict = Depends(current_session)):
    cid = sess["caregiver_id"]
    row = repos.delete_cert_photo(cid, photo_id)
    if not row:
        raise HTTPException(status_code=404, detail="找不到這張證書照片")
    filename = str(row.get("filename") or "").replace("\\", "/")
    path = (_CERT_DIR / filename).resolve()
    still_used = any(
        str(item.get("filename") or "").replace("\\", "/") == filename
        for item in repos.list_cert_photos(cid)
    )
    if (not still_used) and path.is_file() and _CERT_DIR.resolve() in path.parents:
        path.unlink()
    payload = await _cert_payload(cid)
    return {
        "ok": True,
        **payload,
    }


class AppealMove(BaseModel):
    category: str = ""


@app.post("/api/certs/{photo_id}/appeal")
async def api_cert_appeal(photo_id: str, sess: dict = Depends(current_session)):
    cid = sess["caregiver_id"]
    result = repos.create_cert_appeal(cid, photo_id)
    if not result:
        raise HTTPException(status_code=404, detail="找不到這張證書")
    return {"ok": True, "appeal": result, **(await _cert_payload(cid))}


@app.get("/api/notices")
async def api_notices(sess: dict = Depends(current_session)):
    cid = sess["caregiver_id"]
    return {
        "notices": repos.list_notices("caregiver", cid),
        "notice_unread": repos.unread_notice_count("caregiver", cid),
    }


@app.post("/api/notices/read")
async def api_notices_read(sess: dict = Depends(current_session)):
    cid = sess["caregiver_id"]
    repos.mark_notices_read("caregiver", cid)
    return {
        "ok": True,
        "notices": repos.list_notices("caregiver", cid),
        "notice_unread": 0,
    }


@app.get("/api/manage/appeals")
async def api_manage_appeals(sess: dict = Depends(current_session)):
    items = []
    for row in repos.list_pending_appeals():
        name = ""
        try:
            person = await repos.get_caregiver_row(str(row.get("caregiver_id") or ""))
            name = str((person or {}).get("姓名") or "")
        except d1.D1Error:
            name = ""
        items.append({**row, "name": name})
    return {
        "appeals": items,
        "cert_board": await repos.cert_board_rows(),
        "notices": repos.list_notices("manager"),
        "notice_unread": repos.unread_notice_count("manager"),
    }


@app.post("/api/manage/appeals/{appeal_id}")
async def api_manage_move(appeal_id: str, body: AppealMove, sess: dict = Depends(current_session)):
    result = repos.resolve_cert_appeal(appeal_id, str(body.category or "").strip())
    if not result:
        raise HTTPException(status_code=400, detail="請選正確的類別後再改")
    cid = str((result.get("cert") or {}).get("id") and "")
    return {"ok": True, **result, "appeals": repos.list_pending_appeals()}


_CONTRACT_DIR = FRONTEND_DIR / "uploads" / "contracts"
_MAX_CONTRACT = 8 * 1024 * 1024
_CONTRACT_TYPES = {
    **_PHOTO_TYPES,
    b"%PDF": ".pdf",
}
_CONTRACT_MIME = {
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}


def _contract_ext(data: bytes) -> str:
    ext = next((e for magic, e in _CONTRACT_TYPES.items() if data.startswith(magic)), "")
    if ext == ".webp" and data[8:12] != b"WEBP":
        return ""
    return ext


@app.get("/api/service-contract")
async def api_service_contract(sess: dict = Depends(current_session)):
    return {
        "ok": True,
        "contract": repos.get_service_contract(sess["caregiver_id"]),
        "gemini_ready": settings.gemini_ready,
    }


@app.post("/api/service-contract")
async def api_service_contract_upload(file: UploadFile = File(...), sess: dict = Depends(current_session)):
    data = await file.read()
    if not data or len(data) > _MAX_CONTRACT:
        raise HTTPException(status_code=413, detail="合約檔需小於 8MB")
    ext = _contract_ext(data)
    if not ext:
        raise HTTPException(status_code=400, detail="請上傳圖片或 PDF 合約")
    cid = sess["caregiver_id"]
    row = await repos.get_caregiver_row(cid)
    if row is None:
        raise HTTPException(status_code=404, detail="caregiver_not_found")
    filename = f"{_photo_stem(cid)}{ext}"
    dest = _CONTRACT_DIR / filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    for old in dest.parent.glob(f"{_photo_stem(cid)}.*"):
        if old.resolve() != dest.resolve():
            old.unlink(missing_ok=True)
    dest.write_bytes(data)
    original_name = Path(str(file.filename or "")).name.strip()
    mime = _CONTRACT_MIME[ext]
    recognized = {"start_year": "", "start_date": "", "raw": ""}
    status = "pending_key"
    detail = ""
    try:
        recognized = await contract_gemini.extract_start_year(data, mime)
        status = "recognized"
    except contract_gemini.GeminiPending as exc:
        detail = str(exc)
        status = "pending_key"
    except contract_gemini.GeminiError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc))
    repos.save_service_contract(cid, {
        "filename": filename,
        "mime": mime,
        "start_year": recognized.get("start_year") or "",
        "start_date": recognized.get("start_date") or "",
        "status": status,
        "gemini_raw": recognized.get("raw") or "",
        "original_name": original_name,
    })
    payload = {
        "ok": True,
        "contract": repos.get_service_contract(cid),
        "gemini_ready": settings.gemini_ready,
        "start_year": recognized.get("start_year") or "",
        "start_date": recognized.get("start_date") or "",
        "status": status,
    }
    if detail:
        payload["detail"] = detail
    return payload


@app.delete("/api/service-contract")
async def api_service_contract_delete(sess: dict = Depends(current_session)):
    cid = sess["caregiver_id"]
    stem = _photo_stem(cid)
    if _CONTRACT_DIR.is_dir():
        for old in _CONTRACT_DIR.glob(f"{stem}.*"):
            old.unlink(missing_ok=True)
    repos.delete_service_contract(cid)
    return {"ok": True, "contract": None}


# ---------- 靜態前端 ----------

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/favicon.png")
@app.get("/favicon.ico")
async def favicon():
    icon = FRONTEND_DIR / "favicon.png"
    if icon.exists():
        return FileResponse(str(icon), media_type="image/png")
    return JSONResponse({"error": "favicon_missing"}, status_code=404)


@app.get("/health")
async def health():
    return {"ok": True, "d1_ready": settings.d1_ready, "auth_mode": settings.line_auth_mode}


@app.get("/manage")
@app.get("/manage.html")
async def manage_page():
    page = FRONTEND_DIR / "manage.html"
    if page.exists():
        return FileResponse(str(page))
    return JSONResponse({"error": "manage_missing"}, status_code=404)


_APP_PATHS = {"app", "app.html", "dashboard", "dashboard.html"}


@app.get("/{path:path}")
async def spa(path: str):
    # 主應用頁（健檢卡/報表/儲存列）
    if path.strip("/") in _APP_PATHS:
        app_page = FRONTEND_DIR / "app.html"
        if app_page.exists():
            return FileResponse(str(app_page))
    # 其餘一律回登入頁
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return FileResponse(str(index))
    return JSONResponse({"error": "frontend_not_built"}, status_code=404)
