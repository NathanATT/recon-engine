"""Screenshot scorecard/index.html with headless Chromium (used by CI).

pip install playwright && playwright install chromium
python scripts/screenshot.py scorecard/index.html docs/scorecard.png
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(page_path: str, out: str) -> None:
    url = Path(page_path).resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1240, "height": 900}, device_scale_factor=2)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_selector("#rows tr")
        page.wait_for_timeout(800)  # let the charts finish animating
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=out, full_page=True)
        browser.close()
    if errors:
        sys.exit("page errors: " + "; ".join(errors))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
