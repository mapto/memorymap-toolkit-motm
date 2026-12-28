"""Run axe accessibility checks against the deployed web app.

Scans the start page and the pages linked from its content area (by default the
text-only overview). Navigation menus are skipped. If the app is not reachable,
the script reports a skip and exits 0, so it can run whether or not
docker-compose is up.

Usage:
    validate_webapp.py [<url>] [--no-recursion]

Arguments:
    <url>  Page to start from. Defaults to http://localhost:8000/it/text-only/.

Options:
    --no-recursion  Scan only the start page; do not follow links from it.
"""

import sys
import urllib.error
import urllib.parse
import urllib.request

from axe_playwright_python.sync_playwright import Axe
from docpie import docpie
from playwright.sync_api import Page, sync_playwright

DEFAULT_URL = "http://localhost:8000/it/text-only/"
SKIPPED_PREFIXES = (
    "/admin/",
    "/api/",
    "/motm/api/",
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


def scan(page: Page, axe: Axe, url: str) -> int:
    page.goto(url)
    results = axe.run(page)
    if results.violations_count:
        print(format_violations(url, results.response["violations"]))
    else:
        print(f"{url}: 0 violation(s)")
    return results.violations_count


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

    axe = Axe()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.goto(start)
            links = [] if args["--no-recursion"] else linked_pages(page, base, start)
            failing = [url for url in [start, *links] if scan(page, axe, url)]
        finally:
            browser.close()

    if failing:
        print(f"Accessibility violations found on {len(failing)} page(s).")
        return 1
    print(f"No accessibility violations on {1 + len(links)} page(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
