"""Regression tests for stamp_existing.py state-file entry handling.

Black-box: invoke the CLI the way users do. Covers malformed state entries
(scalar/list values, non-string thread ids), normal state handling, and
per-item checkpoint persistence across an interrupted run.
"""

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "stamp_existing.py"
sys.path.insert(0, str(ROOT))
import deepseek_to_mem as d2m  # noqa: E402


def stamp_key(session_id: str, title: str) -> str:
    # One user + one assistant message, plus the injected system header.
    parts = (session_id, title, 3)
    return hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def stamp_digest(title: str, question: str = "问题", answer: str = "回答") -> str:
    return d2m.payload_digest(
        {
            "title": title,
            "messages": [
                {"role": "user", "content": question},
                {"role": "assistant", "content": answer},
            ],
        }
    )


def build_export_zip(path: Path, sessions, file_names=None):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"export_format_version": 3}))
        for idx, (session_id, title) in enumerate(sessions):
            question, answer = ("问题", "回答")
            session = {
                "id": session_id,
                "title": title,
                "pinned": False,
                "inserted_at": "2026-09-14T16:29:55.165Z",
                "updated_at": "2026-09-14T16:35:00.000Z",
                "messages": [
                    {
                        "id": "m1",
                        "parent_id": None,
                        "role": "USER",
                        "status": "FINISHED",
                        "inserted_at": "2026-09-14T16:29:55.165Z",
                        "fragments": [{"type": "REQUEST", "content": question}],
                    },
                    {
                        "id": "m2",
                        "parent_id": "m1",
                        "role": "ASSISTANT",
                        "status": "FINISHED",
                        "inserted_at": "2026-09-14T16:30:10.000Z",
                        "fragments": [{"type": "RESPONSE", "content": answer}],
                    },
                ],
            }
            member = file_names[idx] if file_names else f"chat_sessions/{session_id}.json"
            zf.writestr(member, json.dumps(session, ensure_ascii=False))
    return path


def build_custom_export_zip(path: Path, specs):
    """specs: list of (member_name, session_id, title, question, answer)."""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"export_format_version": 3}))
        for member_name, session_id, title, question, answer in specs:
            session = {
                "id": session_id,
                "title": title,
                "pinned": False,
                "inserted_at": "2026-09-14T16:29:55.165Z",
                "updated_at": "2026-09-14T16:35:00.000Z",
                "messages": [
                    {
                        "id": "m1",
                        "parent_id": None,
                        "role": "USER",
                        "status": "FINISHED",
                        "inserted_at": "2026-09-14T16:29:55.165Z",
                        "fragments": [{"type": "REQUEST", "content": question}],
                    },
                    {
                        "id": "m2",
                        "parent_id": "m1",
                        "role": "ASSISTANT",
                        "status": "FINISHED",
                        "inserted_at": "2026-09-14T16:30:10.000Z",
                        "fragments": [{"type": "RESPONSE", "content": answer}],
                    },
                ],
            }
            zf.writestr(member_name, json.dumps(session, ensure_ascii=False))
    return path


def run_stamp(*args, env=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT)] + [str(a) for a in args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def test_non_object_import_state_entry_reported_and_run_continues(tmp_path):
    """Original trigger: a scalar state entry must not raise AttributeError."""
    zip_path = build_export_zip(tmp_path / "export.zip", [("state-scalar", "标量状态条目")])
    key = stamp_key("state-scalar", "标量状态条目")
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(json.dumps({key: 123}), encoding="utf-8")

    proc = run_stamp(zip_path, "--out", out, "--dry-run")
    combined = proc.stdout + proc.stderr

    assert proc.returncode == 0, combined
    assert "Traceback" not in combined
    assert "非对象条目 1 条" in proc.stdout
    assert "没有需要补的会话" in proc.stdout


def test_non_object_stamp_state_entry_skipped_and_valid_import_still_stamps(tmp_path):
    """Alternate representation: a list value in stamp_state.json is skipped."""
    zip_path = build_export_zip(tmp_path / "export.zip", [("done-list", "完成状态列表")])
    key = stamp_key("done-list", "完成状态列表")
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(
        json.dumps({key: {"thread_id": "thread-1", "digest": stamp_digest("完成状态列表")}}),
        encoding="utf-8",
    )
    (out / "stamp_state.json").write_text(json.dumps({key: ["not", "object"]}), encoding="utf-8")

    proc = run_stamp(zip_path, "--out", out, "--dry-run")
    combined = proc.stdout + proc.stderr

    assert proc.returncode == 0, combined
    assert "Traceback" not in combined
    assert "非对象条目 1 条" in proc.stdout
    assert "待补 1" in proc.stdout


@pytest.mark.parametrize(
    "bad_tid",
    [42, None, "", "   ", "--help", "abc\x00def", "line\nbreak", "x" * 300],
)
def test_malformed_thread_id_is_skipped_without_crash(tmp_path, bad_tid):
    """A dict-shaped entry with an unsafe thread_id value is also rejected."""
    zip_path = build_export_zip(tmp_path / "export.zip", [("bad-tid", "线程号非法")])
    key = stamp_key("bad-tid", "线程号非法")
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(
        json.dumps({key: {"thread_id": bad_tid}}), encoding="utf-8"
    )

    proc = run_stamp(zip_path, "--out", out, "--dry-run")
    combined = proc.stdout + proc.stderr

    assert proc.returncode == 0, combined
    assert "Traceback" not in combined
    assert "待补 0" in proc.stdout
    assert "找不到导入记录 1" in proc.stdout


def test_valid_state_entries_still_skip_done_and_queue_new(tmp_path):
    """Legitimate state files behave as before."""
    zip_path = build_export_zip(
        tmp_path / "export.zip", [("ok-done", "已完成会话"), ("todo-one", "待补会话")]
    )
    done_key = stamp_key("ok-done", "已完成会话")
    todo_key = stamp_key("todo-one", "待补会话")
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(
        json.dumps(
            {
                done_key: {"thread_id": "thread-done", "digest": stamp_digest("已完成会话")},
                todo_key: {"thread_id": "thread-todo", "digest": stamp_digest("待补会话")},
            }
        ),
        encoding="utf-8",
    )
    (out / "stamp_state.json").write_text(
        json.dumps({done_key: {"status": "ok", "thread_id": "thread-done"}}),
        encoding="utf-8",
    )

    proc = run_stamp(zip_path, "--out", out, "--dry-run")
    combined = proc.stdout + proc.stderr

    assert proc.returncode == 0, combined
    assert "非对象条目" not in proc.stdout
    assert "待补 1" in proc.stdout
    assert "已补过跳过 1" in proc.stdout
    assert "待补会话" in proc.stdout


def test_lone_surrogate_in_state_title_does_not_crash_checkpoint(tmp_path):
    """A valid dict entry with a lone surrogate must not break UTF-8 serialization."""
    zip_path = build_export_zip(tmp_path / "export.zip", [("surrogate", "正常标题")])
    key = stamp_key("surrogate", "正常标题")
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(
        json.dumps({key: {"thread_id": "thread-1", "digest": stamp_digest("正常标题")}}),
        encoding="utf-8",
    )
    (out / "stamp_state.json").write_text(
        json.dumps({"other": {"status": "ok", "title": "\ud800"}}), encoding="utf-8"
    )

    fake_nmem = tmp_path / "nmem"
    fake_nmem.write_text(
        "#!/usr/bin/env python3\n"
        "import json\n"
        "print(json.dumps({'ok': True}))\n",
        encoding="utf-8",
    )
    fake_nmem.chmod(0o755)

    proc = run_stamp(zip_path, "--out", out, "--delay", "0", "--nmem", fake_nmem)
    combined = proc.stdout + proc.stderr

    assert proc.returncode == 0, combined
    assert "Traceback" not in combined
    saved = json.loads((out / "stamp_state.json").read_text(encoding="utf-8"))
    assert saved[key]["status"] == "ok"
    assert "other" in saved
    assert not (out / "stamp_state.json.tmp").exists()


def test_progress_written_per_item_and_resumes_after_interruption(tmp_path):
    """A killed run keeps completed stamps recorded, and the rerun resumes."""
    zip_path = build_export_zip(
        tmp_path / "export.zip", [("resume-1", "恢复会话一"), ("resume-2", "恢复会话二")]
    )
    key1 = stamp_key("resume-1", "恢复会话一")
    key2 = stamp_key("resume-2", "恢复会话二")
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(
        json.dumps(
            {
                key1: {"thread_id": "t1", "digest": stamp_digest("恢复会话一")},
                key2: {"thread_id": "t2", "digest": stamp_digest("恢复会话二")},
            }
        ),
        encoding="utf-8",
    )

    fake_nmem = tmp_path / "nmem"
    fake_nmem.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, signal, sys\n"
        "counter = os.environ[\"FAKE_NMEM_COUNTER\"]\n"
        "n = 0\n"
        "if os.path.exists(counter):\n"
        "    n = int(open(counter).read().strip() or 0)\n"
        "n += 1\n"
        "open(counter, \"w\").write(str(n))\n"
        "kill_on = os.environ.get(\"FAKE_NMEM_KILL_ON\")\n"
        "if kill_on and n == int(kill_on):\n"
        "    os.kill(os.getppid(), signal.SIGKILL)\n"
        "    sys.exit(137)\n"
        "print(json.dumps({\"ok\": True}))\n",
        encoding="utf-8",
    )
    fake_nmem.chmod(0o755)

    counter = tmp_path / "calls"
    env = os.environ.copy()
    env["FAKE_NMEM_COUNTER"] = str(counter)
    env["FAKE_NMEM_KILL_ON"] = "2"

    first = run_stamp(zip_path, "--out", out, "--delay", "0", "--nmem", fake_nmem, env=env)
    assert first.returncode != 0
    state_file = out / "stamp_state.json"
    assert state_file.exists(), first.stdout + first.stderr
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    assert len(saved) == 1
    assert next(iter(saved.values()))["status"] == "ok"

    env2 = os.environ.copy()
    env2["FAKE_NMEM_COUNTER"] = str(counter)
    second = run_stamp(zip_path, "--out", out, "--delay", "0", "--nmem", fake_nmem, env=env2)
    assert second.returncode == 0, second.stdout + second.stderr
    assert "待补 1" in second.stdout
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    assert len(saved) == 2
    assert all(v["status"] == "ok" for v in saved.values())


# ------------------------------------------------- content-bound identity


def test_edited_export_content_mismatch_is_unmatched_and_not_stamped(tmp_path):
    """Original attack: same id/title/count, changed body must not reach append."""
    zip_path = build_custom_export_zip(
        tmp_path / "edited.zip",
        [("chat_sessions/edited.json", "sess-1", "同标题", "被改过的问题", "被改过的回答")],
    )
    key = stamp_key("sess-1", "同标题")
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(
        json.dumps({key: {"thread_id": "thread-legit", "digest": stamp_digest("同标题")}}),
        encoding="utf-8",
    )

    proc = run_stamp(zip_path, "--out", out, "--dry-run")
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0, combined
    assert "待补 0" in proc.stdout
    assert "找不到导入记录 1" in proc.stdout

    calls = tmp_path / "calls"
    fake_nmem = tmp_path / "nmem"
    fake_nmem.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os\n"
        "open(os.environ['CALLS'], 'a').write(' '.join(__import__('sys').argv[1:]) + '\\n')\n"
        "print(json.dumps({'ok': True}))\n",
        encoding="utf-8",
    )
    fake_nmem.chmod(0o755)
    env = os.environ.copy()
    env["CALLS"] = str(calls)
    proc2 = run_stamp(zip_path, "--out", out, "--delay", "0", "--nmem", fake_nmem, env=env)
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    assert not calls.exists(), "no nmem append must happen for mismatched content"


def test_legacy_entry_with_converted_thread_file_matches_only_same_content(tmp_path):
    """Legacy state without digest is verified against the converted thread file."""
    zip_path = build_export_zip(tmp_path / "export.zip", [("legacy-1", "旧记录会话")])
    key = stamp_key("legacy-1", "旧记录会话")
    out = tmp_path / "out"
    (out / "threads").mkdir(parents=True)
    original = {
        "title": "旧记录会话",
        "messages": [
            {"role": "system", "content": "header"},
            {"role": "user", "content": "问题"},
            {"role": "assistant", "content": "回答"},
        ],
    }
    (out / "threads" / f"旧记录会话_{key}.json").write_text(
        json.dumps(original, ensure_ascii=False), encoding="utf-8"
    )
    (out / "import_state.json").write_text(
        json.dumps({key: {"thread_id": "thread-legacy"}}), encoding="utf-8"
    )

    ok = run_stamp(zip_path, "--out", out, "--dry-run")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "待补 1" in ok.stdout

    edited = build_custom_export_zip(
        tmp_path / "edited.zip",
        [("chat_sessions/legacy-1.json", "legacy-1", "旧记录会话", "改过的问题", "回答")],
    )
    bad = run_stamp(edited, "--out", out, "--dry-run")
    assert bad.returncode == 0, bad.stdout + bad.stderr
    assert "待补 0" in bad.stdout
    assert "找不到导入记录 1" in bad.stdout


def test_matching_content_still_stamps_exactly_once(tmp_path):
    """Positive control through the same boundary: digest match stamps once."""
    zip_path = build_export_zip(tmp_path / "export.zip", [("match-1", "匹配会话")])
    key = stamp_key("match-1", "匹配会话")
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(
        json.dumps({key: {"thread_id": "thread-match", "digest": stamp_digest("匹配会话")}}),
        encoding="utf-8",
    )
    calls = tmp_path / "calls"
    fake_nmem = tmp_path / "nmem"
    fake_nmem.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "open(os.environ['CALLS'], 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "print(json.dumps({'ok': True}))\n",
        encoding="utf-8",
    )
    fake_nmem.chmod(0o755)
    env = os.environ.copy()
    env["CALLS"] = str(calls)

    first = run_stamp(zip_path, "--out", out, "--delay", "0", "--nmem", fake_nmem, env=env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert "补时间成功 1" in first.stdout
    assert len(calls.read_text(encoding="utf-8").splitlines()) == 1
    assert "thread-match" in calls.read_text(encoding="utf-8")

    second = run_stamp(zip_path, "--out", out, "--delay", "0", "--nmem", fake_nmem, env=env)
    assert second.returncode == 0, second.stdout + second.stderr
    assert "已补过跳过 1" in second.stdout
    assert len(calls.read_text(encoding="utf-8").splitlines()) == 1


def test_two_sessions_same_id_title_count_keep_separate_state_entries(tmp_path):
    """Colliding id/title/count with different content must not overwrite state."""
    zip_path = build_custom_export_zip(
        tmp_path / "collide.zip",
        [
            ("chat_sessions/dup_a.json", "dup", "同标题", "问题甲", "回答甲"),
            ("chat_sessions/dup_b.json", "dup", "同标题", "问题乙", "回答乙"),
        ],
    )
    out = tmp_path / "out"
    calls = tmp_path / "calls"
    fake_nmem = tmp_path / "nmem"
    fake_nmem.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os\n"
        "p = os.environ['COUNTER']\n"
        "n = int(open(p).read()) if os.path.exists(p) else 0\n"
        "n += 1\n"
        "open(p, 'w').write(str(n))\n"
        "print(json.dumps({'results': [{'thread_id': f'tid-{n}', 'messages_added': 2, 'message_count': 2}]}))\n",
        encoding="utf-8",
    )
    fake_nmem.chmod(0o755)
    env = os.environ.copy()
    env["COUNTER"] = str(calls)
    proc = subprocess.run(
        [sys.executable, str(ROOT / "deepseek_to_mem.py"), str(zip_path), "--import",
         "--out", str(out), "--delay", "0", "--nmem", str(fake_nmem)],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "完成：导入 2" in proc.stdout
    state = json.loads((out / "import_state.json").read_text(encoding="utf-8"))
    assert len(state) == 2
    assert {v["thread_id"] for v in state.values()} == {"tid-1", "tid-2"}
    assert len({v["digest"] for v in state.values()}) == 2
