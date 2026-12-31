"""從 D1 讀服務起始年，寫入網站基本資料的「何年開始服務」。selector 讀 selectors.json。"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from yesma_sync_common import load_caregiver, load_config, login, open_page, parse_args, sel, text


def main() -> None:
    args = parse_args("同步開始服務年份到 YesMa 網站")
    cfg = load_config(args.config)
    profile = cfg["profile"]
    row = load_caregiver(args.name)
    year = text(row.get("服務起始年"))
    if not year:
        raise SystemExit(f"{args.name} 的 D1 服務起始年是空的，不寫入網站")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headed)
        page = browser.new_page()
        login(page, row["手機"], cfg)
        open_page(page, profile["url"], cfg)
        site_name = page.locator(sel(profile["name"])).input_value()
        year_sel = sel(profile["start_year"])
        before = page.locator(year_sel).input_value()
        print(f"照護員：{site_name or args.name}")
        print(f"D1 服務起始年：{year}")
        print(f"網站何年開始服務（寫入前）：{before or '空白'}")
        if before == year:
            print("結果：網站已是同一年，不必儲存")
            browser.close()
            return
        page.select_option(year_sel, year)
        page.locator(sel(profile["save"])).click()
        page.wait_for_timeout(1500)
        dialog = page.inner_text("body")
        open_page(page, profile["url"], cfg)
        after = page.locator(year_sel).input_value()
        print(f"網站何年開始服務（寫入後）：{after or '空白'}")
        if after == year:
            print("結果：已寫入並核對成功")
        else:
            print("結果：儲存後網站值與 D1 不一致")
            if dialog:
                print(dialog[:300])
            raise SystemExit(1)
        browser.close()


if __name__ == "__main__":
    main()
