"""Smoke-test the compiled, dependency-free Pollen gallery in Chromium."""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright


def verify(html, chromium, screenshot_dir=None):
    if screenshot_dir:
        screenshot_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True, args=["--no-sandbox"])
        for width, height in ((1440, 1000), (390, 844), (320, 740)):
            page = browser.new_page(viewport={"width": width, "height": height})
            errors, external = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda r: external.append(r.url) if r.url.startswith(("http:", "https:")) else None)
            page.goto(html.resolve().as_uri())
            assert page.get_by_role("heading", level=1).inner_text() == "A little louder."
            assert page.locator(".b-page").evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(254, 250, 246)"
            artwork = page.locator(".b-svg circle").first
            assert artwork.get_attribute("fill") == "#ffca42"
            if screenshot_dir and width == 1440:
                page.screenshot(path=screenshot_dir / "Bee-Pollen-Day.png", full_page=True)

            mode = page.get_by_label("Appearance")
            page.keyboard.press("Tab")
            assert mode.evaluate("el => document.activeElement === el")
            mode.select_option("After dark")
            assert mode.evaluate("el => document.activeElement === el")
            assert page.locator(".b-page").evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(25, 21, 35)"

            specimen = page.get_by_label("Specimen status")
            for label, colour in (("In progress", "#ecddff"), ("Ready", "#6ee5be"), ("Needs review", "#ff9db9")):
                specimen.focus()
                specimen.select_option(label)
                assert specimen.evaluate("el => document.activeElement === el")
                assert page.get_by_text(label, exact=True).last.inner_text() == label
                assert artwork.get_attribute("fill") == colour

            for control in (mode, specimen):
                assert control.bounding_box()["height"] >= 48
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert errors == [], errors
            assert external == [], external
            if screenshot_dir and width == 390:
                page.screenshot(path=screenshot_dir / "Bee-Pollen-Mobile.png", full_page=True)
            page.close()
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("--chromium")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    verify(args.html, args.chromium, args.screenshots)
    print("Pollen: three viewport widths, two themes, four labelled states, no network requests.")
