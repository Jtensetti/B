"""Render every accepted Preview web literal in the source suite in Chromium."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

EDITION = "0.39-preview"

# Same values and one required diagnostic as the original web tests.
# Bind expectations to the full literal, independently of changing line numbers.
EXPECTED = {
    "1385ef984bc88878091c565e032adf9556122f8ec9b94fe05ecef3390a44097d": ["1.0/0"],
    "f575170d668fdf13daf06e2bf06f9828a97b6b5c4798624a1a466b01fb494acf": ["2.0/6/[3,2.0,3]/3/4.0"],
    "e9d39b9e97164421239d23cfc23ebb04bb264e88cdc6f0b6e4d29b7c4135635e": ["one"],
    "8131a2ad19e4a2ea55836677f45fa850df2a617a49f6e0de6b2eb39c3344e65e": ["12.50"],
    "fbf4d1e7cec85a5f90ec3d7afd30619e22744f3b0af549fb09160b6067975e56": ["yes", "no"],
    "ce792e91f0ae7f486b2d02be740d9084fc0a7e9d23c72fab31c1286dd5b9e823": ['{"2": 1, "__proto__": 2, "1": 3}'],
    "ea6fb2a99cd7c8cb9c3d69030fc08ae9d141e622f5925ffb9d81058f56d905a3": [],
    "806713793bd9dad7802595ef4f05c050e6ecd7397e009195067233d91fa64b2a": ['2.67/20/{"net": 2}'],
    "4f143dd8bda6deb9151437a1bcb4458bf21bff01ce34b4e8b2b95673df81c7d8": ["-0.0"],
    "e4b60e48fd42d06db22c7082e1b3b2912fee4b6e00e1a4a75eb07c7bc47a55e1": ["3/3/3", "3/7/7", "3/10.0/10.0"],
    "a7c20b53e125720f2fd07d2d9abe1733adb3477f884985216ce7a03e918b31fb": ["correct"],
    "704c013d85a6837e6bd6419006d5a7a681f2959128c3e880ca547d1f01eb172b": ["/🐝/é/"],
    "21c87b18a344edb44a9e1012b7f731aebb993f1df4e35a601361646d5b93c6bc": ["correct"],
}


def render(browser, html):
    errors = []
    page = browser.new_page(offline=True)
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.set_content(html, wait_until="load")
        values = page.locator("#b-root .b-metric-value").all_text_contents()
        if not values and not errors:
            values = page.locator("#b-root > *").all_text_contents()
        if page.evaluate("typeof _act_raise_value === 'function'"):
            for _ in range(2):
                page.evaluate("_act_raise_value()")
                values.extend(page.locator("#b-root .b-metric-value").all_text_contents())
        return values, errors
    finally:
        page.close()


def replay(reader, chrome):
    from playwright.sync_api import sync_playwright
    sys.path.insert(0, reader)
    from b_lang import compiler
    from b_lang.lowering_web import WebLowerer
    from b_lang.types import BError
    compiler.USE_NEW_WORDS = True
    reports = {}
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=chrome)
        version = browser.version
        for source, location in json.load(sys.stdin).items():
            try:
                program = compiler.compile_b(source)
            except BError:
                continue
            if not any(s.op in {"style", "state", "action", "view"} for s in program.ir.statements):
                continue
            key = hashlib.sha256(source.encode()).hexdigest()
            expected = EXPECTED.get(key)
            report = reports[key] = dict(location=location, expected=expected, passed=False)
            try:
                values, errors = render(browser, WebLowerer().lower_web(program.optimized_ir))
            except Exception as error:
                report["failure"] = str(error)
                continue
            report.update(actual=values, errors=errors)
            if expected == []:
                report["passed"] = not values and len(errors) == 1 and "Int outside JavaScript exact range" in errors[0]
            else:
                report["passed"] = values == expected and not errors
        browser.close()
    missing = sorted(EXPECTED.keys() - reports.keys())
    print(json.dumps(dict(edition=EDITION, chromium=version, missing=missing, cases=reports), indent=2))
    return int(bool(missing) or not all(item["passed"] for item in reports.values()))


def main():
    from b_lang import editions
    from scripts.replay_native_source_cases import cases
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome:
        raise SystemExit("Install Chromium and Python Playwright for the web replay")
    with editions.host_reader(EDITION) as root:
        worker = [sys.executable, "-I", Path(__file__).resolve(), "--reader", root, chrome]
        return subprocess.run(worker, input=json.dumps(cases()).encode()).returncode


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--reader":
        raise SystemExit(replay(*sys.argv[2:]))
    raise SystemExit(main())
