"""資料層：D1 cares（月嫂資料／滿意度調查表／quote_）與 LineBot_prod（chats）。"""
from __future__ import annotations

import datetime as _dt
import json
import re

import d1

# 月嫂資料中「可由使用者編輯」的欄位白名單。
# 刻意排除：caregiver_id、_key、月嫂級別、會員期限、級別等營運/會籍欄，以及
# 滿意度與解約都讀角色表已算好的結果，兩者唯讀、不在本表。
EDITABLE_FIELDS = (
    "姓名", "手機", "生日", "連絡電話", "LINEID", "Email", "居住地址",
    "服務起始年", "是否有保母證", "是否有良民證", "受訓單位名稱",
    "自訂接案日期", "可4小時", "可9小時", "可24小時", "備註",
)
PROFILE_FIELDS = EDITABLE_FIELDS + ("相關證照名稱", "證照")
CERT_SUMMARY_FIELD = "證照"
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
    await ensure_cert_summary_column()
    rows = await d1.cares_query(
        'SELECT * FROM "月嫂資料" WHERE caregiver_id=? LIMIT 1', [caregiver_id]
    )
    return rows[0] if rows else None


def _phone_digits(value: object) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


async def member_listed_by_phone(phone: str) -> bool:
    """用月嫂資料的手機，對會員資料的「手機」欄比對。"""
    digits = _phone_digits(phone)
    if not digits:
        return False
    rows = await d1.cares_query('SELECT "手機" FROM "會員資料"')
    return any(_phone_digits(row.get("手機")) == digits for row in rows)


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


def parse_role_termination_history(raw: str) -> dict:
    """畫面用：直接拆角色表已寫好的合約歷史資料，不再重查合約記錄。"""
    note = "來源：平台合約；時間範圍：近2年"
    empty = {"count": 0, "text": "", "reasons": [], "dates": [], "summary": "", "note": note}
    text = str(raw or "").strip()
    if not text:
        return empty
    match = re.search(r"服務人員緣故解約\s*(\d+)\s*筆", text)
    count = int(match.group(1)) if match else 0
    if count <= 0:
        return {**empty, "text": text}
    return {
        "count": count,
        "text": text,
        "reasons": [text],
        "dates": [],
        "summary": text,
        "note": note,
    }


async def get_termination_records(caregiver_id: str) -> dict:
    """解約紀錄：讀角色表合約歷史資料，使用者不可改。"""
    empty = parse_role_termination_history("")
    if not caregiver_id:
        return empty
    rows = await d1.cares_query(
        "SELECT 合約歷史資料 FROM quote_caregiver_role WHERE caregiver_id=? LIMIT 1",
        [caregiver_id],
    )
    raw = str(rows[0].get("合約歷史資料") or "") if rows else ""
    return parse_role_termination_history(raw)


async def count_name(name: str) -> int:
    if not name:
        return 0
    rows = await d1.cares_query('SELECT COUNT(*) n FROM "月嫂資料" WHERE "姓名"=?', [name])
    return int(rows[0]["n"]) if rows else 0


def format_score(value: float) -> str:
    rounded = round(float(value) + 1e-12, 2)
    return str(int(rounded)) if float(rounded).is_integer() else str(rounded)


def parse_role_satisfaction_history(raw: str) -> dict:
    """畫面用：直接拆角色表已寫好的平均分|筆數|各分數，不再重算。"""
    note = "來源：平台客戶評分；時間範圍：近2年"
    empty = {"scores": [], "reviews": [], "text": "", "note": note}
    parts = [part.strip() for part in str(raw or "").split("|")]
    if len(parts) != 3 or not parts[0] or not parts[2]:
        return empty
    try:
        avg = float(parts[0])
    except ValueError:
        return empty
    scores: list[float] = []
    reviews: list[dict] = []
    for item in parts[2].split(";"):
        text = item.strip()
        if not text:
            continue
        try:
            score = float(text)
        except ValueError:
            continue
        scores.append(score)
        reviews.append({"score": format_score(score)})
    if not reviews:
        return empty
    return {
        "scores": scores,
        "reviews": reviews,
        "text": format_score(avg),
        "note": note,
    }


async def get_satisfaction_display(caregiver_id: str) -> dict:
    """畫面用：讀角色表滿意度歷史資料。"""
    empty = parse_role_satisfaction_history("")
    if not caregiver_id:
        return empty
    rows = await d1.cares_query(
        "SELECT 滿意度歷史資料 FROM quote_caregiver_role WHERE caregiver_id=? LIMIT 1",
        [caregiver_id],
    )
    raw = str(rows[0].get("滿意度歷史資料") or "") if rows else ""
    return parse_role_satisfaction_history(raw)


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
    "育嬰師": ("育嬰師級別",),
    "幼兒管家": ("幼兒管家級別",),
    "托育保母": ("托育保母級別",),
}
CARD_LEVELS = ("", "有", "待認證", "認證級", "專業級", "金牌級", "皇鑽級")
CARD_PENDING_REVIEW_VALUE = "{待審核}"
CARD_PENDING_LEVEL_COLUMNS = ("月嫂級別", "托育保母級別", "育嬰師級別", "幼兒管家級別")
_CARD_ROLE_READY = False
_CERT_SUMMARY_READY = False


async def ensure_cert_summary_column() -> None:
    """月嫂資料若缺少整理後的證照欄，就補上「證照」。"""
    global _CERT_SUMMARY_READY
    if _CERT_SUMMARY_READY:
        return
    cols = await d1.cares_query('PRAGMA table_info("月嫂資料")')
    names = {str(c.get("name") or "") for c in cols}
    if CERT_SUMMARY_FIELD not in names:
        await d1.cares_execute(f'ALTER TABLE "月嫂資料" ADD COLUMN "{CERT_SUMMARY_FIELD}" TEXT')
        cols = await d1.cares_query('PRAGMA table_info("月嫂資料")')
    ordered = [str(c.get("name") or "") for c in cols]
    if CERT_SUMMARY_FIELD in ordered:
        cert_at = ordered.index("相關證照名稱") + 1 if "相關證照名稱" in ordered else -1
        hours_at = ordered.index("可4小時") if "可4小時" in ordered else -1
        if ordered.index(CERT_SUMMARY_FIELD) != cert_at or (
            hours_at >= 0 and ordered.index(CERT_SUMMARY_FIELD) > hours_at
        ):
            await _reorder_cert_summary_column(ordered)
    _CERT_SUMMARY_READY = True


async def _reorder_cert_summary_column(current: list[str]) -> None:
    """SQLite 不能直接搬欄，重建月嫂資料，讓證照排在相關證照名稱後面。"""
    wanted = [name for name in MONTHSAO_COLUMNS if name in current or name == CERT_SUMMARY_FIELD]
    for name in current:
        if name not in wanted:
            wanted.append(name)
    tmp = "月嫂資料_reorder"
    await d1.cares_execute(f'DROP TABLE IF EXISTS "{tmp}"')
    create_cols = []
    for name in wanted:
        if name == "caregiver_id":
            create_cols.append("caregiver_id TEXT PRIMARY KEY")
        else:
            create_cols.append(f'"{name}" TEXT')
    await d1.cares_execute(f'CREATE TABLE "{tmp}" ({", ".join(create_cols)})')
    col_sql = ", ".join(f'"{name}"' for name in wanted)
    await d1.cares_execute(
        f'INSERT INTO "{tmp}" ({col_sql}) SELECT {col_sql} FROM "月嫂資料"'
    )
    await d1.cares_execute('DROP TABLE "月嫂資料"')
    await d1.cares_execute(f'ALTER TABLE "{tmp}" RENAME TO "月嫂資料"')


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
            if level == "有":
                level = "待認證"
            if level not in CARD_LEVELS:
                raise ValueError("bad_role_level")
            updates[fields[0]] = level
            if not level:
                for extra in fields[1:]:
                    updates[extra] = ""
    pending_cols = [c for c in CARD_PENDING_LEVEL_COLUMNS if c in updates]
    if pending_cols:
        current_rows = await d1.cares_query(
            'SELECT "月嫂級別", "托育保母級別", "育嬰師級別", "幼兒管家級別" '
            'FROM "月嫂資料" WHERE caregiver_id=? LIMIT 1',
            [caregiver_id],
        )
        current = current_rows[0] if current_rows else {}
        for col in pending_cols:
            current_val = str(current.get(col) or "").strip()
            incoming = str(updates.get(col) or "").strip()
            if current_val == CARD_PENDING_REVIEW_VALUE and incoming in ("", "無"):
                updates.pop(col, None)
                if col == "月嫂級別":
                    updates.pop("級別", None)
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
        "SELECT caregiver_id, demand, scope, caregiver_name, missing_json, detail_json, update_datetime "
        "FROM quote_caregiver_personal WHERE caregiver_id=?",
        [caregiver_id],
    )
    for r in rows:
        r["missing"] = json.loads(r.pop("missing_json") or "[]")
        r["entries"] = json.loads(r.pop("detail_json") or "[]")
        r["computed_at"] = r.pop("update_datetime", None)
    return rows


async def get_role_card_amounts(caregiver_id: str) -> list[dict]:
    return await d1.cares_query(
        "SELECT 角色, 年資_國內金額, 年資_國外金額, "
        "平台服務量筆數, 平台服務量_國內金額, 平台服務量_國外金額, 服務天數, update_datetime, "
        "滿意度_國內金額, 滿意度_國外金額, "
        "合約_國內金額, 合約_國外金額, "
        "證書張數加分金額, "
        "角色總報價_國內金額, 角色總報價_國外金額 "
        "FROM quote_caregiver_role WHERE caregiver_id=?",
        [caregiver_id],
    )


async def save_quote(caregiver_id: str, demand: str, scope: str, result: dict, name: str = "") -> None:
    now = _dt.datetime.now().isoformat(timespec="seconds")
    await d1.cares_execute(
        "INSERT INTO quote_caregiver_personal"
        "(caregiver_id, demand, scope, caregiver_name, missing_json, detail_json, create_datetime, update_datetime) "
        "VALUES (?,?,?,?,?,?,?,?) "
        "ON CONFLICT(caregiver_id, demand, scope) DO UPDATE SET "
        "caregiver_name=excluded.caregiver_name, "
        "missing_json=excluded.missing_json, detail_json=excluded.detail_json, "
        "update_datetime=excluded.update_datetime",
        [
            caregiver_id, demand, scope, name,
            json.dumps(result["missing"], ensure_ascii=False),
            json.dumps(result["entries"], ensure_ascii=False),
            now, now,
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
MONTHLY_MAX_TABLE = "quote_caregiver_personal_monthly_max"


def _history_cutoff_month(months: int = 36) -> str:
    today = _dt.date.today()
    start_month = _dt.date(today.year, today.month, 1)
    year, month = start_month.year, start_month.month - (max(1, months) - 1)
    while month <= 0:
        month += 12
        year -= 1
    return f"{year:04d}-{month:02d}"


def _monthly_max_history(rows: list[dict], demands: tuple[str, ...] | None = None) -> dict:
    """把月最高值列轉成前端成長曲線用的國內／海外月份資料。"""
    wanted = demands or HISTORY_DEMANDS
    out = {demand: {"國內": [], "海外": []} for demand in wanted}
    for row in rows:
        role = str(row.get("role") or "").strip()
        month = str(row.get("month") or "").strip()
        if role not in out or len(month) < 7:
            continue
        domestic = row.get("platform_service_domestic_amount")
        foreign = row.get("platform_service_foreign_amount")
        if domestic is not None and domestic != "":
            out[role]["國內"].append({"month": month[:7], "net": int(domestic)})
        if foreign is not None and foreign != "":
            out[role]["海外"].append({"month": month[:7], "net": int(foreign)})
    return out


async def get_value_history_all(caregiver_id: str, months: int = 36) -> dict:
    """各角色近 N 個月的月最高值。直接讀雲端月最高值表。"""
    rows = await d1.cares_query(
        "SELECT role, month, platform_service_domestic_amount, platform_service_foreign_amount "
        f"FROM {MONTHLY_MAX_TABLE} "
        "WHERE caregiver_id=? AND month>=? "
        "ORDER BY month ASC",
        [caregiver_id, _history_cutoff_month(months)],
    )
    return _monthly_max_history(rows)


def _pending_appeal_ids(caregiver_id: str) -> set[str]:
    d1.ensure_local_db()
    rows = d1.local_linebot_query(
        "SELECT cert_id FROM cert_appeals WHERE caregiver_id=? AND status='pending'",
        [caregiver_id],
    )
    return {str(row.get("cert_id") or "") for row in rows}


def ensure_cert_category(row: dict) -> str:
    from cert_classify import classify_cert, valid_category

    current = str(row.get("category") or "")
    if valid_category(current) and current != "unsorted":
        return current
    guessed = classify_cert(
        row.get("title") or "",
        row.get("level") or "",
        row.get("field") or "",
        row.get("ocr_text") or "",
        row.get("issuer") or "",
    )
    if guessed != current:
        d1.local_linebot_execute(
            "UPDATE cert_photos SET category=? WHERE id=?",
            [guessed, row.get("id")],
        )
    return guessed


def list_cert_photos(caregiver_id: str) -> list[dict]:
    from cert_classify import category_meta, sort_key_issued

    d1.ensure_local_db()
    rows = d1.local_linebot_query(
        "SELECT id, filename, holder, issuer, title, level, field, issued_on, ocr_text, "
        "category, original_name, mime, created_at "
        "FROM cert_photos WHERE caregiver_id=? ORDER BY created_at ASC",
        [caregiver_id],
    )
    pending = _pending_appeal_ids(caregiver_id)
    out = []
    for row in rows:
        title = str(row.get("title") or "")
        level = str(row.get("level") or "")
        category = ensure_cert_category(row)
        meta = category_meta(category)
        filename = str(row.get("filename") or "")
        mime = str(row.get("mime") or "")
        if not mime:
            mime = "application/pdf" if filename.lower().endswith(".pdf") else "image/jpeg"
        out.append({
            "id": row.get("id"),
            "filename": filename,
            "original_name": row.get("original_name") or "",
            "mime": mime,
            "受證人": row.get("holder") or "",
            "發證單位": row.get("issuer") or "",
            "主名稱": title,
            "級別": level,
            "主名稱與級別": f"{title} {level}".strip(),
            "專業領域": row.get("field") or "",
            "發證日期": row.get("issued_on") or "",
            "ocr_text": row.get("ocr_text") or "",
            "類別": category,
            "層級": meta["level"],
            "類別名稱": meta["name"],
            "申請中": str(row.get("id") or "") in pending,
            "photo_url": f"/static/uploads/certs/{filename}",
        })
    out.sort(key=lambda item: (item.get("類別") or "", sort_key_issued(item.get("發證日期") or ""), item.get("id") or ""))
    return out


_CERT_SUMMARY_RE = re.compile(r"^\{([^}]*)\}([^|]*)\|([^|]*)\|([^|]*)\|(.*)$")
_CERT_PIPE6_RE = re.compile(r"^\{([^}]*)\}\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|(.*)$")


def parse_cert_summary(summary: str) -> list[dict]:
    """把證照欄文字轉成表格用的證書列。"""
    from cert_classify import BOARD_ROWS, category_meta, sort_key_issued

    short_to_id = {
        str(row.get("short") or ""): str(row.get("id") or "")
        for row in BOARD_ROWS
        if row.get("short") and row.get("id") != "unsorted"
    }
    out = []
    for index, raw in enumerate(str(summary or "").split("；")):
        line = raw.strip()
        if not line:
            continue
        hours = ""
        pipe6 = _CERT_PIPE6_RE.match(line)
        if pipe6:
            short, holder, title, issuer, issued, hours = (part.strip() for part in pipe6.groups())
        else:
            matched = _CERT_SUMMARY_RE.match(line)
            if not matched:
                continue
            short, holder, title, issuer, issued = (part.strip() for part in matched.groups())
        category = short_to_id.get(short) or "unsorted"
        meta = category_meta(category)
        out.append({
            "id": "",
            "filename": "",
            "original_name": "",
            "mime": "",
            "受證人": holder,
            "發證單位": issuer or "未載明",
            "主名稱": title,
            "級別": "",
            "主名稱與級別": title,
            "專業領域": hours,
            "發證日期": issued or "未載明",
            "ocr_text": "",
            "類別": category,
            "層級": meta["level"],
            "類別名稱": meta["name"],
            "申請中": False,
            "photo_url": "",
            "來源": "證照",
            "序號": index,
        })
    out.sort(key=lambda item: (item.get("類別") or "", sort_key_issued(item.get("發證日期") or ""), item.get("序號") or 0))
    return out


_BOARD_ID_BY_RULE = {
    "childcare_qualification": "gate_care",
    "home_safety_first_aid": "gate_safety",
    "postpartum_care": "skill_postpartum",
    "postpartum_cuisine": "skill_meal",
    "newborn_care": "skill_newborn",
    "infant_nutrition_food": "skill_weaning",
    "sensory_early_education": "skill_sensory",
    "family_meal_cooking": "skill_cook",
    "housekeeping_env_mgmt": "skill_home",
    "professional_medical_therapy_license": "bonus_license",
    "related_professional_background": "bonus_cert",
}


async def cert_board_rows() -> list[dict]:
    """證書對照列，並附上 D1 的常見可認定證書與課程主題。"""
    from cert_classify import board_rows

    rows = board_rows()
    try:
        rules = await d1.cares_query(
            'SELECT "category_id", "category_name", "recognized_certificates" '
            'FROM "cert_qualification_rules"'
        )
    except d1.D1Error:
        return rows
    by_id: dict[str, str] = {}
    by_name: dict[str, str] = {}
    for rule in rules:
        text = str(rule.get("recognized_certificates") or "").strip()
        if not text:
            continue
        board_id = _BOARD_ID_BY_RULE.get(str(rule.get("category_id") or "").strip())
        if board_id:
            by_id[board_id] = text
        name = str(rule.get("category_name") or "").strip()
        if name:
            by_name[name] = text
    for row in rows:
        row["recognized"] = by_id.get(str(row.get("id") or "")) or by_name.get(str(row.get("name") or "")) or ""
    return rows


async def certs_for_board(caregiver_id: str, row: dict | None = None) -> list[dict]:
    """表格優先顯示已上傳照片；沒有照片時改讀月嫂資料的證照欄。"""
    photos = list_cert_photos(caregiver_id)
    if photos:
        return photos
    if row is None:
        row = await get_caregiver_row(caregiver_id)
    summary = str((row or {}).get(CERT_SUMMARY_FIELD) or "").strip()
    if not summary and row:
        summary = build_cert_summary(
            str(row.get("姓名") or ""),
            str(row.get("相關證照名稱") or ""),
            str(row.get("受訓單位名稱") or ""),
        )
    return parse_cert_summary(summary)


def save_cert_photo(caregiver_id: str, photo_id: str, filename: str, fields: dict) -> None:
    from cert_classify import classify_cert

    d1.ensure_local_db()
    category = str(fields.get("類別") or "") or classify_cert(
        fields.get("主名稱") or "",
        fields.get("級別") or "",
        fields.get("專業領域") or "",
        fields.get("ocr_text") or "",
        fields.get("發證單位") or "",
    )
    d1.local_linebot_execute(
        "INSERT INTO cert_photos (id, caregiver_id, filename, holder, issuer, title, level, field, issued_on, ocr_text, category, original_name, mime, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            photo_id, caregiver_id, filename,
            fields.get("受證人") or "", fields.get("發證單位") or "",
            fields.get("主名稱") or "", fields.get("級別") or "",
            fields.get("專業領域") or "", fields.get("發證日期") or "",
            fields.get("ocr_text") or "",
            category,
            fields.get("original_name") or "",
            fields.get("mime") or "",
            _dt.datetime.now().isoformat(timespec="seconds"),
        ],
    )


def move_cert_category(caregiver_id: str, photo_id: str, category: str) -> dict | None:
    from cert_classify import valid_category

    if not valid_category(category):
        return None
    row = get_cert_photo(caregiver_id, photo_id)
    if not row:
        return None
    d1.local_linebot_execute(
        "UPDATE cert_photos SET category=? WHERE id=? AND caregiver_id=?",
        [category, photo_id, caregiver_id],
    )
    return get_cert_photo(caregiver_id, photo_id)


def create_cert_appeal(caregiver_id: str, cert_id: str) -> dict | None:
    import uuid

    cert = get_cert_photo(caregiver_id, cert_id)
    if not cert:
        return None
    existing = d1.local_linebot_query(
        "SELECT id FROM cert_appeals WHERE caregiver_id=? AND cert_id=? AND status='pending' LIMIT 1",
        [caregiver_id, cert_id],
    )
    if existing:
        return {"id": existing[0].get("id"), "cert_id": cert_id, "status": "pending", "already": True}
    appeal_id = uuid.uuid4().hex[:16]
    now = _dt.datetime.now().isoformat(timespec="seconds")
    d1.local_linebot_execute(
        "INSERT INTO cert_appeals (id, caregiver_id, cert_id, from_category, status, resolved_category, created_at, resolved_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        [appeal_id, caregiver_id, cert_id, cert.get("類別") or "", "pending", "", now, ""],
    )
    title = cert.get("主名稱與級別") or cert.get("主名稱") or "證書"
    add_notice(
        "manager",
        caregiver_id,
        "有人申請改證書類別",
        f"{title} 目前放在「{cert.get('類別名稱') or '還沒對上類別'}」，請幫忙看要不要改。",
        "cert_appeal",
        appeal_id,
    )
    add_notice(
        "caregiver",
        caregiver_id,
        "已送出申請",
        f"「{title}」的類別申請已送出，請等管理者看過。",
        "cert_appeal",
        appeal_id,
    )
    return {"id": appeal_id, "cert_id": cert_id, "status": "pending", "already": False}


def list_pending_appeals() -> list[dict]:
    d1.ensure_local_db()
    rows = d1.local_linebot_query(
        "SELECT id, caregiver_id, cert_id, from_category, status, created_at "
        "FROM cert_appeals WHERE status='pending' ORDER BY created_at ASC",
    )
    out = []
    for row in rows:
        cert = get_cert_photo(str(row.get("caregiver_id") or ""), str(row.get("cert_id") or ""))
        out.append({
            "id": row.get("id"),
            "caregiver_id": row.get("caregiver_id"),
            "cert_id": row.get("cert_id"),
            "from_category": row.get("from_category"),
            "created_at": row.get("created_at"),
            "cert": cert,
        })
    return out


def resolve_cert_appeal(appeal_id: str, category: str) -> dict | None:
    from cert_classify import category_meta, valid_category

    if not valid_category(category) or category == "unsorted":
        return None
    rows = d1.local_linebot_query(
        "SELECT id, caregiver_id, cert_id, status FROM cert_appeals WHERE id=? LIMIT 1",
        [appeal_id],
    )
    if not rows or str(rows[0].get("status") or "") != "pending":
        return None
    caregiver_id = str(rows[0].get("caregiver_id") or "")
    cert_id = str(rows[0].get("cert_id") or "")
    moved = move_cert_category(caregiver_id, cert_id, category)
    if not moved:
        return None
    now = _dt.datetime.now().isoformat(timespec="seconds")
    d1.local_linebot_execute(
        "UPDATE cert_appeals SET status='done', resolved_category=?, resolved_at=? WHERE id=?",
        [category, now, appeal_id],
    )
    meta = category_meta(category)
    title = moved.get("主名稱與級別") or moved.get("主名稱") or "證書"
    add_notice(
        "caregiver",
        caregiver_id,
        "證書類別已改好",
        f"「{title}」已改到「{meta['name']}」。",
        "cert_moved",
        appeal_id,
    )
    mark_notices_read_by_ref("manager", appeal_id)
    return {"ok": True, "cert": moved, "appeal_id": appeal_id}


def add_notice(audience: str, caregiver_id: str, title: str, body: str, kind: str, ref_id: str) -> str:
    import uuid

    d1.ensure_local_db()
    notice_id = uuid.uuid4().hex[:16]
    d1.local_linebot_execute(
        "INSERT INTO notices (id, audience, caregiver_id, title, body, kind, ref_id, is_read, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        [
            notice_id, audience, caregiver_id, title, body, kind, ref_id, 0,
            _dt.datetime.now().isoformat(timespec="seconds"),
        ],
    )
    return notice_id


def list_notices(audience: str, caregiver_id: str = "") -> list[dict]:
    d1.ensure_local_db()
    if audience == "caregiver":
        rows = d1.local_linebot_query(
            "SELECT id, title, body, kind, ref_id, is_read, created_at FROM notices "
            "WHERE audience=? AND caregiver_id=? ORDER BY created_at DESC",
            [audience, caregiver_id],
        )
    else:
        rows = d1.local_linebot_query(
            "SELECT id, caregiver_id, title, body, kind, ref_id, is_read, created_at FROM notices "
            "WHERE audience=? ORDER BY created_at DESC",
            [audience],
        )
    return [{
        "id": row.get("id"),
        "caregiver_id": row.get("caregiver_id") or caregiver_id,
        "title": row.get("title") or "",
        "body": row.get("body") or "",
        "kind": row.get("kind") or "",
        "ref_id": row.get("ref_id") or "",
        "read": bool(row.get("is_read")),
        "created_at": row.get("created_at") or "",
    } for row in rows]


def unread_notice_count(audience: str, caregiver_id: str = "") -> int:
    d1.ensure_local_db()
    if audience == "caregiver":
        rows = d1.local_linebot_query(
            "SELECT COUNT(*) AS n FROM notices WHERE audience=? AND caregiver_id=? AND is_read=0",
            [audience, caregiver_id],
        )
    else:
        rows = d1.local_linebot_query(
            "SELECT COUNT(*) AS n FROM notices WHERE audience=? AND is_read=0",
            [audience],
        )
    return int((rows[0] or {}).get("n") or 0) if rows else 0


def mark_notices_read(audience: str, caregiver_id: str = "") -> None:
    d1.ensure_local_db()
    if audience == "caregiver":
        d1.local_linebot_execute(
            "UPDATE notices SET is_read=1 WHERE audience=? AND caregiver_id=?",
            [audience, caregiver_id],
        )
    else:
        d1.local_linebot_execute(
            "UPDATE notices SET is_read=1 WHERE audience=?",
            [audience],
        )


def mark_notices_read_by_ref(audience: str, ref_id: str) -> None:
    d1.ensure_local_db()
    d1.local_linebot_execute(
        "UPDATE notices SET is_read=1 WHERE audience=? AND ref_id=?",
        [audience, ref_id],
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


_CERT_LEVEL_RE = re.compile(r"(丙級|乙級|甲級|單一級)")
_CERT_HOURS_RE = re.compile(r"(\d+\s*(?:小時|學分))")
_CERT_DATE_RE = re.compile(r"(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)")
_CERT_OLD_MAP = {
    "托育人員資格": "gate_care",
    "嬰幼兒日常生理照護（4個月以上）": "gate_care",
    "居家安全與急救意識": "gate_safety",
    "產後母體照護": "skill_postpartum",
    "月子膳食調理": "skill_meal",
    "新生兒照護（0～3 個月）": "skill_newborn",
    "嬰幼兒飲食與副食品備製": "skill_weaning",
    "感統啟蒙與個案教案規劃": "skill_sensory",
    "感覺統整與個差教案規劃": "skill_sensory",
    "家庭餐食烹調": "skill_cook",
    "居家家務與環境管理": "skill_home",
    "育嬰師系列課程培訓與認證": "bonus_cert",
    "國際月嫂服務相關": "bonus_cert",
    "專業人士執照": "bonus_license",
    "相關專業證量（非執照）": "bonus_cert",
}


def _pick_cert_category(title: str, issuer: str, old: str) -> str:
    from cert_classify import classify_cert

    title = str(title or "").replace("保姆", "保母")
    cid = classify_cert(title, issuer)
    mapped = None
    for part in re.split(r"[、,，]", old):
        mapped = _CERT_OLD_MAP.get(part.strip()) or mapped
        if mapped:
            break
    if cid == "bonus_license" and mapped and mapped != "bonus_license":
        return mapped
    if cid not in {"unsorted", "bonus_cert"}:
        return cid
    return mapped or cid


def _cert_title_level(title: str) -> tuple[str, str]:
    level = ""
    matched = _CERT_LEVEL_RE.search(title)
    if matched:
        level = matched.group(1)
    name = re.sub(r"\s+", " ", title).strip(" -")
    return name or title, level


def _cert_hours(title: str, hours: str) -> str:
    if hours and hours != "未載明":
        found = _CERT_HOURS_RE.search(hours)
        return (found.group(1) if found else hours).replace(" ", "")
    matched = _CERT_HOURS_RE.search(title)
    return matched.group(1).replace(" ", "") if matched else ""


def _cert_date(title: str) -> str:
    if "效期" in title:
        return "未載明"
    matched = _CERT_DATE_RE.search(title)
    return matched.group(1) if matched else "未載明"


def _format_cert_summary_line(
    category: str, holder: str, title: str, level: str, hours: str, issuer: str, issued: str
) -> str:
    name = title or "未載明"
    if level and level not in name:
        name += f"({level})"
    if hours and hours not in name and f"({hours})" not in name:
        name += f"({hours})"
    label = category if category else ""
    return f"{{{label}}}{holder}|{name}|{issuer or '未載明'}|{issued or '未載明'}"


def _single_training_unit(training_unit: str) -> str:
    text = str(training_unit or "").strip()
    if not text:
        return ""
    if any(sep in text for sep in ("、", "，", ",", ";", "；")):
        return ""
    return text


def _split_plain_certs(text: str) -> list[str]:
    chunks = []
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("■") or line.startswith("【學習總時數】"):
            continue
        chunks.extend(part.strip(" ，,、;；") for part in re.split(r"[、，,;；]", line) if part.strip(" ，,、;；"))
    return chunks


def build_cert_summary(holder: str, cert_text: str, training_unit: str) -> str:
    """把相關證照名稱與受訓單位名稱整理成證照欄格式。"""
    from cert_classify import category_short_name

    holder = str(holder or "").strip() or "未載明"
    cert_text = str(cert_text or "").strip()
    training_unit = str(training_unit or "").strip()
    fallback_issuer = _single_training_unit(training_unit)
    lines: list[str] = []

    if cert_text and "｜" in cert_text and "【" in cert_text:
        for raw in cert_text.splitlines():
            if "｜" not in raw or raw.startswith("【學習總時數】"):
                continue
            parts = [p.strip() for p in raw.split("｜")]
            if len(parts) < 2:
                continue
            old = parts[0].strip("【】")
            title = parts[1]
            issuer = "未載明"
            hours = ""
            for part in parts[2:]:
                if part.startswith("受訓單位："):
                    issuer = part.split("：", 1)[1].strip() or "未載明"
                elif part.startswith("研習時數："):
                    hours = part.split("：", 1)[1].strip()
            if issuer in {"", "未載明"} and fallback_issuer:
                issuer = fallback_issuer
            if issuer in {"動部", "动部"}:
                issuer = "勞動部"
            name, level = _cert_title_level(title)
            cid = _pick_cert_category(title, issuer, old)
            lines.append(_format_cert_summary_line(
                category_short_name(cid), holder, name, level, _cert_hours(title, hours),
                issuer, _cert_date(title),
            ))
    elif cert_text:
        for title in _split_plain_certs(cert_text):
            issuer = fallback_issuer or "未載明"
            if issuer in {"動部", "动部"}:
                issuer = "勞動部"
            name, level = _cert_title_level(title)
            cid = _pick_cert_category(title, issuer, "")
            lines.append(_format_cert_summary_line(
                category_short_name(cid), holder, name, level, _cert_hours(title, ""),
                issuer, _cert_date(title),
            ))
    elif training_unit:
        issuer = training_unit
        cid = _pick_cert_category(training_unit, training_unit, "")
        lines.append(_format_cert_summary_line(
            category_short_name(cid), holder, "未載明", "", "", issuer, "未載明",
        ))
    return "；".join(lines)


async def append_cert_summary(caregiver_id: str, lines: list[str]) -> str:
    """只把證書結果附加到月嫂資料.證照，其他欄位不動。"""
    row = await get_caregiver_row(caregiver_id)
    original = str((row or {}).get(CERT_SUMMARY_FIELD) or "").strip()
    extra = "；".join(str(line or "").strip() for line in lines if str(line or "").strip())
    if not extra:
        return original
    text = f"{original}；{extra}" if original else extra
    await d1.cares_execute(
        'UPDATE "月嫂資料" SET "證照"=? WHERE caregiver_id=?',
        [text, caregiver_id],
    )
    return text


async def restore_cert_summary(caregiver_id: str, original: str) -> str:
    """把證照欄恢復成指定原文，其他欄位不動。"""
    text = str(original or "")
    await d1.cares_execute(
        'UPDATE "月嫂資料" SET "證照"=? WHERE caregiver_id=?',
        [text, caregiver_id],
    )
    return text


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


def get_service_contract(caregiver_id: str) -> dict | None:
    d1.ensure_local_db()
    rows = d1.local_linebot_query(
        "SELECT caregiver_id, filename, mime, start_year, start_date, status, gemini_raw, original_name, created_at "
        "FROM service_contracts WHERE caregiver_id=? LIMIT 1",
        [caregiver_id],
    )
    if not rows:
        return None
    row = rows[0]
    filename = str(row.get("filename") or "")
    return {
        "filename": filename,
        "mime": row.get("mime") or "",
        "start_year": row.get("start_year") or "",
        "start_date": row.get("start_date") or "",
        "status": row.get("status") or "",
        "file_url": f"/static/uploads/contracts/{filename}" if filename else "",
        "original_name": row.get("original_name") or "",
        "created_at": row.get("created_at") or "",
    }


def save_service_contract(caregiver_id: str, fields: dict) -> None:
    d1.ensure_local_db()
    d1.local_linebot_execute(
        "INSERT INTO service_contracts "
        "(caregiver_id, filename, mime, start_year, start_date, status, gemini_raw, original_name, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(caregiver_id) DO UPDATE SET "
        "filename=excluded.filename, mime=excluded.mime, start_year=excluded.start_year, "
        "start_date=excluded.start_date, status=excluded.status, gemini_raw=excluded.gemini_raw, "
        "original_name=excluded.original_name, created_at=excluded.created_at",
        [
            caregiver_id,
            fields.get("filename") or "",
            fields.get("mime") or "",
            fields.get("start_year") or "",
            fields.get("start_date") or "",
            fields.get("status") or "",
            fields.get("gemini_raw") or "",
            fields.get("original_name") or "",
            _dt.datetime.now().isoformat(timespec="seconds"),
        ],
    )


def delete_service_contract(caregiver_id: str) -> None:
    d1.ensure_local_db()
    d1.local_linebot_execute(
        "DELETE FROM service_contracts WHERE caregiver_id=?",
        [caregiver_id],
    )


async def get_value_history_months(caregiver_id: str, demand: str = "月嫂", months: int = 36) -> dict:
    """指定角色近 N 個月的月最高值。直接讀雲端月最高值表，不回推、不補假資料。"""
    rows = await d1.cares_query(
        "SELECT role, month, platform_service_domestic_amount, platform_service_foreign_amount "
        f"FROM {MONTHLY_MAX_TABLE} "
        "WHERE caregiver_id=? AND role=? AND month>=? "
        "ORDER BY month ASC",
        [caregiver_id, demand, _history_cutoff_month(months)],
    )
    return _monthly_max_history(rows, (demand,)).get(demand, {"國內": [], "海外": []})
