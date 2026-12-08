"""黑盒测试：只调用 CLI，不 import 被测模块，和用户实际用法一致。

覆盖三类输入（crawl 风格 / ChatGPT 风格 / 官方导出 zip），以及
--inspect、--convert、--limit、--stamp、--include-think、--attachments、
--dry-run 零写入这几条最容易被改坏的行为。
"""

import json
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


# ------------------------------------------------------------- 异常路径

def test_missing_path_fails_cleanly(tmp_path):
    proc = run(tmp_path / "nope.json", "--inspect")
    assert proc.returncode != 0
    assert "路径不存在" in (proc.stdout + proc.stderr)


def test_help_runs():
    proc = run("--help")
    assert proc.returncode == 0
    assert "--inspect" in proc.stdout
