"""go.yesma.com.tw 同步腳本共用：讀 JSON 設定、讀 D1、登入網站。"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR / "selectors.json"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import d1  # noqa: E402

DATE_RANGE_RE = re.compile(
    r"(\d{4}/\d{2}/\d{2})\s*[~至]\s*(\d{4}/\d{2}/\d{2})"
)


def parse_args(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--name", default="楊麗芳", help="照護員姓名，預設楊麗芳")
    parser.add_argument("--headed", action="store_true", help="顯示瀏覽器視窗")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="selector JSON 路徑")
    return parser.parse_args()


def load_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path)
    if not config_path.is_file():
        raise SystemExit(f"找不到設定檔：{config_path}")
    with config_path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise SystemExit("設定檔格式錯誤")
    return data


def sel(node: dict[str, Any]) -> str:
    selector = str(node.get("selector") or "").strip()
    if not selector:
        raise SystemExit(f"設定檔缺少 selector：{node}")
    return selector


def digits(value: Any) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def text(value: Any) -> str:
    return str(value or "").strip()


async def _fetch_caregiver(name: str) -> dict[str, Any]:
    rows = await d1.cares_query(
        """
        SELECT caregiver_id, 姓名, 手機, 服務起始年,
               月嫂級別, 育嬰師級別, 托育保母級別, 幼兒管家級別,
               自訂接案日期
        FROM 月嫂資料
        WHERE 姓名 = ?
        LIMIT 5
        """,
        [name],
    )
    if not rows:
        raise SystemExit(f"D1 找不到照護員：{name}")
    if len(rows) > 1:
        raise SystemExit(f"D1 有多筆同名資料，請改用唯一姓名：{name}")
    row = dict(rows[0])
    row["手機"] = digits(row.get("手機"))
    if not row["手機"]:
        raise SystemExit(f"{name} 沒有手機號碼，無法登入網站")
    return row


def load_caregiver(name: str) -> dict[str, Any]:
    return asyncio.run(_fetch_caregiver(name))


def parse_date_ranges(raw: Any) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for start, end in DATE_RANGE_RE.findall(text(raw)):
        item = (start, end)
        if item not in seen:
            seen.add(item)
            found.append(item)
    return found


def login_password(cfg: dict[str, Any]) -> str:
    password = text(cfg.get("password"))
    if not password:
        raise SystemExit("設定檔缺少登入密碼")
    return password


def login(page, phone: str, cfg: dict[str, Any]) -> None:
    site = cfg["site"]
    logout_url = cfg["logout_url"]
    account_sel = sel(cfg["login"]["account"])
    password_sel = sel(cfg["login"]["password"])
    submit_sel = sel(cfg["login"]["submit"])
    logged_in_text = cfg.get("logged_in_text") or "登出"
    error_text = cfg.get("login_error_text") or "帳號或密碼錯誤"
    password = login_password(cfg)

    page.goto(site, wait_until="domcontentloaded")
    if page.locator(account_sel).count() == 0:
        page.goto(logout_url, wait_until="domcontentloaded")
    page.locator(account_sel).fill(phone)
    page.locator(password_sel).fill(password)
    page.locator(submit_sel).click()
    page.wait_for_timeout(1500)
    body = page.inner_text("body")
    if "帳號已鎖" in body:
        raise SystemExit("登入失敗：帳號已鎖")
    if error_text in body:
        raise SystemExit(f"登入失敗：{error_text}")
    if logged_in_text in body or "/mu3/" in page.url:
        return
    raise SystemExit(f"登入失敗：登入後頁面不如預期：{page.url}")


def open_page(page, url: str, cfg: dict[str, Any]) -> None:
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(600)
    logged_in_text = cfg.get("logged_in_text") or "登出"
    if logged_in_text not in page.inner_text("body"):
        raise SystemExit("尚未登入，無法打開帳號頁")
