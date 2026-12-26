"""月嫂個人加減價計算（自帶、純函式版）。

移植自 CARES/推薦系統程式碼_beta/mod_quote/personal.py 的計算核心，
移除本機 SQLite/pandas/Excel 依賴，改由 D1 餵入 rec／金額覆寫／勾選。

淨和＝加值金額＋扣分金額（只有這兩類；入職門檻、配合度、科系不計）。
缺項規則：要扣分的缺項直接扣進淨和並標「缺項」；不用扣的填 0 並標「缺項」。

compute_personal 的回傳與既有系統一致：{net, entries, missing, excluded, activated}。
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path

DEFS_DIR = Path(__file__).resolve().parent / "defs"
PERSONAL_DEFS_JSON = DEFS_DIR / "personal_value_add_definitions.json"
CERTIFICATE_LEXICON_JSON = DEFS_DIR / "certificate_keyword_lexicon.json"

SECTIONS_IN_NET = ("加值", "扣分")
EXCLUDED_ITEMS = ("配合度", "科系")

# 無獨立價目的服務類型 → 比照既有 demand（幼兒管家套用月嫂的個人加減價與證照缺項）
PRICING_DEMAND_ALIAS = {"幼兒管家": "月嫂"}

# 定義檔欄位名 → 程式 rec 的鍵名（rec 沿用英文鍵；呼叫端用定義檔欄位名也讀得到）
_CERT_FIELD_KEYS = {
    "相關證照名稱": ("相關證照名稱", "cert_names"),
    "受訓單位名稱": ("受訓單位名稱", "training_units"),
    "備註": ("備註", "remarks"),
    "是否有保母證": ("是否有保母證", "nanny_cert"),
}


def pricing_demand(demand: str | None) -> str | None:
    d = str(demand or "").strip()
    if not d:
        return None
    return PRICING_DEMAND_ALIAS.get(d, d)


# ---------- 定義檔載入與金額覆寫 ----------

def load_defs(path: Path | None = None) -> dict:
    """讀取個人加減價定義（純 JSON，不做任何 DB overlay）。"""
    return json.loads(Path(path or PERSONAL_DEFS_JSON).read_text(encoding="utf-8"))


def apply_rule_amounts(defs: dict, rows: list[dict]) -> dict:
    """把 D1 quote_personal_rule_amounts 的金額覆寫進定義檔結構。

    rows 每筆：{demand, section, item, scope（國內/海外）, condition, amount}
    """
    index = {
        (r["demand"], r["section"], r["item"], r["scope"], str(r["condition"]).strip()): int(r["amount"])
        for r in rows
    }
    scope_key = {"國內": "domestic", "海外": "overseas"}
    for demand, block in (defs.get("demands") or {}).items():
        for section in ("加值", "扣分"):
            sec = block.get(section) or {}
            for it in sec.get("items") or []:
                item = str(it.get("item") or "").strip()
                for label, sk in scope_key.items():
                    for rule in it.get(sk) or []:
                        cond = str(rule.get("condition") or "").strip()
                        key = (demand, section, item, label, cond)
                        if key in index:
                            rule["amount"] = index[key]
    return defs


def load_certificate_lexicon(path: Path | None = None) -> dict:
    return json.loads(Path(path or CERTIFICATE_LEXICON_JSON).read_text(encoding="utf-8"))


# ---------- 證照字庫比對 ----------

def _field_text(rec: dict, def_field: str) -> str:
    for k in _CERT_FIELD_KEYS.get(def_field, (def_field,)):
        v = rec.get(k)
        if v is not None and str(v).strip():
            return str(v)
    return ""


def _apply_cert_aliases(text: str, aliases: dict | None) -> str:
    """把別名換成字庫用詞。較長別名先換，避免短詞先吃掉長詞。"""
    if not aliases:
        return text
    for src, dst in sorted(aliases.items(), key=lambda kv: len(str(kv[0])), reverse=True):
        src_s, dst_s = str(src), str(dst)
        if not src_s:
            continue
        if dst_s.startswith(src_s) and len(dst_s) > len(src_s):
            text = re.sub(re.escape(src_s) + r"(?!" + re.escape(dst_s[len(src_s):]) + r")", dst_s, text)
        else:
            text = text.replace(src_s, dst_s)
    return text


def _find_spans(text: str, term: str) -> list[tuple[int, int]]:
    if not term:
        return []
    spans, start = [], 0
    while True:
        i = text.find(term, start)
        if i < 0:
            return spans
        spans.append((i, i + len(term)))
        start = i + 1


def _span_inside(inner: tuple[int, int], outer: tuple[int, int]) -> bool:
    return outer[0] <= inner[0] and inner[1] <= outer[1]


def _uncancelled_spans(text: str, term: str, exclude_spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    return [sp for sp in _find_spans(text, term) if not any(_span_inside(sp, ex) for ex in exclude_spans)]


def _lexicon_category_possessed(text: str, cat: dict) -> bool:
    exclude_spans = []
    for term in cat.get("exclude") or []:
        exclude_spans.extend(_find_spans(text, str(term).lower()))
    for kw in cat.get("any_of") or []:
        if _uncancelled_spans(text, str(kw).lower(), exclude_spans):
            return True
    for pair in cat.get("all_of") or []:
        tokens = [str(t).lower() for t in pair]
        if tokens and all(_uncancelled_spans(text, tok, exclude_spans) for tok in tokens):
            return True
    return False


def _override_possessed(rec: dict, override: dict | None) -> bool:
    if not override:
        return False
    return _field_text(rec, override["field"]).strip() in override["value_means_possessed"]


def _certificate_metric(defs: dict) -> dict:
    return next(m for m in defs["metric_definitions_and_field_mapping"] if "certificate_keyword_map" in m)


# 上游分類器內嵌結論標記（D1 月嫂資料.相關證照名稱 已是分類報告，不是原始證照文字）：
#   「必備 N 類皆已涵蓋」 → 無缺項
#   「月嫂必備缺項：A、B、C；...」 → 缺 A、B、C
_COVERED_RE = re.compile(r"必備\s*\d*\s*類皆已涵蓋")
_GAPS_RE = re.compile(r"必備缺項[：:]\s*([^；;）)\n]+)")


def parse_embedded_cert_verdict(text: str) -> list[str] | None:
    """解析上游分類器內嵌的月嫂必備缺項結論；非此格式回 None（交回關鍵字比對）。"""
    s = str(text or "")
    if not s:
        return None
    m = _GAPS_RE.search(s)
    if m:
        parts = re.split(r"[、,，]", m.group(1).strip())
        return [p.strip() for p in parts if p.strip()]
    if _COVERED_RE.search(s):
        return []
    return None


def lacking_cert_categories(rec: dict, demand: str, defs: dict, lexicon: dict | None = None) -> list[str]:
    """逐類比對該需求入職門檻所列證照類別，回傳缺少的類別。

    月嫂／幼兒管家：優先解析 D1 相關證照名稱內嵌的「必備缺項／皆已涵蓋」結論（與正式 quote 一致）；
    若為原始文字（無此結論）才退回獨立字庫比對。托育保母／育嬰師仍讀定義檔 certificate_keyword_map。
    """
    rule = pricing_demand(demand) or demand
    req = next(
        it for it in _section(defs, rule, "入職門檻")["items"] if it["item"] == "進修證照類別"
    )["requirement"]
    lexicon = lexicon or load_certificate_lexicon()
    if rule in (lexicon.get("applies_to") or []):
        # 先看內嵌結論（月嫂）
        embedded = parse_embedded_cert_verdict(
            " ".join(_field_text(rec, f) for f in lexicon["match_fields"])
        )
        if embedded is not None:
            return embedded
        raw = " ".join(_field_text(rec, f) for f in lexicon["match_fields"])
        text = _apply_cert_aliases(raw, lexicon.get("aliases")).lower()
        cats = {c["name"]: c for c in lexicon["categories"]}
        lacking = []
        for name in req:
            c = cats[name]
            ok = _lexicon_category_possessed(text, c) or _override_possessed(rec, c.get("binary_field_override"))
            if not ok:
                lacking.append(name)
        return lacking

    cmap = _certificate_metric(defs)["certificate_keyword_map"]
    text = " ".join(_field_text(rec, f) for f in cmap["match_fields"]).lower()
    lacking = []
    for cat in req:
        c = cmap["categories"][cat]
        ok = any(str(k).lower() in text for k in c["keywords"])
        if _override_possessed(rec, c.get("binary_field_override")):
            ok = True
        if not ok:
            lacking.append(cat)
    return lacking


# ---------- 定義檔區段展開 ----------

def _section(defs: dict, demand: str, sec: str) -> dict:
    d = defs["demands"][demand][sec]
    seen = 0
    while "same_as" in d and seen < 5:
        dem, s = d["same_as"].split(".")
        d = defs["demands"][dem][s]
        seen += 1
    return d


def _items(defs, demand, sec):
    return {it["item"]: it for it in _section(defs, demand, sec).get("items", [])}


def _years_min(cond: str) -> float:
    m = re.search(r"滿(\d+)年", cond)
    return float(m.group(1)) if m else 0.0


def _years_band(cond: str) -> tuple[float, float]:
    lo = re.search(r"(?<!未)滿(\d+)年", cond)
    hi = re.search(r"未滿(\d+)年", cond)
    return (float(lo.group(1)) if lo else 0.0, float(hi.group(1)) if hi else 1e9)


def parse_case_intervals(text: str) -> list[tuple[_dt.date, _dt.date]]:
    out = []
    for a, b in re.findall(r"(\d{4}/\d{1,2}/\d{1,2})\s*~\s*(\d{4}/\d{1,2}/\d{1,2})", str(text or "")):
        try:
            d1 = _dt.datetime.strptime(a, "%Y/%m/%d").date()
            d2 = _dt.datetime.strptime(b, "%Y/%m/%d").date()
        except ValueError:
            continue
        if d2 >= d1:
            out.append((d1, d2))
    return out


def service_days_in_window(intervals, eval_date: _dt.date, window: int = 365) -> int:
    start = eval_date - _dt.timedelta(days=window)
    days = 0
    for d1, d2 in intervals:
        lo, hi = max(d1, start + _dt.timedelta(days=1)), min(d2, eval_date)
        if hi >= lo:
            days += (hi - lo).days + 1
    return days


# ---------- 勾選納入判定 ----------

def _entry_included(toggles, demand_enabled, demand, section, item) -> bool:
    """先看服務類型區塊「啟用統計」，再看個別指標「納入」；未設定一律預設啟用／納入。"""
    if demand_enabled is not None and not demand_enabled.get(demand, True):
        return False
    if toggles is None:
        return True
    return toggles.get((demand, section, item), True)


# ---------- 核心計算 ----------

def compute_personal(rec: dict, demand: str, scope: str, defs: dict,
                     eval_date: _dt.date | None = None, *,
                     toggles: dict | None = None,
                     demand_enabled: dict | None = None,
                     lexicon: dict | None = None) -> dict:
    """rec 欄位：start_year, cert_names, training_units, remarks, nanny_cert, cs_case_date,
    satisfaction(list[float]), termination_attribution(None＝沒有「服務者緣故」歸因)。
    回傳 net、entries、missing、excluded、activated。
    """
    eval_date = eval_date or _dt.date.today()
    rule = pricing_demand(demand) or demand
    key = "domestic" if scope == "國內" else "overseas"
    bonus = _items(defs, rule, "加值")
    deduct = _items(defs, rule, "扣分")
    entries: list[dict] = []

    def add(section, item, amount, missing=False, note=""):
        entries.append({"section": section, "item": item, "amount": int(amount),
                        "missing": bool(missing), "note": note})

    # 年資（沒有起始年比照未滿 1 年扣分）
    sy = str(rec.get("start_year") or "").strip()
    years = None
    if sy.isdigit():
        years = eval_date.year - int(sy)
    if years is None:
        amt = next((r["amount"] for r in deduct["年資"][key] if _years_band(r["condition"])[0] == 0), 0)
        add("扣分", "年資", amt, missing=True, note="沒有服務起始年，比照未滿 1 年")
        years_for_rules = 0
    else:
        years_for_rules = years
        b = max((r for r in bonus["年資"][key] if years >= _years_min(r["condition"])),
                key=lambda r: r["amount"], default=None)
        if b:
            add("加值", "年資", b["amount"], note=f"年資 {years} 年")
        for r in deduct["年資"][key]:
            lo, hi = _years_band(r["condition"])
            if lo <= years < hi:
                add("扣分", "年資", r["amount"], note=f"年資 {years} 年")

    # 缺證扣分（缺一類以上只扣一次）
    lacking = lacking_cert_categories(rec, demand, defs, lexicon)
    cert_rule = deduct["缺少所列進修證照"][key][0]["amount"]
    add("扣分", "缺少所列進修證照", cert_rule if lacking else 0,
        note=("缺：" + "、".join(lacking)) if lacking else "證照類別都具備")

    # 平台服務量／案件數（沒有服務資料記 0、標缺項，不另扣）
    intervals = parse_case_intervals(rec.get("cs_case_date"))
    long_cases = sum(1 for d1, d2 in intervals if (d2 - d1).days + 1 > 10)
    if not intervals:
        add("加值", "平台服務量", 0, missing=True, note="沒有服務天數資料（客服接案日期），記 0")
    else:
        days = service_days_in_window(intervals, eval_date)
        pct = days / 365
        cands = []
        for r in bonus["平台服務量"][key]:
            c = r["condition"]
            if "245" in c and days >= 245:
                cands.append(r["amount"])
            elif "75%" in c and pct >= 0.75:
                cands.append(r["amount"])
            elif "50%" in c and pct >= 0.50:
                cands.append(r["amount"])
        add("加值", "平台服務量", max(cands, default=0), note=f"近一年服務 {days} 天（{pct:.0%}）")

    # 滿意度
    sat = [float(x) for x in (rec.get("satisfaction") or [])]
    avg = round(sum(sat) / len(sat), 2) if sat else None
    activated = (years_for_rules > (1 if key == "domestic" else 2)) and long_cases >= (2 if key == "domestic" else 3)
    if avg is None:
        add("加值", "客戶平均滿意度", 0, missing=True, note="無問卷＝0")
    else:
        b = bonus["客戶平均滿意度"][key][0]
        if avg >= 4.5:
            add("加值", "客戶平均滿意度", b["amount"], note=f"平均 {avg}")
        elif avg < 4.0 and activated:
            add("扣分", "客戶平均滿意度未滿4.0分", deduct["客戶平均滿意度未滿4.0分"][key][0]["amount"], note=f"平均 {avg}")
        else:
            add("加值", "客戶平均滿意度", 0, note=f"平均 {avg}")

    # 平台服務案件數未達基準（只在起算後、且該服務類型有這一列時）
    if activated and "平台服務案件數未達基準" in deduct:
        base = 2 if key == "domestic" else 3
        if long_cases < base:
            add("扣分", "平台服務案件數未達基準", deduct["平台服務案件數未達基準"][key][0]["amount"])

    # 解約率（沒有服務者緣故歸因 → 0 並標缺項，不當成超過 10%）
    if rec.get("termination_attribution") is None:
        add("扣分", "因服務者緣故解約率", 0, missing=True, note="合約資料沒有「服務者緣故」歸因，填 0")

    entries = [e for e in entries if e["section"] in SECTIONS_IN_NET and not any(x in e["item"] for x in EXCLUDED_ITEMS)]
    entries = [e for e in entries if _entry_included(toggles, demand_enabled, rule, e["section"], e["item"])]
    net = sum(e["amount"] for e in entries)
    return {
        "net": net,
        "entries": entries,
        "missing": [e["item"] for e in entries if e["missing"]],
        "excluded": ["配合度／互動回應（不計入報價）", "入職門檻：證照類別與科系（只作面試參考）"],
        "activated": activated,
    }
