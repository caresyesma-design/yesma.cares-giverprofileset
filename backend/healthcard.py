"""線上健檢卡模型（A1）。

從 月嫂資料 + 滿意度 + quote 推導：檔案完整度、必備類職能、可接案檔期、待補清單。
刻意不露報價公式（比照既有「付2」文案原則）；實際淨和在 A2 呈現。

註：PDF 健檢卡的 13 項/5 類為外部產生器口徑；此處採可對齊的透明版本，欄位與權重集中在
COMPLETENESS_ITEMS / COMPETENCY_CATEGORIES，日後可微調對齊。
"""
from __future__ import annotations

import datetime as _dt
import re

from cares_quote import lacking_cert_categories, parse_case_intervals

ROLE_TITLE = {"月嫂": "月子照護師", "托育保母": "托育保母", "育嬰師": "育嬰師", "幼兒管家": "幼兒管家"}

# 角色小卡順序：月嫂、育嬰師、幼兒管家、托育保母。
# 有具體等級或「有」才顯示；空白或「無」不顯示。
ROLE_LEVEL_FIELDS = (
    ("月嫂", ("月嫂級別", "級別")),
    ("育嬰師", ("育嬰師級別",)),
    ("幼兒管家", ("幼兒管家級別",)),
    ("托育保母", ("托育保母級別",)),
)
_NO_LEVEL = {"", "無", "無級", "-", "—", "none", "null"}
_MEMBER_NO = {"", "無", "否", "不是", "0", "n", "no", "false", "null"}


def _parse_day(value: object) -> _dt.date | None:
    text = str(value or "").strip().replace("-", "/").replace(".", "/")
    if not text:
        return None
    for fmt, size in (("%Y/%m/%d", 10), ("%Y/%m/%d %H:%M:%S", 19)):
        try:
            return _dt.datetime.strptime(text[:size], fmt).date()
        except ValueError:
            continue
    return None


def is_cares_member(row: dict, today: _dt.date | None = None) -> bool:
    """在期會員：會員期限尚未到期，或盟學院會員為有效標記／未到期日。"""
    today = today or _dt.date.today()
    until = _parse_day(row.get("會員期限"))
    if until and until >= today:
        return True
    academy = str(row.get("盟學院會員") or "").strip()
    if not academy or academy.lower() in _MEMBER_NO or academy in _MEMBER_NO:
        return False
    academy_day = _parse_day(academy)
    if academy_day:
        return academy_day >= today
    return True


def _role_level(row: dict, fields: tuple[str, ...]) -> str:
    for field in fields:
        level = str(row.get(field) or "").strip()
        if level and level.lower() not in _NO_LEVEL and level not in _NO_LEVEL:
            return level
    return ""


def collect_roles(row: dict) -> list[dict]:
    """固定回傳四個角色；有具體等級顯示等級，「有」或「待認證」顯示待認證，無或空白不亮燈。"""
    seals: list[dict] = []
    for role, fields in ROLE_LEVEL_FIELDS:
        raw = _role_level(row, fields)
        pending = raw in {"有", "待認證"}
        if pending:
            raw = "待認證"
        level = "待認證" if pending else raw
        seals.append({
            "role": role,
            "raw": raw,
            "level": level,
            "pending": pending,
            "lit": bool(raw),
            "label": f"{role} {level}".strip(),
        })
    return seals

# 月嫂必備 5 類職能（對齊真實分類器「月嫂必備缺項」裁決用語與健檢卡圖面）。
# status 直接取自 lacking_cert_categories()（＝報價同源：優先吃證照文字內嵌的
# 「月嫂必備缺項：…」裁決，否則退回關鍵字比對）。match 同時涵蓋分類器用語與
# certificate_keyword_lexicon 類名，讓兩種來源都能命中。
COMPETENCY_DISPLAY = [
    {"name": "托育人員資格", "icon": "🧑\u200d🍼", "match": ["托育", "保母", "技術士", "國家技術"]},
    {"name": "急救安全 (CPR)", "icon": "🚑", "match": ["急救", "CPR", "居家安全", "心肺"]},
    {"name": "產後母體照護", "icon": "🤱", "match": ["產後"]},
    {"name": "月子膳食調理", "icon": "🍲", "match": ["月子膳食", "膳食", "料理"]},
    {"name": "新生兒照護", "icon": "👶", "match": ["新生兒"]},
]
COMPETENCY_CATEGORIES = [c["name"] for c in COMPETENCY_DISPLAY]

# 另有加分項目（非必備，僅展示；對齊健檢卡底部星號列）
BONUS_ITEMS = ["專業人士執照", "嬰幼兒照護", "感統啟蒙", "副食品備製"]


def mask_phone(phone: str) -> str:
    p = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(p) < 7:
        return p
    return f"{p[:4]}-***-{p[-3:]}"


def _future_available_days(intervals, eval_date: _dt.date, horizon: int) -> int:
    """未來 horizon 天內「沒有已接案」的天數（＝可接案天數）。"""
    end = eval_date + _dt.timedelta(days=horizon)
    busy = set()
    for d1, d2 in intervals:
        lo, hi = max(d1, eval_date), min(d2, end)
        d = lo
        while d <= hi:
            busy.add(d)
            d += _dt.timedelta(days=1)
    return horizon - len({d for d in busy})


SCORE_DEMANDS = ("月嫂", "托育保母", "育嬰師", "幼兒管家")
_PHONE_RE = re.compile(r"^09\d{8}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_YEAR_RE = re.compile(r"^(19|20)\d{2}$")
_YES_NO = {"有", "沒有"}


def _text(row: dict, col: str) -> str:
    return str(row.get(col) or "").strip()


def field_fill_status(row: dict, rec: dict, defs: dict, lexicon: dict) -> dict[str, str]:
    """欄位狀態：empty＝無資料、incomplete＝有資料但還不能算出各種類分數、complete＝可計算且可再改。"""
    status: dict[str, str] = {}

    def mark(col: str, value: str, complete: bool) -> None:
        if not value:
            status[col] = "empty"
        elif complete:
            status[col] = "complete"
        else:
            status[col] = "incomplete"

    mark("姓名", _text(row, "姓名"), True)
    birth = _text(row, "生日")
    mark("生日", birth, _parse_day(birth) is not None)
    phone = "".join(ch for ch in _text(row, "手機") if ch.isdigit())
    mark("手機", _text(row, "手機"), bool(_PHONE_RE.match(phone)))
    email = _text(row, "Email")
    mark("Email", email, bool(_EMAIL_RE.match(email)))
    mark("居住地址", _text(row, "居住地址"), True)
    year = _text(row, "服務起始年")
    mark("服務起始年", year, bool(_YEAR_RE.match(year)))
    nanny = _text(row, "是否有保母證")
    mark("是否有保母證", nanny, nanny in _YES_NO)
    police = _text(row, "是否有良民證")
    mark("是否有良民證", police, police in _YES_NO)
    mark("受訓單位名稱", _text(row, "受訓單位名稱"), True)

    certs = _text(row, "相關證照名稱")
    by_demand = cert_status_by_demand(row, rec, defs, lexicon)
    if not certs:
        status["相關證照名稱"] = "empty"
    else:
        lacking_any = any(item["status"] == "incomplete" for item in by_demand.values())
        status["相關證照名稱"] = "incomplete" if lacking_any else "complete"

    hours = any(_text(row, col) for col in ("可4小時", "可9小時", "可24小時"))
    status["可服務時段"] = "complete" if hours else "empty"

    cases = _text(row, "客服接案日期")
    if not cases:
        status["客服接案日期"] = "empty"
    elif parse_case_intervals(cases):
        status["客服接案日期"] = "complete"
    else:
        status["客服接案日期"] = "incomplete"

    busy = _text(row, "自訂接案日期")
    if not busy:
        status["自訂接案日期"] = "empty"
    elif parse_case_intervals(busy):
        status["自訂接案日期"] = "complete"
    else:
        status["自訂接案日期"] = "incomplete"
    return status


def cert_status_by_demand(row: dict, rec: dict, defs: dict, lexicon: dict) -> dict[str, dict]:
    """每個角色的證照是否足以算出該角色分數。"""
    text = _text(row, "相關證照名稱")
    out: dict[str, dict] = {}
    for demand in SCORE_DEMANDS:
        if not text:
            out[demand] = {"status": "empty", "lacking": []}
            continue
        lacking = lacking_cert_categories(rec, demand, defs, lexicon)
        out[demand] = {"status": "incomplete" if lacking else "complete", "lacking": lacking}
    return out


def build_healthcard(row: dict, rec: dict, demand: str, defs: dict, lexicon: dict,
                     eval_date: _dt.date | None = None) -> dict:
    eval_date = eval_date or _dt.date.today()
    name = str(row.get("姓名") or "").strip()

    # 必備 5 類職能：狀態直接取自「月嫂必備缺項」裁決（報價同源）
    lacking = lacking_cert_categories(rec, demand, defs, lexicon)

    def _is_lacking(tokens: list[str]) -> bool:
        return any(any(t in str(name) for t in tokens) for name in lacking)

    competencies = []
    for c in COMPETENCY_DISPLAY:
        have = not _is_lacking(c["match"])
        competencies.append({
            "name": c["name"], "icon": c["icon"],
            "status": "完整" if have else "缺少",
            "label": "✓已有" if have else "!需更新",
            "action": "已備妥" if have else "請補上傳",
        })
    competency_have = sum(1 for c in competencies if c["status"] == "完整")

    # 檔期
    intervals = parse_case_intervals(rec.get("cs_case_date"))
    avail_90 = _future_available_days(intervals, eval_date, 90)
    avail_180 = _future_available_days(intervals, eval_date, 180)
    avail_365 = _future_available_days(intervals, eval_date, 365)

    # 完整度 13 項（姓名/生日/手機/聯絡電話/Email/服務起始年 + 5 類職能 + 問卷 + 檔期）
    def filled(col: str) -> bool:
        return bool(str(row.get(col) or "").strip())

    items = [
        {"name": "姓名", "status": "完整" if filled("姓名") else "缺少"},
        {"name": "生日", "status": "完整" if filled("生日") else "缺少"},
        {"name": "手機", "status": "完整" if filled("手機") else "缺少"},
        {"name": "聯絡電話", "status": "完整" if filled("連絡電話") else "要補"},
        {"name": "Email", "status": "完整" if filled("Email") else "要補"},
        {"name": "服務起始年", "status": "完整" if filled("服務起始年") else "缺少"},
    ]
    for c in competencies:
        items.append({"name": c["name"], "status": c["status"] if c["status"] == "完整" else "要補"})
    items.append({"name": "客戶滿意度問卷", "status": "完整" if rec.get("satisfaction") else "要補"})
    items.append({"name": "可接案檔期", "status": "完整" if avail_90 > 0 else "要補"})

    complete = sum(1 for i in items if i["status"] == "完整")
    to_fix = sum(1 for i in items if i["status"] == "要補")
    missing = sum(1 for i in items if i["status"] == "缺少")
    total = len(items)
    percent = round(complete / total * 100) if total else 0

    member_until = str(row.get("會員期限") or "").strip()
    pending = to_fix + missing
    roles = collect_roles(row)
    return {
        "header": {
            "name": name,
            "title": ROLE_TITLE.get(demand, demand),
            "roles": roles,
            "id_label": row.get("_key") or row.get("caregiver_id"),
            "phone_masked": mask_phone(row.get("手機")),
            "level": str(row.get("月嫂級別") or "").strip(),
            "member_until": member_until,
            "member_ok": is_cares_member(row),
            "member_badge": "CARES會員" if is_cares_member(row) else "CARES非會員",
        },
        "completeness": {
            "percent": percent, "complete": complete, "to_fix": to_fix,
            "missing": missing, "total": total, "items": items,
            "hint": f"再補 {pending} 項，檔案更亮眼！" if pending else "檔案很完整，很棒！",
            "footnote": "依姓名、問卷、5 類職能、CPR、時數與檔期等 13 項計算",
        },
        "progress": {
            "competency_have": competency_have,
            "competency_total": len(COMPETENCY_CATEGORIES),
            "survey_done": bool(rec.get("satisfaction")),
            "survey_label": "✓已完成" if rec.get("satisfaction") else "待完成",
            # 人格問卷：資料來源待接（與客戶滿意度問卷不同），接上前先顯示占位
            "personality_done": None,
            "personality_label": "待提供",
            "schedule_status": "近期已更新" if avail_90 > 0 else "建議再確認",
        },
        "competencies": competencies,
        "bonus_items": BONUS_ITEMS,
        "schedule": {
            "available_90": avail_90,
            "available_180": avail_180,
            "available_365": avail_365,
            "hint": "方便時請上網確認一下接案日期！" if avail_90 == 0 else "檔期保持最新，很棒！",
        },
    }
