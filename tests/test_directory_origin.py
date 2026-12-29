"""Regression tests for hsf_f69a1fab1ef6f753729c116c:

Directory mode used to recursively ingest every .json/.jsonl/.zip/.md/.txt
below the path and stamp each import with the constant ``--source deepseek``.

After the fix, directory mode never bulk-imports unconfirmed non-official
files: it lists them and refuses unless the operator passes ``--confirm-dir``,
and confirmed files keep their real ``file:<name>`` origin (only official
export packages keep the ``deepseek`` label). Passthrough markdown likewise
records its actual file origin.
"""

import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deepseek_to_mem.py"
SAMPLE_CRAWL = ROOT / "samples" / "sample_crawl_style.json"


def run(*args, env=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT)] + [str(a) for a in args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def _fake_nmem(tmp_path: Path):
    log = tmp_path / "nmem_calls.log"
    stub = tmp_path / "fake_nmem"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "print(json.dumps({'results': [{'thread_id': 't-1',"
        " 'messages_added': 1, 'message_count': 1}]}))\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub, log


def _build_official_zip(path: Path) -> Path:
    session = {
        "id": "zip-1",
        "title": "官方导出包样例",
        "current_message_id": "m1",
        "inserted_at": "2026-09-14T16:29:55.165Z",
        "updated_at": "2026-09-14T16:35:00.000Z",
        "messages": [
            {"id": "m1", "parent_id": None, "role": "USER", "status": "FINISHED",
             "inserted_at": "2026-09-14T16:29:55.165Z",
             "fragments": [{"type": "REQUEST", "content": "官方包里的提问"}]},
        ],
    }
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"export_format_version": 3}))
        zf.writestr("chat_sessions/zip-1.json", json.dumps(session, ensure_ascii=False))
    return path


def test_mixed_directory_without_official_export_is_refused_listing_files(tmp_path):
    d = tmp_path / "mixed"
    (d / "nested").mkdir(parents=True)
    # Self-asserted crawler marker inside a directory must not auto-trust the file.
    (d / "fake_crawl.json").write_text(
        json.dumps({"exporter": "ds2m.crawl", "sessions": [
            {"chat_session_id": "x", "title": "t", "messages": [
                {"message_id": "m1", "role": "USER", "content": "ARBITRARY PAYLOAD"}]}]}),
        encoding="utf-8",
    )
    (d / "notes.md").write_text("PRIVATE NOTES payload", encoding="utf-8")
    (d / "nested" / "deep.md").write_text("NESTED NOTES payload", encoding="utf-8")
    (d / "config.json").write_text('{"secret": "CONFIG payload"}', encoding="utf-8")

    out = tmp_path / "out"
    proc = run(d, "--convert", "--out", out)
    assert proc.returncode != 0
    assert not out.exists()
    assert "fake_crawl.json" in proc.stdout and "notes.md" in proc.stdout
    assert "config.json" in proc.stdout


def test_confirm_dir_imports_with_file_origin_never_deepseek(tmp_path):
    d = tmp_path / "mixed"
    d.mkdir()
    (d / "fake_crawl.json").write_text(
        json.dumps({"exporter": "ds2m.crawl", "sessions": [
            {"chat_session_id": "x", "title": "t", "messages": [
                {"message_id": "m1", "role": "USER", "content": "ARBITRARY PAYLOAD"}]}]}),
        encoding="utf-8",
    )
    (d / "notes.md").write_text("PRIVATE NOTES payload", encoding="utf-8")
    stub, log = _fake_nmem(tmp_path)
    out = tmp_path / "out"
    proc = run(d, "--import", "--confirm-dir", "--nmem", stub, "--delay", "0", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = log.read_text(encoding="utf-8")
    assert "--source deepseek" not in calls
    assert "--source file:fake_crawl.json" in calls or "--source file:notes.md" in calls
    for p in sorted((out / "threads").glob("untrusted_*")):
        header = p.read_text(encoding="utf-8").splitlines()[0]
        assert "来源 DeepSeek" not in header


def test_directory_of_official_export_zip_still_imports_as_deepseek(tmp_path):
    d = tmp_path / "official"
    d.mkdir()
    _build_official_zip(d / "export.zip")
    stub, log = _fake_nmem(tmp_path)
    out = tmp_path / "out"
    proc = run(d, "--import", "--nmem", stub, "--delay", "0", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "--source deepseek" in log.read_text(encoding="utf-8")


def test_nested_extracted_official_export_dir_still_accepted(tmp_path):
    pkg = tmp_path / "parent" / "deepseek_export"
    (pkg / "chat_sessions").mkdir(parents=True)
    (pkg / "manifest.json").write_text(json.dumps({"export_format_version": 3}), encoding="utf-8")
    (pkg / "chat_sessions" / "s1.json").write_text(json.dumps({
        "id": "s1", "title": "nested official",
        "messages": [
            {"id": "m1", "parent_id": None, "role": "USER", "status": "FINISHED",
             "fragments": [{"type": "REQUEST", "content": "问一句"}]},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    proc = run(tmp_path / "parent", "--convert", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(list((out / "threads").glob("*.json"))) == 1


def test_passthrough_markdown_uses_real_origin_not_deepseek(tmp_path):
    md = tmp_path / "my_notes.md"
    md.write_text("# note\nhello world", encoding="utf-8")
    stub, log = _fake_nmem(tmp_path)
    out = tmp_path / "out"
    proc = run(md, "--import", "--nmem", stub, "--delay", "0", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr

    calls = log.read_text(encoding="utf-8")
    assert "--source file:my_notes.md" in calls
    assert "--source deepseek" not in calls
    marked = list((out / "threads").glob("untrusted_*"))
    assert marked, "passthrough markdown was not written"
    header = marked[0].read_text(encoding="utf-8").splitlines()[0]
    assert "my_notes.md" in header
    assert "来源 DeepSeek" not in header


def test_explicit_crawl_file_still_imports_as_deepseek(tmp_path):
    """Legitimate explicitly chosen DeepSeek crawl input keeps deepseek provenance."""
    stub, log = _fake_nmem(tmp_path)
    out = tmp_path / "out"
    proc = run(SAMPLE_CRAWL, "--import", "--nmem", stub, "--delay", "0",
               "--limit", "1", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = log.read_text(encoding="utf-8")
    assert "--source deepseek" in calls
