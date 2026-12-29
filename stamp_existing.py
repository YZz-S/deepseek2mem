#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
给「已经导入到 Nowledge Mem」的 DeepSeek 会话补一条会话时间记录。

不删除、不重导：对每个已导入的 thread 追加一条 system 消息
    会话时间 2026-06-18 14:22 → 2026-06-18 14:23 · 来源 DeepSeek

为什么能对上：导入时每个会话的标识是
    stable_hash(会话id, 标题, 消息条数, 内容摘要)
它被记在 mem_out/import_state.json 里（连同 Mem 返回的 thread_id 和
payload_digest 内容摘要）。本脚本用同一份导出包重算标识与内容摘要，
只有内容摘要也对得上（旧版记录则以 out/threads 里当时写入的正文核对）
才会追加时间，避免把时间写进另一个内容不同的 thread。

重复运行安全：
  - 已补过的会话记在 mem_out/stamp_state.json，第二次跑会跳过；
  - 即便状态文件丢了，追加还带 --idempotency-key，Mem 侧也会按内容去重。

用法：
    python stamp_existing.py exports\\deepseek_export_2026-11-17.zip --dry-run
    python stamp_existing.py exports\\deepseek_export_2026-11-17.zip
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import deepseek_to_mem as d2m  # noqa: E402


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_json(path: Path, default):
    if not path.exists():
        return default
    data = d2m.parse_json(path.read_text(encoding="utf-8"))
    return default if data is None else data


def object_entries(data: dict) -> tuple[dict, int]:
    """只保留 dict 值的条目：后续流程默认每条记录都是对象。"""
    good = {k: v for k, v in data.items() if isinstance(v, dict)}
    return good, len(data) - len(good)


def valid_thread_id(value) -> bool:
    """Thread id 要作为 argv 传给 nmem：拒绝控制字符、选项样式和超长值。"""
    return (
        isinstance(value, str)
        and bool(value.strip())
        and not value.startswith("-")
        and len(value) <= 256
        and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    )


def write_state(path: Path, data: dict) -> None:
    """原子写入进度；surrogate 字符转义后落盘，避免中途崩溃留下半截 JSON。"""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8", "backslashreplace"))
    tmp.replace(path)


def main() -> None:
    ap = argparse.ArgumentParser(description="给已导入的 DeepSeek 会话追加「会话时间」记录")
    ap.add_argument("path", help="当初导入用的 DeepSeek 导出包（zip 或目录）")
    ap.add_argument("--out", default=str(HERE / "mem_out"), help="导入输出目录（默认 ./mem_out）")
    ap.add_argument("--state", default=None, help="import_state.json 路径（默认 <out>/import_state.json）")
    ap.add_argument("--stamp-state", default=None, help="补时间进度文件（默认 <out>/stamp_state.json）")
    ap.add_argument("--dry-run", action="store_true", help="只核对匹配结果，不写入 Mem")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 个（试跑用）")
    ap.add_argument("--delay", type=float, default=0.15, help="每次追加之间的间隔秒数")
    ap.add_argument("--nmem", default=None, help="nmem 可执行文件路径（默认自动查找）")
    args = ap.parse_args()

    src = Path(args.path)
    if not src.exists():
        d2m.die(f"找不到导出包：{src}")

    out_dir = Path(args.out)
    state_path = Path(args.state) if args.state else out_dir / "import_state.json"
    stamp_state_path = Path(args.stamp_state) if args.stamp_state else out_dir / "stamp_state.json"

    state = load_json(state_path, {})
    if not isinstance(state, dict) or not state:
        d2m.die(f"读不到导入记录 {state_path}（这个脚本必须接着一次成功的 --import 之后用）")
    done = load_json(stamp_state_path, {})
    if not isinstance(done, dict):
        done = {}

    state, state_bad = object_entries(state)
    done, done_bad = object_entries(done)
    malformed = state_bad + done_bad
    if malformed:
        log(f"[warn] 状态文件里的非对象条目 {malformed} 条已跳过"
            f"（import_state {state_bad} · stamp_state {done_bad}）")

    # ---- 用与导入时完全相同的参数重建会话，才能算出同一个标识 ----
    files = [src] if d2m.is_deepseek_export(src) else [
        f for f in sorted(src.rglob("*")) if f.is_file() and d2m.is_deepseek_export(f)
    ]
    if not files:
        d2m.die(f"{src} 不是 DeepSeek 官方导出包（需要包含 manifest.json + chat_sessions/）")

    records: list = []
    for f in files:
        records += d2m.load_deepseek_export(f)
    sessions = d2m.normalize_deepseek_export(
        records, include_think=False, include_tools=False, main_branch_only=False
    )
    log(f"导出包会话 {len(sessions)} 个 · 导入记录 {len(state)} 条 · 已补时间 {len(done)} 条")

    todo = []
    unmatched = 0
    no_time = 0
    for s in sessions:
        payload = d2m.build_json_payload(s, stamp=False)
        if not payload["messages"]:
            continue
        key, rec = d2m.state_record_for(state, out_dir, s["id"], payload["title"],
                                        len(payload["messages"]), d2m.payload_digest(payload))
        tid = rec.get("thread_id") if isinstance(rec, dict) else None
        if not key or not valid_thread_id(tid):
            unmatched += 1
            continue
        if key in done and done[key].get("status") == "ok":
            continue
        when = d2m.session_date_range(s)
        if not when:
            no_time += 1
            continue
        todo.append({"key": key, "thread_id": tid, "title": payload["title"],
                     "messages": len(payload["messages"]), "when": when})

    if args.limit:
        todo = todo[: args.limit]

    log(f"待补 {len(todo)} · 已补过跳过 {sum(1 for v in done.values() if v.get('status') == 'ok')}"
        f" · 导出包中找不到导入记录 {unmatched} · 没有时间信息 {no_time}")

    if not todo:
        log("没有需要补的会话。")
        return

    for t in todo[:5]:
        log(f"   · {t['title']}  [{t['thread_id']}]  {t['when']}  ({t['messages']} 条正文)")
    if len(todo) > 5:
        log(f"   … 其余 {len(todo) - 5} 个")

    if args.dry_run:
        log("\n[dry-run] 只核对，未写入 Mem。确认无误后去掉 --dry-run 正式补。")
        return

    nmem = d2m.find_nmem(args.nmem)
    ok = failed = 0
    for i, t in enumerate(todo, 1):
        content = f"会话时间 {t['when']} · 来源 DeepSeek"
        cmd = nmem + ["threads", "append", t["thread_id"], "-c", content,
                      "-r", "system", "--idempotency-key", f"stamp-{t['key']}", "-j"]
        rc, out, err = d2m.run_nmem(cmd, timeout=120)
        data = d2m.parse_json(out)
        if rc == 0 and data is not None:
            ok += 1
            done[t["key"]] = {"title": t["title"], "status": "ok",
                              "thread_id": t["thread_id"], "stamp": t["when"]}
        else:
            failed += 1
            done[t["key"]] = {"title": t["title"], "status": "failed",
                              "thread_id": t["thread_id"],
                              "error": (err or out or f"rc={rc}")[:300]}
            log(f"   失败 {t['thread_id']}: {(err or out)[:200]}")

        write_state(stamp_state_path, done)
        if i % 25 == 0 or i == len(todo):
            log(f"   进度 {i}/{len(todo)} · 成功 {ok} · 失败 {failed}")
        if args.delay:
            time.sleep(args.delay)

    write_state(stamp_state_path, done)
    log(f"完成：补时间成功 {ok} · 失败 {failed} · 进度记录 {stamp_state_path}")


if __name__ == "__main__":
    main()
