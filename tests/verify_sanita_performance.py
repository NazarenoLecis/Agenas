"""Compare browser readiness with the repository baseline on local data."""

import json
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEBSITE = ROOT.parent / "NazarenoLecis.github.io"
URL = "http://127.0.0.1:8030/dashboard/sanita-italia/"


def baseline_file(path):
    return subprocess.run(["git", "show", "HEAD:" + path], cwd=WEBSITE, check=True, capture_output=True).stdout


def main():
    results = []
    paths = ["dashboard/sanita-italia/index.html", "assets/sanita-italia-dashboard.js", "assets/sanita-italia-dashboard.css", "data/sanita-italia/dashboard.json"]
    baseline = {path:baseline_file(path) for path in paths}
    baseline_path = WEBSITE / "data/sanita-italia/.baseline-audit.json"
    baseline_path.write_bytes(baseline[paths[-1]])
    with sync_playwright() as engine:
        browser = engine.chromium.launch(channel="msedge", headless=True)
        for version in ["baseline", "updated"]:
            page = browser.new_page(viewport={"width":1440,"height":900})

            def route_request(route):
                parsed = urlparse(route.request.url)
                path = parsed.path.lstrip("/")
                if path == "dashboard/sanita-italia/":
                    path += "index.html"
                if version == "baseline" and path in baseline:
                    if path.endswith("dashboard.json"):
                        route.fulfill(status=302, headers={"Location":"/data/sanita-italia/.baseline-audit.json"})
                    else:
                        route.fulfill(body=baseline[path], content_type="text/javascript" if path.endswith(".js") else "text/css" if path.endswith(".css") else "text/html")
                elif parsed.hostname == "data.nazarenolecis.com" and path.startswith("sanita-italia/"):
                    route.fulfill(path=str(WEBSITE / "data" / path), content_type="application/json", headers={"Access-Control-Allow-Origin":"*"})
                else:
                    route.continue_()

            page.route("**/*", route_request)
            start = time.perf_counter()
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_function("document.querySelector('#hiPneVolumeStructureChart').data && document.querySelector('#hiPneVolumeStructureChart').data.length > 0", timeout=120000)
            duration = round(time.perf_counter() - start, 2)
            print(version, duration, flush=True)
            results.append(dict(version=version, main_chart_ready_seconds=duration, main_json_bytes=len(baseline[paths[-1]]) if version == "baseline" else (WEBSITE / paths[-1]).stat().st_size))
            page.close()
        browser.close()
    baseline_path.unlink()
    (ROOT / "outputs/reports/browser_performance.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
