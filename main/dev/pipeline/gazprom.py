"""Получение содержимого страниц Газпрома после выполнения JavaScript."""
import re
import sys


def render_page(url: str, *, detail: bool = False) -> str:
    from playwright.sync_api import Error, TimeoutError, sync_playwright

    try:
        with sync_playwright() as playwright:
            options = {"channel": "msedge"} if sys.platform == "win32" else {}
            browser = playwright.chromium.launch(**options)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=15_000)
            if detail:
                page.get_by_text(re.compile(r"Бишкекгаз|приостановлен[ао] подач", re.I)).first.wait_for(
                    timeout=10_000
                )
            else:
                page.locator('a[href*="/consumers/news/"]').first.wait_for(timeout=10_000)
                try:
                    page.wait_for_load_state("networkidle", timeout=4_000)
                except TimeoutError:
                    # Фоновые запросы могут продолжаться после загрузки списка.
                    pass
            return page.content()
    except Error as error:
        raise ValueError(f"Браузер не смог загрузить страницу Газпрома: {error.message}") from error
