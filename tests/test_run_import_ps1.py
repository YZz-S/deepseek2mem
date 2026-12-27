"""Regression tests for the Windows wrapper's import-source selection boundary.

Run only where PowerShell is available; skipped elsewhere. The wrapper itself is
exercised as a black box, matching how users invoke it.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "run_import.ps1"
SAMPLE = ROOT / "samples" / "sample_crawl_style.json"
PWSH = shutil.which("pwsh") or shutil.which("powershell")

pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell is not installed")


def run_wrapper(*args):
    return subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(SCRIPT), *[str(a) for a in args]],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


@pytest.mark.parametrize("mode", ["import", "convert"])
def test_mutating_modes_refuse_auto_selected_file(tmp_path, mode):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    decoy = downloads / "deepseek_crawl_2026-12-22.json"
    decoy.write_text('{"decoy": true}', encoding="utf-8")

    proc = run_wrapper("-Mode", mode, "-SearchPath", downloads)
    out = proc.stdout + proc.stderr

    assert proc.returncode != 0
    assert "requires an explicit -File" in out
    assert "Using:" not in out
    assert "python " not in out


def test_inspect_still_auto_finds_candidate(tmp_path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "deepseek_crawl_2026-12-22.json").write_text(
        SAMPLE.read_text(encoding="utf-8"), encoding="utf-8"
    )

    proc = run_wrapper("-Mode", "inspect", "-SearchPath", downloads)
    out = proc.stdout + proc.stderr

    assert proc.returncode == 0, out
    assert "Using:" in out
    assert "deepseek_crawl_2026-12-22.json" in out


def test_explicit_file_still_reaches_cli():
    proc = run_wrapper("-Mode", "import", "-File", SAMPLE, "-DryRun")
    out = proc.stdout + proc.stderr

    assert proc.returncode == 0, out
    assert "python " in out
    assert "--dry-run" in out
