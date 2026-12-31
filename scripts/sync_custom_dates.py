"""從 D1 讀自訂接案日期，只把網站還沒有的區間新增到已接案日期。selector 讀 selectors.json。"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from yesma_sync_common import (
    load_caregiver,
    load_config,
    login,
    open_page,
    parse_args,
    parse_date_ranges,
    sel,
)


def read_site_custom_dates(page, cfg: dict) -> list[tuple[str, str]]:
    rows = page.locator(sel(cfg["dates"]["row"]))
    found: list[tuple[str, str]] = []
    for i in range(rows.count()):
        cells = [c.strip() for c in rows.nth(i).locator("td").all_inner_texts()]
        if len(cells) >= 4 and cells[3] == "自訂":
            found.append((cells[0], cells[2]))
    return found


def add_custom_date(page, cfg: dict, start: str, end: str) -> None:
    dates = cfg["dates"]
    page.locator(sel(dates["add"])).click()
    page.locator(sel(dates["start"])).wait_for(state="visible")
    page.locator(sel(dates["start"])).fill(start)
    page.locator(sel(dates["end"])).fill(end)
    page.locator(sel(dates["end"])).press("Tab")
    picker = page.locator("#ui-datepicker-div")
    if picker.count() and picker.is_visible():
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
    page.locator(sel(dates["confirm"])).click(force=True)
    page.wait_for_timeout(1200)
    body = page.inner_text("body")
    if "請輸入開始日期" in body or "請輸入結束日期" in body or "結束日期應大於開始日期" in body:
        raise SystemExit(f"新增失敗：{start}~{end}")


def main() -> None:
    args = parse_args("同步自訂接案日期到 YesMa 網站")
    cfg = load_config(args.config)
    row = load_caregiver(args.name)
    wanted = parse_date_ranges(row.get("自訂接案日期"))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headed)
        page = browser.new_page()
        login(page, row["手機"], cfg)
        open_page(page, cfg["dates"]["url"], cfg)
        existing = read_site_custom_dates(page, cfg)
        print(f"照護員：{args.name}")
        print(f"D1 自訂接案日期：{len(wanted)} 筆")
        for start, end in wanted:
            print(f"  D1 {start}~{end}")
        print(f"網站既有自訂日期：{len(existing)} 筆")
        for start, end in existing:
            print(f"  網站 {start}~{end}")

        missing = [item for item in wanted if item not in existing]
        if not missing:
            print("結果：網站已有全部自訂日期，沒有新增")
            browser.close()
            return

        for start, end in missing:
            print(f"新增 {start}~{end}")
            add_custom_date(page, cfg, start, end)

        open_page(page, cfg["dates"]["url"], cfg)
        after = read_site_custom_dates(page, cfg)
        still_missing = [item for item in wanted if item not in after]
        print(f"寫入後網站自訂日期：{len(after)} 筆")
        if still_missing:
            print("結果：仍有日期沒寫上")
            for start, end in still_missing:
                print(f"  缺少 {start}~{end}")
            browser.close()
            raise SystemExit(1)
        print("結果：缺少的自訂日期已新增並核對成功")
        browser.close()


if __name__ == "__main__":
    main()
