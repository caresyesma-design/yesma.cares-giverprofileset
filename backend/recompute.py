"""重算協調：編輯月嫂資料後，重算個人加減價並寫回 quote_caregiver_personal。

資料來源全部走 D1：
  定義檔金額 ← quote_personal_rule_amounts（後台可改）
  指標勾選   ← quote_personal_metric_toggles / quote_personal_demand_toggles
  月嫂原始   ← 月嫂資料 + 滿意度調查表
"""
from __future__ import annotations

import datetime as _dt

import repos
from cares_quote import apply_rule_amounts, compute_personal, load_certificate_lexicon, load_defs

# 本 App 重算範圍：月嫂＋幼兒管家（共用月嫂規則；證照缺項可由 D1 內嵌結論可靠判定，
# 已對答案 100% 吻合正式 quote）。托育保母／育嬰師的證照來源為格式化報告、無內嵌結論，
# 無法可靠重算，故不在此重算（quote 既有值仍可顯示）。可依需要調整。
DEMANDS = ("月嫂", "幼兒管家")
SCOPES = ("國內", "海外")


async def _load_rules() -> tuple[dict, dict, dict, dict]:
    defs = load_defs()
    defs = apply_rule_amounts(defs, await repos.get_rule_amount_rows())
    toggles = await repos.get_metric_toggles()
    demand_enabled = await repos.get_demand_toggles()
    lexicon = load_certificate_lexicon()
    return defs, toggles, demand_enabled, lexicon


async def recompute_caregiver(caregiver_id: str, eval_date: _dt.date | None = None,
                              *, save: bool = True) -> dict:
    """重算一位月嫂的全部需求別×國內外，預設寫回 quote。回傳各組結果與淨和。"""
    eval_date = eval_date or _dt.date.today()
    row, rec = await repos.build_rec(caregiver_id, eval_date)
    if row is None:
        return {"ok": False, "error": "caregiver_not_found", "caregiver_id": caregiver_id}
    defs, toggles, demand_enabled, lexicon = await _load_rules()
    name = str(row.get("姓名") or "").strip()

    results: dict[str, dict] = {}
    for demand in DEMANDS:
        for scope in SCOPES:
            r = compute_personal(
                rec, demand, scope, defs, eval_date,
                toggles=toggles, demand_enabled=demand_enabled, lexicon=lexicon,
            )
            results[f"{demand}/{scope}"] = r
            if save:
                await repos.save_quote(caregiver_id, demand, scope, r, name)
                repos.save_value_history(caregiver_id, demand, scope, int(r["net"]))

    return {
        "ok": True,
        "caregiver_id": caregiver_id,
        "caregiver_name": name,
        "eval_date": eval_date.isoformat(),
        "results": results,
        "saved": save,
    }
