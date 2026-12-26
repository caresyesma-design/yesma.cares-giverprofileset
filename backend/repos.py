"""資料層：D1 cares（月嫂資料／滿意度調查表／quote_）與 LineBot_prod（chats）。"""
from __future__ import annotations

import datetime as _dt
import json

import d1

# 月嫂資料中「可由使用者編輯」的欄位白名單。
# 刻意排除：caregiver_id、_key、月嫂級別、會員期限、級別等營運/會籍欄，以及
# 滿意度（另表、系統反算）與解約（合約記錄、顧問維護）— 兩者唯讀、不在本表。
EDITABLE_FIELDS = (
    "姓名", "手機", "生日", "連絡電話", "LINEID", "Email", "居住地址",
    "服務起始年", "是否有保母證", "是否有良民證", "受訓單位名稱",
    "自訂接案日期", "可4小時", "可9小時", "可24小時", "備註",
)
PROFILE_FIELDS = EDITABLE_FIELDS + ("相關證照名稱",)

# 會影響報價的可編輯欄位（前端會標示「改這裡會影響報價」）
PRICING_SENSITIVE_FIELDS = ("服務起始年", "客服接案日期", "是否有保母證", "受訓單位名稱", "相關證照名稱")


# ---------- LINE 綁定（chats）----------

_CHAT_SELECT = (
    "SELECT id, line_nickname, name, custom_name, caregiver_id, picture_url, category, "
    "caregiver_level, caregiver_regions FROM chats WHERE id=? LIMIT 1"
)

# 新增一筆 chats（只寫已知欄位，caregiver_id 留空）。
# 若該 id 已存在則只補 LINE 側欄位，絕不覆蓋既有 caregiver_id。
_CHAT_UPSERT = (
    "INSERT INTO chats (id, line_nickname, name, picture_url, category) "
    "VALUES (?,?,?,?,'') "
    "ON CONFLICT(id) DO UPDATE SET "
    "line_nickname=excluded.line_nickname, "
    "name=CASE WHEN excluded.name<>'' THEN excluded.name ELSE chats.name END, "
    "picture_url=excluded.picture_url"
)


def _is_bound(chat: dict | None) -> bool:
    return bool(chat and str(chat.get("caregiver_id") or "").strip())


async def resolve_by_line_user(line_user_id: str) -> dict | None:
    rows = await d1.linebot_query(_CHAT_SELECT, [line_user_id])
    return rows[0] if rows else None


async def resolve_or_register_chat(
    line_user_id: str, display_name: str = "", picture_url: str = ""
) -> tuple[dict | None, bool, str]:
    """LINE 登入用：查 chats；查得到且 caregiver_id 有值→直接登入；
    查不到或 caregiver_id 為空→在 chats 新增一筆（caregiver_id 留空）。
    D1 為主、D1 不可用時退本地 SQLite，兩邊規則一致。

    回傳 (chat_row, bound, store)；store ∈ {'d1','local'}。
    """
    name = (display_name or "").strip()
    up = [line_user_id, display_name or "", name, picture_url or ""]

    # 1) D1 優先（讀→必要時寫→再讀回）
    try:
        rows = await d1.linebot_query_d1(_CHAT_SELECT, [line_user_id])
        chat = rows[0] if rows else None
        if _is_bound(chat):
            return chat, True, "d1"
        await d1.linebot_execute_d1(_CHAT_UPSERT, up)
        rows = await d1.linebot_query_d1(_CHAT_SELECT, [line_user_id])
        return (rows[0] if rows else None), False, "d1"
    except d1.D1Error:
        pass

    # 2) 本地 SQLite 備援（相同規則）
    rows = d1.local_linebot_query(_CHAT_SELECT, [line_user_id])
    chat = rows[0] if rows else None
    if _is_bound(chat):
        return chat, True, "local"
    d1.local_linebot_execute(_CHAT_UPSERT, up)
    rows = d1.local_linebot_query(_CHAT_SELECT, [line_user_id])
    return (rows[0] if rows else None), False, "local"


async def any_bound_chat() -> dict | None:
    """mock 用：隨便找一個已綁定 caregiver_id 的 chats（方便本機測試）。"""
    rows = await d1.linebot_query(
        "SELECT id, line_nickname, name, custom_name, caregiver_id, picture_url "
        "FROM chats WHERE caregiver_id IS NOT NULL AND caregiver_id<>'' LIMIT 1"
    )
    return rows[0] if rows else None


# ---------- 月嫂資料 ----------

async def get_caregiver_row(caregiver_id: str) -> dict | None:
    rows = await d1.cares_query(
        'SELECT * FROM "月嫂資料" WHERE caregiver_id=? LIMIT 1', [caregiver_id]
    )
    return rows[0] if rows else None


async def get_platform_cases(caregiver_id: str, caregiver_name: str = "") -> dict:
    """平台上接案：讀月嫂資料的客服接案日期，使用者不可改。"""
    from cares_quote import parse_case_intervals

    row = await get_caregiver_row(caregiver_id)
    text = str((row or {}).get("客服接案日期") or "").strip()
    intervals = parse_case_intervals(text) if text else []
    return {
        "count": len(intervals),
        "text": text,
        "intervals": [f"{a:%Y/%m/%d}~{b:%Y/%m/%d}" for a, b in intervals],
    }


def _format_tenure_years(years: float) -> str:
    if years == int(years):
        return f"{int(years)}年"
    return f"{years:g}年"


def recognized_tenure(off_text: str, on_text: str) -> dict:
    """承認年資：平台外接案與平台上接案的日期聯集，依西元年累計。"""
    from cares_quote import parse_case_intervals

    days: set[_dt.date] = set()
    for text in (off_text, on_text):
        for start, end in parse_case_intervals(text):
            day = start
            while day <= end:
                days.add(day)
                day += _dt.timedelta(days=1)
    by_year: dict[int, int] = {}
    for day in days:
        by_year[day.year] = by_year.get(day.year, 0) + 1
    total = 0.0
    detail = []
    for year in sorted(by_year):
        count = by_year[year]
        credit = 1.0 if count > 180 else (0.5 if count >= 30 else 0.0)
        total += credit
        detail.append({"year": year, "days": count, "credit": credit})
    return {
        "years": total,
        "text": _format_tenure_years(total),
        "note": "資料來源由{平台外接案, 平台上接案}統計",
        "detail": detail,
    }


async def get_termination_records(caregiver_id: str) -> dict:
    """解約紀錄：讀合約記錄，用 caregiver_id 對應，使用者不可改。"""
    rows = await d1.cares_query(
        'SELECT "合約ID", "合約狀態", "預定日期", "備註" FROM "合約記錄" '
        'WHERE caregiver_id=? AND "合約狀態" LIKE ? '
        'ORDER BY "預定日期" ASC, "合約ID" ASC',
        [caregiver_id, "%解約%"],
    )
    reasons = []
    dates = []
    for row in rows:
        reason = str(row.get("備註") or "").strip() or str(row.get("合約狀態") or "").strip() or "已解約"
        date = str(row.get("預定日期") or "").strip()
        reasons.append(reason)
        dates.append(date)
    count = len(reasons)
    summary = f"{count}筆 | {'、'.join(date for date in dates if date)}" if count else ""
    text = "\n".join([*reasons, summary] if count else [])
    span = _date_span(dates)
    note = "來源：合約記錄；時間範圍：全部已解約合約"
    if span:
        note += f"（{span}）"
    return {
        "count": count,
        "text": text,
        "reasons": reasons,
        "dates": dates,
        "summary": summary,
        "note": note,
    }


def _date_span(dates: list[str]) -> str:
    starts = []
    ends = []
    for text in dates:
        parts = [part.strip() for part in str(text or "").split("~") if part.strip()]
        if not parts:
            continue
        starts.append(parts[0])
        ends.append(parts[-1])
    if not starts:
        return ""
    return f"{min(starts)}～{max(ends)}"


async def count_name(name: str) -> int:
    if not name:
        return 0
    rows = await d1.cares_query('SELECT COUNT(*) n FROM "月嫂資料" WHERE "姓名"=?', [name])
    return int(rows[0]["n"]) if rows else 0


def format_score(value: float) -> str:
    rounded = round(float(value) + 1e-12, 2)
    return str(int(rounded)) if float(rounded).is_integer() else str(rounded)


async def get_satisfaction_display(name: str, eval_date: _dt.date) -> dict:
    """畫面用：近2年滿意度平均分數。"""
    note = "來源：滿意度調查表；時間範圍：近2年"
    empty = {"scores": [], "text": "", "note": note}
    if not name or await count_name(name) != 1:
        return empty
    rows = await d1.cares_query(
        'SELECT "填卷日期" d, "滿意度總分" s FROM "滿意度調查表" '
        'WHERE "月嫂姓名"=? ORDER BY "填卷日期" ASC',
        [name],
    )
    cutoff = eval_date.replace(year=eval_date.year - 2)
    scores: list[float] = []
    dates: list[str] = []
    for row in rows:
        try:
            day = _dt.datetime.strptime(str(row["d"]), "%Y/%m/%d").date()
            score = float(row["s"])
        except (ValueError, TypeError):
            continue
        if day >= cutoff:
            scores.append(score)
            dates.append(f"{day:%Y/%m/%d}")
    if not scores:
        return empty
    avg = sum(scores) / len(scores)
    span = f"{min(dates)}～{max(dates)}" if dates else ""
    if span:
        note += f"（{span}）"
    return {"scores": scores, "text": format_score(avg), "note": note}


async def get_satisfaction_scores(name: str, eval_date: _dt.date) -> list[float]:
    """近2年滿意度總分。姓名對到多位月嫂時無法辨識 → 回空（比照既有系統）。"""
    if not name or await count_name(name) != 1:
        return []
    rows = await d1.cares_query(
        'SELECT "填卷日期" d, "滿意度總分" s FROM "滿意度調查表" WHERE "月嫂姓名"=?', [name]
    )
    cutoff = eval_date.replace(year=eval_date.year - 2)
    out: list[float] = []
    for r in rows:
        try:
            d = _dt.datetime.strptime(str(r["d"]), "%Y/%m/%d").date()
            s = float(r["s"])
        except (ValueError, TypeError):
            continue
        if d >= cutoff:
            out.append(s)
    return out


async def build_rec(caregiver_id: str, eval_date: _dt.date) -> tuple[dict | None, dict]:
    """回傳 (月嫂資料原始列, compute 用 rec)。"""
    row = await get_caregiver_row(caregiver_id)
    if row is None:
        return None, {}
    name = str(row.get("姓名") or "").strip()
    rec = {
        "start_year": row.get("服務起始年", ""),
        "cert_names": row.get("相關證照名稱", ""),
        "training_units": row.get("受訓單位名稱", ""),
        "nanny_cert": row.get("是否有保母證", ""),
        "remarks": row.get("備註", ""),
        "cs_case_date": row.get("客服接案日期", ""),
        "satisfaction": await get_satisfaction_scores(name, eval_date),
        "termination_attribution": None,  # 合約記錄無標準「服務者緣故」歸因欄
    }
    return row, rec


CARD_ROLE_FIELDS = {
    "月嫂": ("月嫂級別", "級別"),
    "保母": ("保母級別", "托育居家級別"),
    "育嬰師": ("育嬰師級別",),
    "幼兒管家": ("幼兒管家級別",),
}
CARD_LEVELS = ("", "有", "認證級", "專業級", "金牌級", "皇鑽級")
_CARD_ROLE_READY = False


async def ensure_card_role_columns() -> None:
    """月嫂資料若缺少角色欄，就補上，避免儲存角色時寫入不存在的欄位。"""
    global _CARD_ROLE_READY
    if _CARD_ROLE_READY:
        return
    cols = await d1.cares_query('PRAGMA table_info("月嫂資料")')
    names = {str(c.get("name") or "") for c in cols}
    needed = []
    for fields in CARD_ROLE_FIELDS.values():
        needed.extend(fields)
    for col in needed:
        if col not in names:
            await d1.cares_execute(f'ALTER TABLE "月嫂資料" ADD COLUMN "{col}" TEXT')
    _CARD_ROLE_READY = True


async def update_card_identity(caregiver_id: str, roles: dict | None = None, join_member: bool = False) -> dict:
    """更新健檢卡上的角色等級與加入會員。角色等級不進報價白名單。"""
    await ensure_card_role_columns()
    updates: dict[str, str] = {}
    if roles:
        for role, fields in CARD_ROLE_FIELDS.items():
            if role not in roles:
                continue
            level = str(roles.get(role) or "").strip()
            if level not in CARD_LEVELS:
                raise ValueError("bad_role_level")
            updates[fields[0]] = level
            if not level:
                for extra in fields[1:]:
                    updates[extra] = ""
    if join_member:
        updates["盟學院會員"] = "是"
    if not updates:
        return {"updated": []}
    cols = list(updates.keys())
    set_sql = ", ".join(f'"{c}"=?' for c in cols) + ', "update_datetime"=?'
    params = [updates[c] for c in cols]
    params.append(_dt.datetime.now().isoformat(timespec="seconds"))
    params.append(caregiver_id)
    await d1.cares_execute(
        f'UPDATE "月嫂資料" SET {set_sql} WHERE caregiver_id=?', params
    )
    return {"updated": cols}


async def update_caregiver_fields(caregiver_id: str, fields: dict) -> dict:
    """只更新白名單欄位；回傳 {updated: [...], ignored: [...]}。"""
    updates = {k: ("" if v is None else str(v)) for k, v in fields.items() if k in EDITABLE_FIELDS}
    ignored = [k for k in fields if k not in EDITABLE_FIELDS]
    if not updates:
        return {"updated": [], "ignored": ignored}
    cols = list(updates.keys())
    set_sql = ", ".join(f'"{c}"=?' for c in cols) + ', "update_datetime"=?'
    params = [updates[c] for c in cols]
    params.append(_dt.datetime.now().isoformat(timespec="seconds"))
    params.append(caregiver_id)
    await d1.cares_execute(
        f'UPDATE "月嫂資料" SET {set_sql} WHERE caregiver_id=?', params
    )
    return {"updated": cols, "ignored": ignored}


# ---------- quote_ 規則金額 / 勾選 ----------

async def get_rule_amount_rows() -> list[dict]:
    return await d1.cares_query(
        "SELECT demand, section, item, scope, condition, amount FROM quote_personal_rule_amounts"
    )


async def get_metric_toggles() -> dict:
    rows = await d1.cares_query(
        "SELECT demand, section, item, included FROM quote_personal_metric_toggles"
    )
    return {(r["demand"], r["section"], r["item"]): bool(int(r["included"])) for r in rows}


async def get_demand_toggles() -> dict:
    rows = await d1.cares_query(
        "SELECT demand, enabled FROM quote_personal_demand_toggles"
    )
    return {r["demand"]: bool(int(r["enabled"])) for r in rows}


# ---------- quote_caregiver_personal ----------

async def get_quotes_for(caregiver_id: str) -> list[dict]:
    rows = await d1.cares_query(
        "SELECT caregiver_id, demand, scope, caregiver_name, net, missing_json, detail_json, computed_at "
        "FROM quote_caregiver_personal WHERE caregiver_id=?",
        [caregiver_id],
    )
    for r in rows:
        r["missing"] = json.loads(r.pop("missing_json") or "[]")
        r["entries"] = json.loads(r.pop("detail_json") or "[]")
    return rows


async def save_quote(caregiver_id: str, demand: str, scope: str, result: dict, name: str = "") -> None:
    await d1.cares_execute(
        "INSERT INTO quote_caregiver_personal"
        "(caregiver_id, demand, scope, caregiver_name, net, missing_json, detail_json, computed_at) "
        "VALUES (?,?,?,?,?,?,?,?) "
        "ON CONFLICT(caregiver_id, demand, scope) DO UPDATE SET "
        "caregiver_name=excluded.caregiver_name, net=excluded.net, "
        "missing_json=excluded.missing_json, detail_json=excluded.detail_json, "
        "computed_at=excluded.computed_at",
        [
            caregiver_id, demand, scope, name, int(result["net"]),
            json.dumps(result["missing"], ensure_ascii=False),
            json.dumps(result["entries"], ensure_ascii=False),
            _dt.datetime.now().isoformat(timespec="seconds"),
        ],
    )


# ---------- 個人加值每日歷史（本機 SQLite，之後可同步 D1）----------

def save_value_history(caregiver_id: str, demand: str, scope: str, net: int,
                       recorded_at: _dt.datetime | None = None) -> None:
    """寫入當天最後一次價值。同一人、需求、國內外、同一天覆寫。"""
    now = recorded_at or _dt.datetime.now()
    d1.local_linebot_execute(
        "INSERT INTO value_history (caregiver_id, demand, scope, net, recorded_on, recorded_at) "
        "VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(caregiver_id, demand, scope, recorded_on) DO UPDATE SET "
        "net=excluded.net, recorded_at=excluded.recorded_at",
        [
            caregiver_id, demand, scope, int(net),
            now.date().isoformat(),
            now.isoformat(timespec="seconds"),
        ],
    )


def record_quotes_history(caregiver_id: str, quotes: list[dict]) -> None:
    """把目前最新價值寫進當天歷史。"""
    for q in quotes or []:
        demand = str(q.get("demand") or "").strip()
        scope = str(q.get("scope") or "").strip()
        if not demand or not scope:
            continue
        save_value_history(caregiver_id, demand, scope, int(q.get("net") or 0))


HISTORY_DEMANDS = ("月嫂", "托育保母", "育嬰師", "幼兒管家")


def get_value_history_all(caregiver_id: str, months: int = 36) -> dict:
    """各角色的近 N 個月歷史。鍵為需求別，值再依國內／海外分開。"""
    return {demand: get_value_history_months(caregiver_id, demand, months) for demand in HISTORY_DEMANDS}


def list_cert_photos(caregiver_id: str) -> list[dict]:
    d1.ensure_local_db()
    rows = d1.local_linebot_query(
        "SELECT id, filename, holder, issuer, title, level, field, issued_on, ocr_text, created_at "
        "FROM cert_photos WHERE caregiver_id=? ORDER BY created_at ASC",
        [caregiver_id],
    )
    out = []
    for row in rows:
        title = str(row.get("title") or "")
        level = str(row.get("level") or "")
        out.append({
            "id": row.get("id"),
            "filename": row.get("filename"),
            "受證人": row.get("holder") or "",
            "發證單位": row.get("issuer") or "",
            "主名稱": title,
            "級別": level,
            "主名稱與級別": f"{title} {level}".strip(),
            "專業領域": row.get("field") or "",
            "發證日期": row.get("issued_on") or "",
            "ocr_text": row.get("ocr_text") or "",
            "photo_url": f"/static/uploads/certs/{row.get('filename')}",
        })
    return out


def save_cert_photo(caregiver_id: str, photo_id: str, filename: str, fields: dict) -> None:
    d1.ensure_local_db()
    d1.local_linebot_execute(
        "INSERT INTO cert_photos (id, caregiver_id, filename, holder, issuer, title, level, field, issued_on, ocr_text, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [
            photo_id, caregiver_id, filename,
            fields.get("受證人") or "", fields.get("發證單位") or "",
            fields.get("主名稱") or "", fields.get("級別") or "",
            fields.get("專業領域") or "", fields.get("發證日期") or "",
            fields.get("ocr_text") or "",
            _dt.datetime.now().isoformat(timespec="seconds"),
        ],
    )


def get_cert_photo(caregiver_id: str, photo_id: str) -> dict | None:
    rows = [row for row in list_cert_photos(caregiver_id) if row.get("id") == photo_id]
    return rows[0] if rows else None


def delete_cert_photo(caregiver_id: str, photo_id: str) -> dict | None:
    row = get_cert_photo(caregiver_id, photo_id)
    if not row:
        return None
    d1.local_linebot_execute(
        "DELETE FROM cert_photos WHERE id=? AND caregiver_id=?",
        [photo_id, caregiver_id],
    )
    return row


def remember_cert_legacy(caregiver_id: str, original_text: str) -> None:
    d1.ensure_local_db()
    existing = d1.local_linebot_query(
        "SELECT caregiver_id FROM cert_legacy WHERE caregiver_id=? LIMIT 1",
        [caregiver_id],
    )
    if existing:
        return
    d1.local_linebot_execute(
        "INSERT INTO cert_legacy (caregiver_id, original_text) VALUES (?,?)",
        [caregiver_id, original_text or ""],
    )


def cert_legacy_text(caregiver_id: str) -> str | None:
    d1.ensure_local_db()
    rows = d1.local_linebot_query(
        "SELECT original_text FROM cert_legacy WHERE caregiver_id=? LIMIT 1",
        [caregiver_id],
    )
    if not rows:
        return None
    return str(rows[0].get("original_text") or "")


async def sync_cert_text(caregiver_id: str) -> str:
    """有證書照片時，把擷取結果寫回相關證照名稱；照片刪光則還原原本帶出的文字。"""
    from cert_ocr import cert_line

    photos = list_cert_photos(caregiver_id)
    if photos:
        text = "\n".join(cert_line(item) for item in photos)
    else:
        legacy = cert_legacy_text(caregiver_id)
        if legacy is None:
            row = await get_caregiver_row(caregiver_id)
            return str((row or {}).get("相關證照名稱") or "")
        text = legacy
    await d1.cares_execute(
        'UPDATE "月嫂資料" SET "相關證照名稱"=?, "update_datetime"=? WHERE caregiver_id=?',
        [text, _dt.datetime.now().isoformat(timespec="seconds"), caregiver_id],
    )
    return text


def get_value_history_months(caregiver_id: str, demand: str = "月嫂", months: int = 36) -> dict:
    """近 N 個月的每月最高每日金額。不回推、不補假資料。"""
    d1.ensure_local_db()
    today = _dt.date.today()
    start_month = _dt.date(today.year, today.month, 1)
    year, month = start_month.year, start_month.month - (max(1, months) - 1)
    while month <= 0:
        month += 12
        year -= 1
    cutoff = _dt.date(year, month, 1).isoformat()
    rows = d1.local_linebot_query(
        "SELECT demand, scope, net, recorded_on, recorded_at FROM value_history "
        "WHERE caregiver_id=? AND demand=? AND recorded_on>=? "
        "ORDER BY recorded_on ASC, recorded_at ASC",
        [caregiver_id, demand, cutoff],
    )
    by_scope: dict[str, dict[str, dict]] = {}
    for row in rows:
        scope = str(row.get("scope") or "")
        recorded_on = str(row.get("recorded_on") or "")
        if len(recorded_on) < 7:
            continue
        month_key = recorded_on[:7]
        net = int(row.get("net") or 0)
        prev = by_scope.setdefault(scope, {}).get(month_key)
        if prev is None or net > int(prev.get("net") or 0):
            by_scope[scope][month_key] = {
                "month": month_key,
                "net": net,
                "recorded_on": recorded_on,
            }
    return {scope: list(points.values()) for scope, points in by_scope.items()}
