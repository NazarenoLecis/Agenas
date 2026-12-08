"""Browser regression checks against a running copy of the healthcare dashboard."""

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8030/dashboard/sanita-italia/"


def chart(page, identifier):
    return page.locator(identifier).evaluate("node => ({data:node.data.map(t=>({x:t.x,y:t.y,name:t.name})),layout:{xaxis:node.layout.xaxis}})")


def select(page, identifier, value):
    page.locator(identifier).select_option(value)
    page.wait_for_timeout(300)


def main():
    results = []
    with sync_playwright() as engine:
        browser = engine.chromium.launch(channel="msedge", headless=True)
        for language, theme, width, height in [("it", "dark", 1440, 1000), ("en", "light", 390, 844)]:
            print("Browser check:", language, theme, width, flush=True)
            page = browser.new_page(viewport={"width": width, "height": height})
            page.set_default_timeout(90000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script("localStorage.setItem('theme','" + theme + "');")
            page.goto(URL + "?lang=" + language, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_function("document.querySelectorAll('.hi-system-card').length === 12", timeout=120000)
            try:
                page.wait_for_function("document.querySelector('#hiPneVolumeStructureChart').data && document.querySelector('#hiPneVolumeStructureChart').data.length > 0 && document.querySelector('#hs_digital_chart').data", timeout=120000)
            except Exception:
                print("Browser errors:", errors, "status:", page.locator("#hiStatus").inner_text(), flush=True)
                raise
            page.evaluate("document.documentElement.setAttribute('data-theme','" + theme + "')")
            page.wait_for_timeout(1200)
            assert not errors, errors
            for identifier in ["hs_expenditure_chart", "hs_financing_chart", "hs_workforce_chart", "hs_regional-workforce_chart", "hs_specialty_chart", "hs_concentration_chart", "hs_access_chart", "hs_avoidable_chart", "hs_screening_chart", "hs_lea_chart", "hs_community_chart", "hs_digital_chart"]:
                assert chart(page, "#" + identifier)["data"], identifier
            expenditure = chart(page, "#hs_expenditure_chart")
            assert len(expenditure["data"][0]["x"]) >= 4
            select(page, "#hs_expenditure_metric", "public_ppp_over65_index")
            select(page, "#hs_expenditure_geo", "IT")
            select(page, "#hs_expenditure_view", "series")
            index = chart(page, "#hs_expenditure_chart")
            assert index["layout"]["xaxis"]["type"] == "category"
            trace = index["data"][0]
            assert trace["y"][trace["x"].index("2000")] == 100
            select(page, "#hs_access_reason", "TXP")
            select(page, "#hs_access_income", "QU1")
            assert "TXP" in page.url and "QU1" in page.url
            select(page, "#hs_screening_metric", "screening_cervical_adherence")
            screening = chart(page, "#hs_screening_chart")["data"][0]
            italy = "Italy" if language == "en" else "Italia"
            assert screening["x"][screening["y"].index(italy)] == 43.5
            select(page, "#hs_lea_metric", "lea_district")
            lea = chart(page, "#hs_lea_chart")["data"][0]
            assert lea["x"][lea["y"].index("Calabria")] == 52
            select(page, "#hs_community_metric", "community_full")
            community = chart(page, "#hs_community_chart")["data"][0]
            assert community["x"][community["y"].index(italy)] == 1283
            select(page, "#hs_community_year", "2025")
            prior = chart(page, "#hs_community_chart")["data"][0]
            assert prior["x"][prior["y"].index(italy)] == 66
            select(page, "#hs_digital_metric", "fse_consent")
            digital = chart(page, "#hs_digital_chart")["data"][0]
            assert digital["x"][digital["y"].index("Sardegna")] == 32.2
            select(page, "#hiRegionalMapTopicFilter", "system")
            select(page, "#hiRegionalMapMetricFilter", "system_lea_district")
            assert chart(page, "#hiRegionalMapChart")["data"]
            page.wait_for_function("document.querySelector('#hiPneVolumeStructureChart').data && document.querySelector('#hiPneVolumeStructureChart').data.length > 0", timeout=120000)
            assert "Italia" not in chart(page, "#hiPneVolumeStructureChart")["data"][0].get("y", [])
            page.wait_for_timeout(500)
            assert not errors, errors
            for identifier in ["hs_expenditure", "hs_screening", "hs_digital"]:
                card = page.locator("#" + identifier)
                assert card.evaluate("node => node.getBoundingClientRect().width <= innerWidth"), identifier
                card.screenshot(path=str(ROOT / "outputs/reports" / (identifier + "_" + language + "_" + theme + ".png")))
            results.append(dict(language=language, theme=theme, viewport=[width,height], cards=12, errors=errors, passed=True))
            page.close()
        browser.close()
    path = ROOT / "outputs/reports/browser_validation.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
