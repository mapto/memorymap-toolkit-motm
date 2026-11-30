"""Every source module stays within the configured line limit.

Ruff has no module-length rule, so the limit lives in ``pyproject.toml`` under
``[tool.pylint.format]`` and this test enforces it. Test files are exempt.
"""

import tomllib
from pathlib import Path

IMPORT_DIR = Path(__file__).resolve().parent.parent
EXCLUDED_DIRS = {"tests", "tmp", "node_modules"}


def _max_module_lines() -> int:
    config = tomllib.loads((IMPORT_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    return config["tool"]["pylint"]["format"]["max-module-lines"]


def _source_modules() -> list[Path]:
    return sorted(
        path
        for path in IMPORT_DIR.rglob("*.py")
        if not any(
            part in EXCLUDED_DIRS or part.startswith(".")
            for part in path.relative_to(IMPORT_DIR).parts
        )
    )


def test_source_modules_stay_within_the_line_limit():
    limit = _max_module_lines()

    line_counts = {
        str(path.relative_to(IMPORT_DIR)): len(
            path.read_text(encoding="utf-8").splitlines()
        )
        for path in _source_modules()
    }

    assert limit == 500
    assert line_counts
    assert {name: lines for name, lines in line_counts.items() if lines > limit} == {}
