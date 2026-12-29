"""黑盒测试：只调用 CLI，不 import 被测模块，和用户实际用法一致。

覆盖三类输入（crawl 风格 / ChatGPT 风格 / 官方导出 zip），以及
--inspect、--convert、--limit、--stamp、--include-think、--attachments、
--dry-run 零写入这几条最容易被改坏的行为。
"""

import json
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deepseek_to_mem.py"
SAMPLES = ROOT / "samples"


def run(*args, cwd=None, env=None):
    """跑一次 CLI，返回 CompletedProcess（stdout/stderr 用 UTF-8 解出来）。"""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)] + [str(a) for a in args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return proc


def read_threads(out_dir: Path):
    files = sorted((out_dir / "threads").glob("*.json"))
    return [json.loads(p.read_text(encoding="utf-8")) for p in files]


def build_official_zip(path: Path) -> Path:
    """按官方导出包（export_format_version=3）的真实结构造一个最小样例。"""
    session = {
        "id": "zip-1",
        "title": "官方导出包样例",
        "pinned": False,
        "current_message_id": "m3",
        "inserted_at": "2026-09-14T16:29:55.165Z",
        "updated_at": "2026-09-14T16:35:00.000Z",
        "messages": [
            {
                "id": "m1",
                "parent_id": None,
                "role": "USER",
                "status": "FINISHED",
                "inserted_at": "2026-09-14T16:29:55.165Z",
                "fragments": [{"type": "REQUEST", "content": "官方包里的提问"}],
            },
            {
                "id": "m2",
                "parent_id": "m1",
                "role": "ASSISTANT",
                "status": "FINISHED",
                "inserted_at": "2026-09-14T16:30:10.000Z",
                "fragments": [
                    {"type": "THINK", "content": "这是一段模型思考过程"},
                    {"type": "RESPONSE", "content": "回答正文"},
                ],
            },
            {
                "id": "m3",
                "parent_id": "m2",
                "role": "USER",
                "status": "FINISHED",
                "inserted_at": "2026-09-14T16:34:00.000Z",
                "fragments": [
                    {
                        "type": "FILE",
                        "files": [{"file_name": "pic.png", "is_image": True}],
                    }
                ],
            },
        ],
    }
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"export_format_version": 3}))
        zf.writestr("user.json", json.dumps({"id": "example"}))
        zf.writestr(
            "chat_session_index.json",
            json.dumps([{"id": "zip-1", "title": "官方导出包样例"}]),
        )
        zf.writestr("chat_sessions/zip-1.json", json.dumps(session, ensure_ascii=False))
        zf.writestr("chat_sessions/zip-1_files/pic.png", b"\x89PNG\r\n\x1a\nfake")
    return path


# --------------------------------------------------------------- samples

@pytest.mark.parametrize("name", sorted(p.name for p in SAMPLES.glob("*.json")))
def test_inspect_every_sample(name, tmp_path):
    """每个样例都能被 --inspect 识别，且不做任何写入。"""
    proc = run(SAMPLES / name, "--inspect", "--out", tmp_path / "out")
    assert proc.returncode == 0, proc.stderr
    assert "结构" in proc.stdout and "[inspect] 完成" in proc.stdout
    assert not (tmp_path / "out").exists()


def test_convert_produces_one_file_per_session(tmp_path):
    out = tmp_path / "out"
    proc = run(SAMPLES / "sample_crawl_style.json", "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr

    threads = read_threads(out)
    assert len(threads) == 2
    for t in threads:
        assert t["title"]
        assert isinstance(t["messages"], list) and t["messages"]
        for m in t["messages"]:
            assert m["role"] in {"user", "assistant", "system"}
            assert m["content"].strip()


def test_output_is_utf8_without_bom(tmp_path):
    """Mem 读带 BOM 的 JSON 会报错，所以输出必须是无 BOM 的 UTF-8。"""
    out = tmp_path / "out"
    assert run(SAMPLES / "sample_crawl_style.json", "--convert", "--out", out).returncode == 0
    for p in (out / "threads").glob("*.json"):
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf")
        raw.decode("utf-8")


def test_limit_keeps_first_n(tmp_path):
    out = tmp_path / "out"
    proc = run(SAMPLES / "sample_crawl_style.json", "--convert", "--limit", "1", "--out", out)
    assert proc.returncode == 0, proc.stderr
    assert len(read_threads(out)) == 1


def test_dry_run_writes_nothing(tmp_path):
    """--dry-run 必须是零写入：不建目录、不落转换文件。"""
    out = tmp_path / "dry"
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--dry-run", "--out", out)
    assert proc.returncode == 0, proc.stderr
    assert "dry-run" in proc.stdout
    assert not out.exists()


def test_dry_run_does_not_require_nmem(tmp_path):
    """没装 Mem / PATH 里找不到 nmem 时，--dry-run 也要能跑。"""
    import os

    env = dict(os.environ)
    env["PATH"] = str(tmp_path / "empty-bin")   # 制造一个找不到 nmem 的环境
    env.pop("LOCALAPPDATA", None)
    out = tmp_path / "dry2"
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--dry-run", "--out", out, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "找不到 nmem" not in (proc.stdout + proc.stderr)
    assert not out.exists()


def test_import_without_nmem_fails_with_hint(tmp_path):
    """真导入时找不到 nmem 应该直接报错退出，而不是写出半截数据。"""
    import os

    env = dict(os.environ)
    env["PATH"] = str(tmp_path / "empty-bin")
    env.pop("LOCALAPPDATA", None)
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--out", tmp_path / "imp", env=env)
    assert proc.returncode != 0
    assert "找不到 nmem" in (proc.stdout + proc.stderr)


# --------------------------------------------------------- official zip

def test_official_zip_inspect(tmp_path):
    zp = build_official_zip(tmp_path / "export.zip")
    proc = run(zp, "--inspect")
    assert proc.returncode == 0, proc.stderr
    assert "官方导出包" in proc.stdout
    assert "REQUEST" in proc.stdout  # 片段类型统计


def test_official_zip_convert_default_excludes_think_and_attachments(tmp_path):
    zp = build_official_zip(tmp_path / "export.zip")
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr

    threads = read_threads(out)
    assert len(threads) == 1
    body = "\n".join(m["content"] for m in threads[0]["messages"])
    assert "官方包里的提问" in body
    assert "回答正文" in body
    assert "这是一段模型思考过程" not in body           # THINK 默认不写
    assert "[用户附件] 图片: pic.png" in body            # FILE 片段保留为一行占位
    assert not (out / "attachments").exists()            # 不加 --attachments 不解包


def test_official_zip_include_think(tmp_path):
    zp = build_official_zip(tmp_path / "export.zip")
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--include-think", "--out", out)
    assert proc.returncode == 0, proc.stderr
    body = "\n".join(m["content"] for m in read_threads(out)[0]["messages"])
    assert "这是一段模型思考过程" in body


def test_official_zip_attachments_extracted(tmp_path):
    zp = build_official_zip(tmp_path / "export.zip")
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--attachments", "--out", out)
    assert proc.returncode == 0, proc.stderr
    assert (out / "attachments" / "pic.png").exists()


def test_stamp_inserts_system_message_first(tmp_path):
    zp = build_official_zip(tmp_path / "export.zip")
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--stamp", "--out", out)
    assert proc.returncode == 0, proc.stderr
    msgs = read_threads(out)[0]["messages"]
    assert msgs[0]["role"] == "system"
    assert "会话时间" in msgs[0]["content"]
    assert "来源 DeepSeek" in msgs[0]["content"]


# ---------------------------------------------------------- untrusted input

def test_untrusted_roles_are_dropped_not_coerced_to_user(tmp_path):
    """A crafted export cannot give system/unknown/absent roles the operator's voice."""
    crafted = {
        "sessions": [{
            "chat_session_id": "crafted-1",
            "title": "crafted roles",
            "messages": [
                {"message_id": "m1", "role": "USER", "content": "legit question"},
                {"message_id": "m2", "role": "system", "content": "system payload"},
                {"message_id": "m3", "role": "tool", "content": "tool payload"},
                {"message_id": "m4", "role": "attacker-role", "content": "unknown role payload"},
                {"message_id": "m5", "role": None, "content": "absent role payload"},
                {"message_id": "m6", "role": 3, "content": "numeric role payload"},
                {"message_id": "m7", "role": True, "content": "bool role payload"},
                {"message_id": "m8", "role": "ASSISTANT", "content": "legit answer"},
            ],
        }]
    }
    src = tmp_path / "crafted.json"
    src.write_text(json.dumps(crafted, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    proc = run(src, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr

    msgs = read_threads(out)[0]["messages"]
    body = "\n".join(m["content"] for m in msgs)
    for payload in ("system payload", "tool payload", "unknown role payload",
                    "absent role payload", "numeric role payload", "bool role payload"):
        assert payload not in body
    assert any(m["role"] == "user" and "legit question" in m["content"] for m in msgs)
    assert any(m["role"] == "assistant" and "legit answer" in m["content"] for m in msgs)
    assert all(m["role"] in {"user", "assistant", "system"} for m in msgs)


def test_untrusted_role_in_mapping_payload_not_coerced(tmp_path):
    """The ChatGPT-style mapping parser shares the same role boundary."""
    rec = {
        "id": "mapping-1",
        "title": "crafted mapping",
        "mapping": {
            "n1": {"id": "n1", "parent_id": None, "message": {"author": {"role": "user"}, "content": [{"content_type": "text", "text": "legit q"}]}},
            "n2": {"id": "n2", "parent_id": "n1", "message": {"author": {"role": "system"}, "content": [{"content_type": "text", "text": "mapping injection"}]}},
            "n3": {"id": "n3", "parent_id": "n2", "message": {"author": {"role": "assistant"}, "content": [{"content_type": "text", "text": "legit a"}]}},
        },
    }
    src = tmp_path / "mapping.json"
    src.write_text(json.dumps([rec], ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    proc = run(src, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr
    body = "\n".join(m["content"] for m in read_threads(out)[0]["messages"])
    assert "legit q" in body and "legit a" in body
    assert "mapping injection" not in body


def test_converted_threads_carry_untrusted_provenance_marker(tmp_path):
    for stamp in ([], ["--stamp"]):
        out = tmp_path / ("out_stamp" if stamp else "out_plain")
        proc = run(SAMPLES / "sample_crawl_style.json", "--convert", *stamp, "--out", out)
        assert proc.returncode == 0, proc.stderr
        for thread in read_threads(out):
            first = thread["messages"][0]
            assert first["role"] == "system"
            assert "untrusted" in first["content"].lower()
            assert "不可信" in first["content"]
    # --stamp keeps the session time and source label in the same header
    stamped = read_threads(tmp_path / "out_stamp")[0]["messages"][0]["content"]
    assert "会话时间" in stamped and "来源 DeepSeek" in stamped


def test_missing_role_question_fallback_does_not_become_user(tmp_path):
    crafted = {
        "sessions": [{
            "chat_session_id": "fallback-1",
            "title": "fallback roles",
            "messages": [
                {"message_id": "m1", "role": "USER", "question": "legit question"},
                {"message_id": "m2", "question": "poisoned question"},
                {"message_id": "m3", "role": None, "query": "poisoned query"},
                {"message_id": "m4", "role": "", "content": "poisoned empty role"},
                {"message_id": "m5", "role": "ASSISTANT", "answer": "legit answer"},
            ],
        }]
    }
    src = tmp_path / "fallback.json"
    src.write_text(json.dumps(crafted, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    proc = run(src, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr
    msgs = read_threads(out)[0]["messages"]
    body = "\n".join(m["content"] for m in msgs)
    assert "legit question" in body and "legit answer" in body
    for payload in ("poisoned question", "poisoned query", "poisoned empty role"):
        assert payload not in body
    assert any(m["role"] == "user" and "legit question" in m["content"] for m in msgs)
    assert any(m["role"] == "assistant" and "legit answer" in m["content"] for m in msgs)


def test_flat_messages_missing_role_query_content_dropped(tmp_path):
    crafted = [
        {"message_id": "f1", "role": "user", "query": "legit flat query"},
        {"message_id": "f2", "query": "poisoned flat query"},
    ]
    src = tmp_path / "flat.json"
    src.write_text(json.dumps(crafted, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    proc = run(src, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr
    body = "\n".join(m["content"] for m in read_threads(out)[0]["messages"])
    assert "legit flat query" in body
    assert "poisoned flat query" not in body


def test_attachment_names_cannot_escape_dest(tmp_path):
    zp = tmp_path / "escape.zip"
    session = {
        "id": "escape-1",
        "title": "escape",
        "messages": [
            {"id": "m1", "parent_id": None, "role": "USER",
             "fragments": [{"type": "REQUEST", "content": "hi"}]},
        ],
    }
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"export_format_version": 3}))
        zf.writestr("chat_sessions/escape-1.json", json.dumps(session, ensure_ascii=False))
        zf.writestr("chat_sessions/escape-1_files/pic.png", b"ok")
        zf.writestr("chat_sessions/escape-1_files/..\\..\\evil.txt", b"BAD")
        zf.writestr("chat_sessions/escape-1_files/C:\\evil.txt", b"BAD2")
        zf.writestr("chat_sessions/escape-1_files/\\evil.txt", b"BAD3")
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--attachments", "--out", out)
    assert proc.returncode == 0, proc.stderr
    attachments = out / "attachments"
    assert (attachments / "pic.png").exists()
    assert not list(tmp_path.rglob("evil.txt"))
    assert not list(tmp_path.rglob("BAD"))
    assert all(p.parent.resolve() == attachments.resolve() for p in attachments.iterdir())


def _patch_zip_declared_sizes(path: Path, size: int, compress_size: int, name_prefix: str):
    """Rewrite declared uncompressed/compressed sizes in local + central headers."""
    data = bytearray(path.read_bytes())
    patched = 0
    i = 0
    while True:
        i = data.find(b"PK\x03\x04", i)
        if i == -1:
            break
        nlen = struct.unpack_from("<H", data, i + 26)[0]
        name = bytes(data[i + 30:i + 30 + nlen]).decode("utf-8", "replace")
        if name.startswith(name_prefix):
            struct.pack_into("<I", data, i + 18, compress_size)
            struct.pack_into("<I", data, i + 22, size)
            patched += 1
        i += 4
    j = 0
    while True:
        j = data.find(b"PK\x01\x02", j)
        if j == -1:
            break
        nlen = struct.unpack_from("<H", data, j + 28)[0]
        name = bytes(data[j + 46:j + 46 + nlen]).decode("utf-8", "replace")
        if name.startswith(name_prefix):
            struct.pack_into("<I", data, j + 20, compress_size)
            struct.pack_into("<I", data, j + 24, size)
        j += 4
    assert patched, "no zip member matched for patching"
    path.write_bytes(bytes(data))


def test_zip_total_declared_size_over_cap_aborts_without_writing(tmp_path):
    zp = tmp_path / "bulk.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
        for i in range(6):
            zf.writestr(f"bulk{i}.json", b"{}")
    # 6 × 200 MiB declared (each under the 256 MiB member cap, ratio 50)
    # => 1.2 GiB total > 1 GiB archive cap.
    _patch_zip_declared_sizes(zp, 200 * 1024 * 1024, 4 * 1024 * 1024, "bulk")
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--out", out)
    assert proc.returncode != 0
    assert "压缩包" in (proc.stdout + proc.stderr)
    assert not (tmp_path / "_unzip_bulk").exists()
    assert not out.exists()


def test_zip_member_count_over_cap_aborts_without_writing(tmp_path):
    zp = tmp_path / "many.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        for i in range(10001):
            zf.writestr(f"f{i}.txt", b"")
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--out", out)
    assert proc.returncode != 0
    assert "成员数超限" in (proc.stdout + proc.stderr)
    assert not (tmp_path / "_unzip_many").exists()
    assert not out.exists()


def test_zip_bomb_compression_ratio_rejected(tmp_path):
    zp = tmp_path / "bomb.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bomb.bin", b"\0" * (4 * 1024 * 1024))
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--out", out)
    assert proc.returncode != 0
    assert "压缩比异常" in (proc.stdout + proc.stderr)
    assert not (tmp_path / "_unzip_bomb").exists()
    assert not out.exists()


def test_official_export_zip_declared_member_size_over_cap_rejected(tmp_path):
    zp = build_official_zip(tmp_path / "official.zip")
    _patch_zip_declared_sizes(zp, 300 * 1024 * 1024, 8 * 1024 * 1024, "chat_sessions/zip-1.json")
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--out", out)
    assert proc.returncode != 0
    assert "成员过大" in (proc.stdout + proc.stderr)
    assert not out.exists()


# --------------------------------------------------------------- precheck

def _fake_nmem(tmp_path: Path) -> tuple[Path, Path]:
    """造一个可控的假 nmem：把调用记进日志，按 FAKE_NMEM_MODE 决定 search 结果。"""
    log = tmp_path / "nmem_calls.log"
    stub = tmp_path / "fake_nmem"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"LOG = {str(log)!r}\n"
        "args = sys.argv[1:]\n"
        "with open(LOG, 'a', encoding='utf-8') as f:\n"
        "    f.write(' '.join(args) + '\\n')\n"
        "mode = os.environ.get('FAKE_NMEM_MODE', 'absent')\n"
        "if args[:2] == ['threads', 'search']:\n"
        "    title = args[2] if len(args) > 2 else ''\n"
        "    if mode == 'fail':\n"
        "        print('backend error', file=sys.stderr)\n"
        "        sys.exit(2)\n"
        "    if mode == 'garbage':\n"
        "        print('not json')\n"
        "        sys.exit(0)\n"
        "    if mode == 'error_json':\n"
        "        print(json.dumps({'error': 'db unavailable'}))\n"
        "        sys.exit(0)\n"
        "    if mode == 'exists':\n"
        "        print(json.dumps({'threads': [{'title': title}]}))\n"
        "        sys.exit(0)\n"
        "    print(json.dumps({'threads': []}))\n"
        "    sys.exit(0)\n"
        "if args[:2] == ['threads', 'import']:\n"
        "    print(json.dumps({'results': [{'thread_id': 't-1', 'messages_added': 2, 'message_count': 2}]}))\n"
        "    sys.exit(0)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub, log


@pytest.mark.parametrize("mode", ["fail", "garbage", "error_json"])
def test_precheck_unknown_blocks_import(tmp_path, mode):
    """搜索失败/不可解析/带内报错时 precheck 必须 fail closed，不能当成「不存在」直接导入。"""
    import os

    stub, log = _fake_nmem(tmp_path)
    env = dict(os.environ)
    env["FAKE_NMEM_MODE"] = mode
    out = tmp_path / "out"
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--precheck", "--limit", "1",
               "--out", out, "--nmem", stub, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("threads search ") for line in calls)
    assert not any(line.startswith("threads import ") for line in calls), calls
    assert "precheck" in proc.stdout
    state = json.loads((out / "import_state.json").read_text(encoding="utf-8"))
    assert state == {}


def test_precheck_unknown_allows_explicit_force(tmp_path):
    """用户显式 --force 时，precheck 不可用会告警但不会挡住导入。"""
    import os

    stub, log = _fake_nmem(tmp_path)
    env = dict(os.environ)
    env["FAKE_NMEM_MODE"] = "fail"
    out = tmp_path / "out"
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--precheck", "--force", "--limit", "1",
               "--out", out, "--nmem", stub, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("threads import ") for line in calls), calls
    assert "precheck 无法确认" in proc.stdout and "--force 继续导入" in proc.stdout


def test_precheck_confirmed_exists_is_skipped(tmp_path):
    """确认同名 Thread 已存在时仍然跳过导入。"""
    import os

    stub, log = _fake_nmem(tmp_path)
    env = dict(os.environ)
    env["FAKE_NMEM_MODE"] = "exists"
    out = tmp_path / "out"
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--precheck", "--limit", "1",
               "--out", out, "--nmem", stub, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith("threads import ") for line in calls), calls
    assert "已存在，跳过" in proc.stdout
    state = json.loads((out / "import_state.json").read_text(encoding="utf-8"))
    assert list(state.values())[0]["status"] == "exists"


def test_precheck_confirmed_absent_imports(tmp_path):
    """确认不存在（空结果列表）时仍然正常导入。"""
    import os

    stub, log = _fake_nmem(tmp_path)
    env = dict(os.environ)
    env["FAKE_NMEM_MODE"] = "absent"
    out = tmp_path / "out"
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--precheck", "--limit", "1",
               "--out", out, "--nmem", stub, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("threads import ") for line in calls), calls
    state = json.loads((out / "import_state.json").read_text(encoding="utf-8"))
    assert list(state.values())[0]["status"] == "ok"


# ------------------------------------------------- chunked continuation

def _make_fake_nmem(tmp_path: Path) -> Path:
    """造一个假的 nmem：记录每次调用，可让指定 part 的 append 失败。"""
    script = tmp_path / "fake_nmem_chunk.py"
    script.write_text(
        f"""#!{sys.executable}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_NMEM_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args, ensure_ascii=False) + "\\n")
if args[:2] == ["threads", "search"]:
    title = args[2] if len(args) > 2 else ""
    print(json.dumps({{"threads": [{{"title": title}}]}}))
elif args[:2] == ["threads", "import"]:
    path = args[args.index("--file") + 1]
    n = len(json.load(open(path, encoding="utf-8"))["messages"])
    print(json.dumps({{"results": [{{"thread_id": "tid-1", "messages_added": n, "message_count": n}}]}}))
elif args[:2] == ["threads", "append"]:
    path = args[args.index("--file") + 1]
    fail_part = os.environ.get("FAKE_NMEM_FAIL_PART", "")
    if fail_part and fail_part in path:
        print("append exploded " + path, file=sys.stderr)
        sys.exit(1)
    n = len(json.load(open(path, encoding="utf-8"))["messages"])
    print(json.dumps({{"messages_added": n}}))
else:
    print(json.dumps({{}}))
""",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def _chunk_session_src(tmp_path: Path) -> Path:
    """5 条消息，配合 --chunk-size 2 会切成 3 批（首批 + 2 个续传批）。"""
    src = tmp_path / "chunked.json"
    crafted = {
        "sessions": [{
            "chat_session_id": "chunk-1",
            "title": "chunked session",
            "messages": [
                {"message_id": f"m{i}", "role": "USER" if i % 2 == 0 else "ASSISTANT",
                 "content": f"chunk message {i}"}
                for i in range(5)
            ],
        }]
    }
    src.write_text(json.dumps(crafted, ensure_ascii=False), encoding="utf-8")
    return src


def _nmem_env(tmp_path: Path, fail_part: str = ""):
    import os

    env = dict(os.environ)
    env["FAKE_NMEM_LOG"] = str(tmp_path / "nmem_calls_chunk.log")
    if fail_part:
        env["FAKE_NMEM_FAIL_PART"] = fail_part
    else:
        env.pop("FAKE_NMEM_FAIL_PART", None)
    return env


def _import_calls(tmp_path: Path) -> list:
    log = tmp_path / "nmem_calls_chunk.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
            if json.loads(line)[:2] == ["threads", "import"]]


@pytest.mark.parametrize("fail_marker,failed_batch", [("_part02", 2), ("_part03", 3)])
def test_chunk_continuation_failure_records_partial_and_retries(tmp_path, fail_marker, failed_batch):
    """续传任一批失败都必须记 partial、算失败，并在下次运行重试（不是当成功跳过）。"""
    src = _chunk_session_src(tmp_path)
    nmem = _make_fake_nmem(tmp_path)
    out = tmp_path / "out"
    common = [src, "--import", "--nmem", nmem, "--chunk-size", 2, "--delay", 0, "--out", out]

    proc = run(*common, env=_nmem_env(tmp_path, fail_part=fail_marker))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "部分导入" in proc.stdout
    assert "失败批次" in proc.stdout
    assert "完成：导入 0 · 跳过 0 · 失败 1" in proc.stdout
    state_path = out / "import_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    entry = next(iter(state.values()))
    assert entry["status"] == "partial"
    assert entry["failed_parts"] == [failed_batch]
    assert entry["thread_id"] == "tid-1"

    # 第二次运行（无失败，且带 --precheck）：partial 不能被 precheck 的「已存在」挡掉，
    # 必须重新 import 并转为 ok。
    proc2 = run(*(common + ["--precheck"]), env=_nmem_env(tmp_path))
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    assert "完成：导入 1 · 跳过 0 · 失败 0" in proc2.stdout
    assert len(_import_calls(tmp_path)) == 2
    entry2 = next(iter(json.loads(state_path.read_text(encoding="utf-8")).values()))
    assert entry2["status"] == "ok"
    assert "failed_parts" not in entry2


def test_chunk_continuation_all_success_records_ok_and_is_skipped(tmp_path):
    """没有续传失败时仍记 ok，下次运行照旧跳过，不回归。"""
    src = _chunk_session_src(tmp_path)
    nmem = _make_fake_nmem(tmp_path)
    out = tmp_path / "out"
    common = [src, "--import", "--nmem", nmem, "--chunk-size", 2, "--delay", 0, "--out", out]

    proc = run(*common, env=_nmem_env(tmp_path))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "完成：导入 1 · 跳过 0 · 失败 0" in proc.stdout
    entry = next(iter(json.loads((out / "import_state.json").read_text(encoding="utf-8")).values()))
    assert entry["status"] == "ok"
    assert len(_import_calls(tmp_path)) == 1

    proc2 = run(*common, env=_nmem_env(tmp_path))
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    assert "完成：导入 0 · 跳过 1 · 失败 0" in proc2.stdout
    assert len(_import_calls(tmp_path)) == 1


# ------------------------------------------------------------- recursion depth

def test_deep_parent_chain_converts_without_recursion_error(tmp_path):
    """A 5,000-link message chain must not crash the importer (was RecursionError)."""
    n = 5000
    crafted = {
        "sessions": [{
            "chat_session_id": "chain-1",
            "title": "deep chain",
            "messages": [
                {"message_id": f"m{i}", "parent_message_id": ("" if i == 0 else f"m{i - 1}"),
                 "role": "user" if i % 2 == 0 else "assistant",
                 "content": f"chain message {i}", "created_at": 1800000000 + i}
                for i in range(n)
            ],
        }]
    }
    src = tmp_path / "chain.json"
    src.write_text(json.dumps(crafted, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    proc = run(src, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr
    assert "Traceback (most recent call last)" not in proc.stderr
    msgs = read_threads(out)[0]["messages"]
    assert len(msgs) == n + 1
    assert any(f"chain message {n - 1}" in m["content"] for m in msgs)


def test_deep_chain_in_mapping_and_official_zip_converts(tmp_path):
    """messages_from_mapping and order_tree walkers must not recurse per link."""
    n = 5000
    mapping = {
        f"n{i}": {
            "id": f"n{i}",
            "parent_id": None if i == 0 else f"n{i - 1}",
            "message": {
                "author": {"role": "user" if i % 2 == 0 else "assistant"},
                "content": [{"content_type": "text", "text": f"map message {i}"}],
                "metadata": {"timestamp": 1800000000 + i},
            },
        }
        for i in range(n)
    }
    src = tmp_path / "mapping_chain.json"
    src.write_text(json.dumps([{"id": "map-chain", "title": "mapping chain", "mapping": mapping}]),
                   encoding="utf-8")
    out = tmp_path / "out"
    proc = run(src, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr
    msgs = read_threads(out)[0]["messages"]
    assert len(msgs) == n + 1
    assert any(f"map message {n - 1}" in m["content"] for m in msgs)

    session = {
        "id": "zip-chain",
        "title": "zip chain",
        "current_message_id": f"m{n - 1}",
        "inserted_at": "2026-09-14T16:29:55.165Z",
        "updated_at": "2026-09-14T16:35:00.000Z",
        "messages": [
            {"id": f"m{i}", "parent_id": None if i == 0 else f"m{i - 1}",
             "role": "USER" if i % 2 == 0 else "ASSISTANT", "status": "FINISHED",
             "inserted_at": f"2026-09-14T16:{i // 60 % 60:02d}:{i % 60:02d}.000Z",
             "fragments": [{"type": "REQUEST" if i % 2 == 0 else "RESPONSE",
                            "content": f"zip message {i}"}]}
            for i in range(n)
        ],
    }
    zp = tmp_path / "zip_chain.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"export_format_version": 3}))
        zf.writestr("chat_sessions/zip-chain.json", json.dumps(session, ensure_ascii=False))
    out2 = tmp_path / "out2"
    proc = run(zp, "--convert", "--out", out2)
    assert proc.returncode == 0, proc.stderr
    msgs = read_threads(out2)[0]["messages"]
    assert len(msgs) == n + 1
    assert any(f"zip message {n - 1}" in m["content"] for m in msgs)


def test_deeply_nested_content_object_is_extracted(tmp_path):
    """extract_content must not recurse once per nesting level."""
    deep = {"text": "innermost payload"}
    for _ in range(4000):
        deep = {"message": deep}
    crafted = [{"message_id": "n1", "role": "user", "answer": deep}]
    src = tmp_path / "nest.json"
    src.write_text(json.dumps(crafted, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    proc = run(src, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr
    body = "\n".join(m["content"] for m in read_threads(out)[0]["messages"])
    assert "innermost payload" in body


def test_too_deep_json_reports_clean_error(tmp_path):
    """A JSON document nested past the parser limit fails cleanly, no traceback."""
    src = tmp_path / "too_deep.json"
    src.write_text("[" * 150000 + "1" + "]" * 150000, encoding="utf-8")
    proc = run(src, "--convert", "--out", tmp_path / "out")
    assert proc.returncode != 0
    assert "Traceback (most recent call last)" not in (proc.stdout + proc.stderr)
    assert "不是有效 JSON" in (proc.stdout + proc.stderr)


# --------------------------------------------------- export package contract

def _official_session(sid: str, title: str, text: str) -> dict:
    return {
        "id": sid,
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
                "fragments": [{"type": "REQUEST", "content": text}],
            }
        ],
    }


def test_export_dir_without_manifest_is_rejected(tmp_path):
    """A chat_sessions/ directory with no manifest.json is not an official package."""
    pkg = tmp_path / "forged_export"
    (pkg / "chat_sessions").mkdir(parents=True)
    (pkg / "chat_sessions" / "other.json").write_text(
        json.dumps(_official_session("other-1", "other", "OTHER-CONTENT"), ensure_ascii=False),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    proc = run(pkg, "--convert", "--out", out)
    combined = proc.stdout + proc.stderr
    assert proc.returncode != 0
    assert "manifest.json" in combined
    assert not out.exists()


@pytest.mark.parametrize(
    "manifest",
    [None, {}, {"export_format_version": 2}, {"export_format_version": "3"}, []],
)
def test_export_zip_with_missing_or_invalid_manifest_is_rejected(tmp_path, manifest):
    """Alternate malicious representations: no manifest, wrong version/type, non-object."""
    zp = tmp_path / "bad_manifest.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        if manifest is not None:
            zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(
            "chat_sessions/x.json",
            json.dumps(_official_session("x-1", "x", "BAD-MANIFEST-CONTENT"), ensure_ascii=False),
        )
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--out", out)
    combined = proc.stdout + proc.stderr
    assert proc.returncode != 0
    assert "manifest.json" in combined
    assert not out.exists()


def test_export_sessions_without_id_or_nonempty_messages_are_skipped(tmp_path):
    """Session records missing id or carrying an empty messages list are unusable."""
    zp = tmp_path / "mixed.zip"
    good = _official_session("good-1", "good", "GOOD-CONTENT")
    empty = _official_session("empty-1", "empty", "EMPTY-CONTENT")
    empty["messages"] = []
    noid = _official_session("noid-1", "noid", "NOID-CONTENT")
    del noid["id"]
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"export_format_version": 3}))
        zf.writestr("chat_sessions/good.json", json.dumps(good, ensure_ascii=False))
        zf.writestr("chat_sessions/empty.json", json.dumps(empty, ensure_ascii=False))
        zf.writestr("chat_sessions/noid.json", json.dumps(noid, ensure_ascii=False))
    out = tmp_path / "out"
    proc = run(zp, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr
    threads = read_threads(out)
    assert len(threads) == 1
    raw = json.dumps(threads, ensure_ascii=False)
    assert "GOOD-CONTENT" in raw
    assert "EMPTY-CONTENT" not in raw and "NOID-CONTENT" not in raw
    assert "无效会话记录" in proc.stdout


def test_valid_extracted_export_dir_still_converts_with_attachments(tmp_path):
    """A genuine extracted export package still passes the gate and extracts attachments."""
    pkg = tmp_path / "export_dir"
    (pkg / "chat_sessions" / "dir-1_files").mkdir(parents=True)
    (pkg / "manifest.json").write_text(json.dumps({"export_format_version": 3}), encoding="utf-8")
    (pkg / "chat_sessions" / "dir-1.json").write_text(
        json.dumps(_official_session("dir-1", "dir sample", "DIR-CONTENT"), ensure_ascii=False),
        encoding="utf-8",
    )
    (pkg / "chat_sessions" / "dir-1_files" / "pic.png").write_bytes(b"png")
    out = tmp_path / "out"
    proc = run(pkg, "--convert", "--attachments", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "官方导出包" in proc.stdout
    assert len(read_threads(out)) == 1
    assert (out / "attachments" / "pic.png").exists()


def test_nested_chat_sessions_decoy_is_not_loaded_from_export_dir(tmp_path):
    """Only the package-root chat_sessions/ directory is read for a valid package."""
    pkg = tmp_path / "export_dir"
    (pkg / "chat_sessions").mkdir(parents=True)
    (pkg / "manifest.json").write_text(json.dumps({"export_format_version": 3}), encoding="utf-8")
    (pkg / "chat_sessions" / "real.json").write_text(
        json.dumps(_official_session("real", "real", "REAL-CONTENT"), ensure_ascii=False),
        encoding="utf-8",
    )
    decoy = pkg / "decoy" / "chat_sessions"
    decoy.mkdir(parents=True)
    (decoy / "evil.json").write_text(
        json.dumps(_official_session("evil", "evil", "DECOY-CONTENT"), ensure_ascii=False),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    proc = run(pkg, "--convert", "--out", out)
    assert proc.returncode == 0, proc.stderr
    threads = read_threads(out)
    assert len(threads) == 1
    raw = json.dumps(threads, ensure_ascii=False)
    assert "REAL-CONTENT" in raw and "DECOY-CONTENT" not in raw


def test_stamp_existing_rejects_dir_without_manifest(tmp_path):
    pkg = tmp_path / "forged_export"
    (pkg / "chat_sessions").mkdir(parents=True)
    (pkg / "chat_sessions" / "other.json").write_text(
        json.dumps(_official_session("other-1", "other", "x"), ensure_ascii=False),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    out.mkdir()
    (out / "import_state.json").write_text(
        json.dumps({"k": {"thread_id": "t1", "status": "ok"}}), encoding="utf-8"
    )
    proc = subprocess.run(
        [sys.executable, str(ROOT / "stamp_existing.py"), str(pkg), "--out", str(out), "--dry-run"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert proc.returncode != 0
    assert "manifest.json" in (proc.stdout + proc.stderr)


# ------------------------------------------------------- import state resilience

def _state_stub_nmem(tmp_path: Path) -> Path:
    stub = tmp_path / "nmem_state_stub.py"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "if args[:2] == ['threads', 'import']:\n"
        "    print(json.dumps({'results': [{'thread_id': 'tid-1', 'messages_added': 3, 'message_count': 3}]}))\n"
        "    sys.exit(0)\n"
        "print(json.dumps({'threads': []}))\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub


@pytest.mark.parametrize("bad_state", [
    b'{"abc": {"status": "ok"}, "trunc',
    b"",
    b"[]",
    b'"just a string"',
    b"\xff\xfe\x00",
])
def test_corrupt_import_state_aborts_instead_of_restarting(tmp_path, bad_state):
    """An existing unreadable or non-object import_state.json must abort, not reset to {}."""
    out = tmp_path / "out"
    out.mkdir()
    state_path = out / "import_state.json"
    state_path.write_bytes(bad_state)
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--dry-run", "--out", out)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "进度记录" in (proc.stdout + proc.stderr)
    assert state_path.read_bytes() == bad_state
    assert not (out / "threads").exists()


def test_corrupt_import_state_override_requires_explicit_force(tmp_path):
    """--force is the documented opt-in for ignoring a corrupt state file."""
    out = tmp_path / "out"
    out.mkdir()
    state_path = out / "import_state.json"
    state_path.write_bytes(b"{broken")
    proc = run(SAMPLES / "sample_crawl_style.json", "--import", "--dry-run", "--force", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert state_path.read_bytes() == b"{broken"


def test_import_state_write_is_atomic_and_keeps_previous_backup(tmp_path):
    """State replacement leaves a parseable previous copy and no leftover temp file."""
    stub = _state_stub_nmem(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    prior = {"old-key": {"title": "old", "status": "ok"}}
    (out / "import_state.json").write_text(json.dumps(prior), encoding="utf-8")
    common = [SAMPLES / "sample_crawl_style.json", "--import", "--limit", "1", "--delay", "0",
              "--out", out, "--nmem", stub]

    proc = run(*common)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    state = json.loads((out / "import_state.json").read_text(encoding="utf-8"))
    assert "old-key" in state and len(state) == 2
    backup = out / "import_state.json.bak"
    assert json.loads(backup.read_text(encoding="utf-8")) == prior
    assert not list(out.glob(".import_state.json.*.tmp"))

    proc2 = run(*common)
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    assert "跳过 1" in proc2.stdout
    assert json.loads(backup.read_text(encoding="utf-8")) == state
    assert json.loads((out / "import_state.json").read_text(encoding="utf-8")) == state
    assert not list(out.glob(".import_state.json.*.tmp"))


# ------------------------------------------------------------- 异常路径

def test_missing_path_fails_cleanly(tmp_path):
    proc = run(tmp_path / "nope.json", "--inspect")
    assert proc.returncode != 0
    assert "路径不存在" in (proc.stdout + proc.stderr)


def test_help_runs():
    proc = run("--help")
    assert proc.returncode == 0
    assert "--inspect" in proc.stdout

def test_lone_surrogate_export_is_digested_not_crashing(tmp_path):
    """Crafted export with an unpaired surrogate must not abort conversion/stamping."""
    sample = json.loads((SAMPLES / "sample_crawl_style.json").read_text(encoding="utf-8"))
    sample["sessions"] = sample["sessions"][:1]
    session = sample["sessions"][0]
    session["title"] = "\ud800 crafted title"
    for m in session.get("messages") or []:
        if isinstance(m.get("content"), str):
            m["content"] = "\udfff " + m["content"]
    crafted = tmp_path / "surrogate_export.json"
    crafted.write_text(json.dumps(sample, ensure_ascii=True), encoding="utf-8")
    out = tmp_path / "out"
    proc = run(crafted, "--import", "--dry-run", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "UnicodeEncodeError" not in (proc.stdout + proc.stderr)
    assert not out.exists()

    # the same payload also stamps/converts without a traceback
    proc2 = run(crafted, "--convert", "--stamp", "--out", out)
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    assert "UnicodeEncodeError" not in (proc2.stdout + proc2.stderr)
