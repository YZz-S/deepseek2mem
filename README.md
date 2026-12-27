# deepseek2mem

把 **DeepSeek 网页版的全部聊天历史**搬进 [Nowledge Mem](https://nowledge.ai)，变成可按语义检索、可被各种 AI 工具调用的长期记忆。

DeepSeek 不在 Nowledge Mem 浏览器插件的一键剪藏列表里，而逐条手点几百个会话不现实；DeepSeek 官方的"导出所有数据"给的是一个 zip，但 Mem 不认这个格式。这个工具补上中间那段：**取数 → 拆成消息级 JSON → 调 `nmem` CLI 批量写库**。

[![CI](https://github.com/YZz-S/deepseek2mem/actions/workflows/ci.yml/badge.svg)](https://github.com/YZz-S/deepseek2mem/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)

---

## ⚠️ 免责声明

- **非官方工具**：与 DeepSeek（深度求索）、Nowledge Labs 均无任何关联，也未获授权。
- **请优先走官方导出**：DeepSeek 网页端「设置 → 导出所有数据」是官方通道，风险最低。本仓库第 1 步的路 A 就是用它。
- `ds_export_browser.js` 调用的是 `chat.deepseek.com` **网页端自身使用的接口**，不是公开 API，随时可能变更、限流或封禁；用它批量抓取（`ds2m.crawl()`）属于个人选择，服务条款风险自负。
- 只应用于导出**你自己账号下、你自己产生的**对话数据。
- 数据全程在你本机流转：脚本在你自己已登录的标签页里读数据，导入走本机 `nmem` 服务，不上传任何第三方。

---

## 工作原理

```
   ┌─────────────── 第 1 步：取数 ───────────────┐      ┌───── 第 2 步：导入 ─────┐
   │                                             │      │                        │
DeepSeek 网页端 ─┬─ 路 A：设置 → 导出所有数据 ──────┼──→  deepseek_to_mem.py  ──→  nmem threads import
                 │        （官方 zip，推荐）        │      │  · 解析 3 种结构        │      · 消息级拆分
                 └─ 路 B：ds_export_browser.js ───┘      │  · 补会话时间           │      · 超长会话分批
                          （控制台脚本，备用）            │  · 断点续传状态          │      · 内容级去重
                                                        └────────────────────────┘
```

产出两种形态：

- `{"title": ..., "messages": [{"role", "content"}]}` 的 JSON，喂给 Mem 做**消息级**入库（推荐，检索与提炼效果最好）；
- 加 `--md` 额外产出人可读的 Markdown，便于存档或人工检查。

---

## 目录里有什么

| 文件 | 作用 |
|---|---|
| `deepseek_to_mem.py` | 主程序：解析导出文件 → 每个会话一份 Mem 可识别的 JSON → 调 `nmem` 写库 |
| `ds_export_browser.js` | 贴在 `chat.deepseek.com` 浏览器控制台里的取数脚本（备用路径） |
| `stamp_existing.py` | 给**已经导入**的会话补一条「会话时间」记录（不删除、不重导） |
| `run_import.ps1` | Windows 便捷入口：`-Mode inspect` 自动找下载目录里的 DeepSeek 导出文件（只读）；`convert` / `import` 必须用 `-File` 显式指定文件 |
| `samples/` | 合成样例（三种输入结构），可用来空跑自检 |
| `tests/` | 黑盒 CLI 测试，`python -m pytest -q`，不需要装 Mem |

---

## 环境要求

- Python **3.10+**，零第三方依赖（纯标准库）
- 本机已装 **Nowledge Mem** 且 `nmem` 命令可用（`nmem --help` 能跑）
  - 脚本在 Windows 上会自动找 `%LOCALAPPDATA%\Nowledge Mem\_up_\rust-backend\nmem.exe`；
    其他平台依赖 `PATH`，找不到时用 `--nmem /path/to/nmem` 指定。

```bash
git clone https://github.com/YZz-S/deepseek2mem.git
cd deepseek2mem
python deepseek_to_mem.py --help
```

---

## 快速开始

### 第 1 步：把数据取出来（两条路，任选其一）

**路 A（推荐，最稳，零脚本）**

DeepSeek 网页端 → **设置 → 导出所有数据**（对应接口 `/api/v0/export_all`）。任务完成后页面给下载链接，得到一个 **zip**。直接进第 2 步，`deepseek_to_mem.py` 认得这个 zip。

**路 B（批量自动化）：浏览器控制台脚本**

1. 浏览器登录 <https://chat.deepseek.com>（网页版，不是客户端）。
2. `F12` → Console → 粘贴 `ds_export_browser.js` 全部内容 → 回车。
3. 先自检：`ds2m.probe()` —— 打印会话字段、消息字段、以及官方导出任务状态。
4. 再二选一：
   - `ds2m.official()` —— 触发官方「导出所有数据」任务，轮询到完成后尝试自动下载（等价于路 A，只是省了手点）。
   - `ds2m.crawl()` —— 翻会话列表 + 历史消息接口，把所有会话抓成一个 `deepseek_crawl_YYYY-MM-DD.json`。先小样本可 `ds2m.crawl({maxChats: 20})`；抓全量建议 `ds2m.crawl({delayMs: 500})` 限速。

> `probe()` 报鉴权失败：刷新页面确认已登录；或在 Network 面板找任一 `/api/v0/` 请求，
> 复制 Request Headers 里 `Authorization` 后面那串，执行 `__ds2mSetToken("<粘贴的字符串>")` 再重试。
>
> `ds2m.official()` 自动下载失败是**已知现象**：官方包放在华为云 OBS 上且未开跨域，
> 浏览器在 `chat.deepseek.com` 页面里抓不到它（报 CORS / Failed to fetch）。
> 脚本会把链接打出来并自动打开，手动下载即可——下载到手就算成功。

### 第 2 步：转换并导入 Nowledge Mem

```bash
# 1) 先看结构，确认脚本认得你的文件（不写任何数据）
python deepseek_to_mem.py <导出文件> --inspect

# 2) 小样本试跑 3 个会话
python deepseek_to_mem.py <导出文件> --import --limit 3

# 3) 全量导入（--stamp 补会话时间，--library 把原始包也存进 Mem Library）
python deepseek_to_mem.py <导出文件> --import --stamp --library
```

Windows 上还有便捷入口：`-Mode inspect` 会自动在下载目录里找最新的 DeepSeek 导出文件（只读预览）；`convert` / `import` 会写入，必须用 `-File` 显式指定文件：

```powershell
.\run_import.ps1 -Mode inspect
.\run_import.ps1 -Mode import -File "D:\exports\deepseek_crawl_2026-11-17.json"
```

导入后核验：

```bash
nmem threads list --limit 20          # 看新会话
nmem threads show <thread_id>         # 看消息（默认只列前 10 条，用 total_messages 判断总数）
nmem threads search "某个会话里的关键词"
```

### 第 3 步（可选）：让 Mem 把会话提炼成记忆

```bash
nmem threads distill <thread_id>   # 逐条提炼，会消耗模型额度
nmem feed inbox                    # 或跑一次批量后台加工（取决于你自己的 provider 配置）
nmem stats
```

---

## 常用开关

| 开关 | 说明 |
|---|---|
| `--inspect` | 只打印结构与首条样本，不做任何写入。第一次务必先跑这个 |
| `--import` | 转换并写入 Mem |
| `--convert` | 只转换成本地 JSON，不导入 |
| `--dry-run` | 打印导入计划，**零写入**（不建目录、不落文件、不写库） |
| `--limit N` | 只处理前 N 个会话（试跑） |
| `--since YYYY-MM-DD` | 只导入更新时间不早于该日期的会话 |
| `--stamp` | 在会话开头加一条 `system` 消息保存原始时间（见下面"实测要点"） |
| `--md` | 额外输出人可读的 Nowledge 交换格式 Markdown，便于存档或人工检查 |
| `--chunk-size 80` | 超长会话分批导入（`import` + `append`），默认 80，`0` 关闭 |
| `--distill` | 导入后调用 `nmem threads distill` 把会话提炼成结构化记忆（消耗模型额度） |
| `--library` | 把原始导出文件也加入 Mem Library 作为存档 |
| `--space <名字>` | 导入到指定 Space |
| `--out <目录>` | 转换产物目录，默认 `./mem_out` |
| `--force` | 忽略本地进度记录（`mem_out/import_state.json`）重新导入 |
| `--precheck` | 导入前额外搜索同名 Thread 并跳过（Mem 本身按内容去重，通常不需要） |
| `--nmem <路径>` | 手动指定 nmem 可执行文件 |
| `--include-think` | 官方导出包：把模型思考过程（THINK 片段）也写进消息正文 |
| `--include-tools` | 官方导出包：把联网搜索记录、引用网页等工具记录也写进正文 |
| `--main-branch` | 官方导出包：只保留当前主分支回复，丢弃重新生成的其它版本 |
| `--attachments` | 官方导出包：把上传过的图片/文件解到 `mem_out/attachments/`（配 `--library` 可存进 Mem Library） |

---

## 官方导出包（zip）的结构

`export_format_version: 3`：

```
manifest.json                      {"export_format_version":3}
user.json                          账号信息
chat_session_index.json            会话摘要（id/title/message_count/时间）
chat_sessions/<会话id>.json        每个会话一个文件（消息树 + 片段）
chat_sessions/<会话id>_files/...   上传过的图片/文件（二进制）
```

会话文件：`{id, title, pinned, current_message_id, inserted_at, updated_at, messages:[...]}`；
每条消息：`{id, parent_id, role: USER|ASSISTANT, status, inserted_at(ISO), fragments:[{type, ...}]}`。

片段类型及默认是否入库：

| 片段类型 | 含义 | 默认入库 |
|---|---|---|
| `REQUEST` | 用户提问 | ✅ |
| `RESPONSE` / `TEMPLATE_RESPONSE` | 回答正文 | ✅ |
| `THINK` | 模型的思考过程 | ❌ 加 `--include-think` 才写 |
| `TOOL_SEARCH` / `TOOL_OPEN` | 联网搜索与引用网页 | ❌ 加 `--include-tools` 才写 |
| `FILE` | 用户上传的附件 | ✅ 写成「[用户附件] 图片: 文件名」 |
| `CONTENT_RISK` / `TIP` | 平台提示语 | ❌ |
| `READ_LINK` / `TOOL_FIND` / `TOOL_IMAGE_SEARCH` | 其它工具记录 | ❌（`--include-tools` 可留） |

**参考规模**（一次真实导出实测，仅用于估算耗时）：约 **1000 个会话 / 4100 条消息**，
单会话最多 42 条；默认策略保留约 4100 条（丢掉「只有思考、没有正文」的半截回复），
全量导入约 **25 分钟**（`--delay 0.3`），失败 0。中途断了重跑同一条命令即可续跑。
非 FINISHED 的回复正文末尾会加一行 `[该回复在 DeepSeek 端状态：TIMEOUT]`，免得误以为是自己丢的内容。

---

## 实测要点

这些是跑出来的结论，不是推测——踩过的坑都写在这里：

1. **必须走 JSON，不要走 Markdown。** `nmem threads import --file xxx.md` 会把整篇 Markdown
   塞成 **1 条**消息，消息级拆分、检索、提炼都会变差。所以脚本默认输出
   `{"title": ..., "messages": [{"role", "content"}]}`。
2. **Mem 不保存消息的原始时间戳。** 在 messages 里带 `created_at`，落库后仍是 `timestamp: null`。
   想要时间信息就用 `--stamp`：在会话开头插一条 `system` 消息
   「会话时间 2025-02-19 08:00 → 2025-02-20 05:20 · 来源 DeepSeek」（`system` 角色实测可用）。
3. **Mem 自带内容级去重。** 同一份内容重复导入不会重复建 Thread，日志会显示「Mem 内容去重」。
   因此中途断了直接重跑 `--import` 就是安全续传，`import_state.json` 只是本地进度缓存。
4. **超长会话分批有效。** 90 条消息的会话按 40 条分 3 批（`import` + 两次 `append`）导入，
   落库 `total_messages = 90`，顺序正确。
5. **重新生成（分支回复）会被保留。** DeepSeek 的消息是 `parent_id` 树，脚本按父→子、
   同级按时间排序展开，一条提问下的多个回答版本都会进入同一个 Thread；`--md` 输出里会有分支提示行。
6. **`nmem threads show` 默认只列前 10 条消息**，别被它误导，看 `total_messages`。
7. **会话列表接口的翻页游标有两种模式**，脚本先试 `lte`（从新到旧），失败自动退回 `gte`；会话按 id 去重。
8. 官方包的 `inserted_at` 是 ISO 时间（`2026-09-14T16:29:55.165Z`），`--stamp` 已适配；
   早期版本只认 epoch，已修。

---

## 已导入的会话，后来才想补「会话时间」：`stamp_existing.py`

Mem 不保存消息时间戳，时间只能靠脚本写的那条 `system` 记录。如果当初没加 `--stamp`，
**不需要删掉重导**：

```bash
# 1) 先核对：能对上多少个已导入的会话（不写库）
python stamp_existing.py <同一个导出文件> --dry-run

# 2) 正式补（1000 个会话约 13 分钟）
python stamp_existing.py <同一个导出文件> --delay 0.2
```

匹配原理：导入时每个会话的标识是 `stable_hash(会话id, 标题, 消息条数)`，连同 Mem 返回的
`thread_id` 一起记在 `mem_out/import_state.json`。脚本用**同一份导出包、同一套默认解析参数**
重算这个标识，于是能精确定位每个 thread，只追加一条时间记录，不碰正文，也不影响库里
其它来源（插件、Hermes 等）的数据。

要点：

- 时间记录是 `append` 上去的，所以落在**会话末尾**；要它出现在开头只能删除重导。
- 追加的是一条 `role=system` 消息：`会话时间 2026-09-15 00:22 → 2026-09-15 01:04 · 来源 DeepSeek`。
- 重复运行安全：补过的记在 `mem_out/stamp_state.json` 会跳过；每次追加还带 `--idempotency-key`，
  Mem 侧也按内容去重。中断后重跑同一条命令即续传。
- 核对单个会话：`nmem threads show <thread_id> --offset 15 -n 4`（`show` 默认只列前 10 条，看尾巴用 `--offset`）。
- 前提：必须紧接一次成功的 `--import` 之后用（依赖 `import_state.json`）。如果这个文件丢了、
  或当初是浏览器插件导入的，就没有映射，只能删除重导。

---

## 隐私

- `mem_out/`、`exports/`、`*.log`、`*_state.json` 默认都在 `.gitignore` 里——
  **导出数据和个人状态不要提交进仓库**。
- `samples/` 全是手工造的合成数据（"chunk probe"、"管道验证会话 7731"），可安全用于自检。
- 想验证链路又不写库：`python deepseek_to_mem.py samples/sample_crawl_style.json --import --dry-run`。

## 测试

```bash
pip install pytest
python -m pytest -q
```

测试是黑盒的：只调 CLI，覆盖三种输入结构、`--inspect` / `--convert` / `--limit` / `--stamp` /
`--include-think` / `--attachments`，以及 `--dry-run` 的零写入保证。不依赖 `nmem`，没装 Mem 也能跑；
GitHub Actions 在 Python 3.10 / 3.12 / 3.13 上跑同一套。

## 已知限制

- `nmem` 的路径发现与 `run_import.ps1` 都是 Windows 优先；macOS / Linux 请用 `--nmem` 显式指定。
- 依赖 Mem 的 `nmem threads import/append/distill` CLI 行为；Mem 升级改动这些子命令时脚本需要跟着改。
- 只处理 DeepSeek 导出格式；其它平台的导出结构未做适配（欢迎 PR）。

## 贡献

Issue / PR 都欢迎，尤其是：新的导出结构（DeepSeek 改版）、macOS / Linux 下的 `nmem` 路径发现、
更多平台的导入目标。

## License

[MIT](LICENSE)

---

<details>
<summary>English</summary>

**deepseek2mem** moves your entire DeepSeek web chat history into [Nowledge Mem](https://nowledge.ai)
as message-level threads you can search and reuse.

Two steps: export your data (the official "Export all data" zip is preferred; a browser-console
script is included as a fallback), then run `python deepseek_to_mem.py <export> --import` to convert
and push everything through the local `nmem` CLI. It stamps original conversation timestamps, chunks
long threads, resumes after interruption, and relies on Mem's content-level dedup.

Unofficial project — not affiliated with DeepSeek or Nowledge Labs. Only export your own data.
MIT licensed. Tests: `python -m pytest -q`.

</details>
