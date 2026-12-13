"""Every committed test file must be collected by the CI command for its kind.

A test outside the directory a runner is pointed at, or filtered out by a
narrowed Playwright ``testMatch``, never runs while CI stays green.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import ROOT

SKIPPED_DIRECTORIES = {"node_modules", ".venv", ".next", ".git", ".playwright", ".npm-cache"}

# (test file naming, directory the CI runner collects, CI command file, command)
REACH = [
    ("test_*.py", "tests/api", "Makefile", "pytest tests/api"),
    (
        "*.spec.ts",
        "tests/browser",
        "package.json",
        "playwright test --config tests/browser/playwright.config.ts",
    ),
    (
        "*.test.ts",
        "tests/browser",
        "package.json",
        "playwright test --config tests/browser/playwright.config.ts",
    ),
]


def _committed(pattern: str) -> Iterator[Path]:
    for directory, subdirectories, _ in os.walk(ROOT):
        subdirectories[:] = [name for name in subdirectories if name not in SKIPPED_DIRECTORIES]
        yield from Path(directory).glob(pattern)


@pytest.mark.parametrize(("pattern", "collected_root", "command_file", "command"), REACH)
def test_every_test_file_sits_where_its_ci_runner_collects(
    pattern: str, collected_root: str, command_file: str, command: str
) -> None:
    assert command in (ROOT / command_file).read_text(encoding="utf-8")
    unreached = sorted(
        path.relative_to(ROOT).as_posix()
        for path in _committed(pattern)
        if not path.is_relative_to(ROOT / collected_root)
    )
    assert unreached == []


def test_playwright_config_collects_every_spec_in_its_directory() -> None:
    config = (ROOT / "tests/browser/playwright.config.ts").read_text(encoding="utf-8")
    assert 'testDir: "."' in config
    assert "testMatch" not in config
    assert "testIgnore" not in config
