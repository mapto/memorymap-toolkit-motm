"""Run axe and Pa11y accessibility checks against the deployed web app.

Scans the start page and the pages linked from its content area (by default the
text-only overview). Navigation menus are skipped. If the app is not reachable,
the script reports a skip and exits 0, so it can run whether or not
docker-compose is up.

Pa11y is a Node tool: run `npm install` in this directory once beforehand.

Usage:
    validate_webapp.py [<url>] [--no-recursion]

Arguments:
    <url>  Page to start from. Defaults to http://localhost:8000/it/text-only/.

Options:
    --no-recursion  Scan only the start page; do not follow links from it.
"""

import json
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from axe_playwright_python.sync_playwright import Axe
from docpie import docpie
from playwright.sync_api import Page, sync_playwright

DEFAULT_URL = "http://localhost:8000/it/text-only/"
PA11Y_BIN = Path(__file__).resolve().parent / "node_modules" / ".bin" / "pa11y"
SKIPPED_PREFIXES = (
    "/admin/",
    "/api/",
    "/i18n/",
    "/ckeditor/",
    "/__debug__/",
    "/static/",
    "/media/",
)
SKIPPED_EXTENSIONS = (".pdf", ".xlsx", ".csv", ".zip", ".jpg", ".png", ".mp3")
# Links inside the navbar, footer, or dropdown menus are not followed.
CONTENT_LINKS_JS = """
() => Array.from(document.querySelectorAll('a[href]'))
    .filter(a => !a.closest('nav, header, footer, .dropdown-menu'))
    .map(a => a.href)
"""


def is_reachable(url: str) -> bool:
    try:
        urllib.request.urlopen(url, timeout=5)
    except urllib.error.HTTPError:
        # The server answered, so the app is up even if this page errors.
        return True
    except OSError:
        return False
    return True


def linked_pages(page: Page, base: str, current: str) -> list[str]:
    origin = urllib.parse.urlsplit(base)
    found: list[str] = []
    for href in page.evaluate(CONTENT_LINKS_JS):
        parts = urllib.parse.urlsplit(href)
        if (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc):
            continue
        if parts.path.startswith(SKIPPED_PREFIXES):
            continue
        if parts.path.lower().endswith(SKIPPED_EXTENSIONS):
            continue
        url = parts._replace(fragment="").geturl()
        if url != current and url not in found:
            found.append(url)
    return found


def format_node(number: int, node: dict) -> list[str]:
    targets = ", ".join(
        " >>> ".join(t) if isinstance(t, list) else t for t in node["target"]
    )
    html = " ".join(node["html"].split())
    fix = node["failureSummary"].replace("\n", "\n" + " " * 12)
    return [
        f"    {number}) target: {targets}",
        f"       html:   {html}",
        f"       fix:    {fix}",
    ]


def format_violations(url: str, violations: list[dict]) -> str:
    lines = [f"{url}: {len(violations)} violation(s)"]
    for violation in violations:
        lines += [
            "",
            f"  [{violation['impact']}] {violation['id']}: {violation['help']}",
            f"    description: {violation['description']}",
            f"    docs:        {violation['helpUrl']}",
            f"    tags:        {', '.join(violation['tags'])}",
            f"    elements:    {len(violation['nodes'])}",
        ]
        for number, node in enumerate(violation["nodes"], start=1):
            lines += format_node(number, node)
    return "\n".join(lines)


def write_pa11y_config(directory: Path, chromium_path: str) -> Path:
    # Reuse the Chromium that Playwright already installed for axe.
    config = directory / "pa11y.json"
    config.write_text(
        json.dumps(
            {
                "timeout": 60000,
                "chromeLaunchConfig": {
                    "executablePath": chromium_path,
                    "args": ["--no-sandbox"],
                },
            }
        )
    )
    return config


def run_pa11y(url: str, config: Path) -> list[dict]:
    result = subprocess.run(
        [str(PA11Y_BIN), "--config", str(config), "--reporter", "json", url],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    # Pa11y exits 0 when there are no issues and 2 when it found some.
    if result.returncode not in (0, 2):
        raise RuntimeError(f"pa11y failed for {url}: {result.stderr.strip()}")
    return json.loads(result.stdout or "[]")


def format_pa11y_issues(url: str, issues: list[dict]) -> str:
    lines = [f"{url}: {len(issues)} pa11y issue(s)"]
    for issue in issues:
        lines += [
            "",
            f"  [{issue['type']}] {issue['code']}",
            f"    message:  {issue['message']}",
            f"    selector: {issue['selector']}",
            f"    context:  {' '.join(issue['context'].split())}",
        ]
    return "\n".join(lines)


def scan(page: Page, axe: Axe, url: str, pa11y_config: Path) -> int:
    page.goto(url)
    results = axe.run(page)
    if results.violations_count:
        print(format_violations(url, results.response["violations"]))
    else:
        print(f"{url}: 0 axe violation(s)")
    issues = run_pa11y(url, pa11y_config)
    if issues:
        print(format_pa11y_issues(url, issues))
    else:
        print(f"{url}: 0 pa11y issue(s)")
    return results.violations_count + len(issues)


def origin_of(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def main() -> int:
    args = docpie(__doc__)
    start = args["<url>"] or DEFAULT_URL
    base = origin_of(start)
    if not is_reachable(start):
        print(f"Skipping web app checks: {start} is not reachable.")
        return 0
    if not PA11Y_BIN.exists():
        print(f"Pa11y is not installed: run `npm install` in {PA11Y_BIN.parents[2]}.")
        return 1

    axe = Axe()
    with sync_playwright() as p, tempfile.TemporaryDirectory() as tmp:
        pa11y_config = write_pa11y_config(Path(tmp), p.chromium.executable_path)
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.goto(start)
            links = [] if args["--no-recursion"] else linked_pages(page, base, start)
            failing = [
                url
                for url in [start, *links]
                if scan(page, axe, url, pa11y_config)
            ]
        finally:
            browser.close()

    if failing:
        print(f"Accessibility violations found on {len(failing)} page(s).")
        return 1
    print(f"No accessibility violations on {1 + len(links)} page(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
