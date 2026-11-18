# DeepSeek 网页端聊天记录 → Nowledge Mem 导入

一套两步管道：从 DeepSeek 网页端把全部会话取出来（JSON），再逐会话写入你本机的 Nowledge Mem。
本目录里的脚本都已在你这台机器上实测跑通（Mem 本地服务 v0.10.119，`nmem` CLI 可用）。

---

## 目录里有什么

| 文件 | 作用 |
|---|---|
| `ds_export_browser.js` | 贴在 chat.deepseek.com 浏览器控制台里的导出脚本（取数据） |
| `deepseek_to_mem.py` | 解析导出文件 → 每个会话一份 Mem 可识别的 JSON → 调 `nmem` 写库 |
| `run_import.ps1` | Windows 便捷入口：自动找下载目录里的 DeepSeek 导出文件，跑 inspect / import |
| `stamp_existing.py` | 给**已经导入**的会话补一条「会话时间」记录（不删除、不重导） |
| `samples/` | 三种输入结构的样例，可用来空跑自检 |

---

## 关于你装的 Nowledge Mem 浏览器插件

批量导入**不需要**它。插件是「单页一键剪藏」（ChatGPT / Claude / Gemini / Perplexity 页面），
DeepSeek 不在它的一键列表里，而且逐页点几百次不现实。本管道直接把数据喂给本机的
`nmem` CLI（内部走 `127.0.0.1:14242` 本地服务），一次跑完全部会话。
插件留着日常补录单个页面就好，两者不冲突。

---

## 第 1 步：把 DeepSeek 数据取出来（两条路，任选其一）

### 路 A（推荐，最稳）：浏览器控制台脚本
1. 浏览器登录 **https://chat.deepseek.com**（网页版，不是客户端）。
2. `F12` → Console → 粘贴 `ds_export_browser.js` 全部内容 → 回车。
3. 先自检：`ds2m.probe()` —— 会打印会话字段、消息字段、以及官方导出任务状态。
4. 再二选一：
   - `ds2m.official()` —— 触发 DeepSeek 官方「导出所有数据」任务，轮询到完成后自动下载官方文件。
     官方包生成需要几分钟；如果这次没好，几分钟后重跑一次 `ds2m.official()` 就能拿到文件。
   - `ds2m.crawl()` —— 直接翻会话列表 API + 历史消息 API，把全部会话抓成一个
     `deepseek_crawl_YYYY-MM-DD.json`。先小样本可以用 `ds2m.crawl({maxChats: 20})`。
5. 数据量大时建议 `ds2m.crawl({delayMs: 500})`，对 DeepSeek 友好些，也不容易撞频控。

> 如果 `probe()` 报鉴权失败：刷新页面确认已登录；或在 Network 面板里找任一 `/api/v0/` 请求，
> 复制 Request Headers 里 `Authorization: Bearer ` 后面那串，然后执行
> `__ds2mSetToken("<粘贴的字符串>")`，再重试。

> **`ds2m.official()` 自动下载失败是正常现象**（实测）：脚本能拿到下载地址，但官方包放在华为云 OBS
> 上，那个地址没有开跨域，浏览器不让在 `chat.deepseek.com` 页面里直接抓取它，于是报
> `blocked by CORS policy` / `Failed to fetch`。脚本随即会把链接打出来并自动帮你点开——
> 手动点链接下载即可，或者干脆走下面的路 B。**下载到手就已经成功了，不用再折腾脚本。**
> 官方包是 **zip**（不是单个 json），`deepseek_to_mem.py` 认得它，直接传 zip 路径就行。

### 路 B（零脚本）：DeepSeek 设置里手动导出
DeepSeek 网页端 **设置 → 导出所有数据**（对应 `/api/v0/export_all`），完成后页面会给下载链接，
把下载到的 JSON 留着即可，直接进第 2 步。

---

## 第 2 步：转换并导入 Nowledge Mem

```powershell
cd "C:\Users\ZAlex\Documents\Strata\Workspace\deepseek2mem"

# 1) 先看结构，确认脚本认得你的文件（不写任何数据）
python deepseek_to_mem.py "$env:USERPROFILE\Downloads\deepseek_crawl_2026-11-17.json" --inspect

# 2) 小样本试跑 3 个会话
python deepseek_to_mem.py <导出文件> --import --limit 3

# 3) 全量导入
python deepseek_to_mem.py <导出文件> --import --stamp --library

# 或者用便捷入口（默认在 Downloads 里找最新的 DeepSeek 导出）
.\run_import.ps1 -Mode inspect
.\run_import.ps1 -Mode import
```

导入后核验：

```powershell
nmem threads list --limit 20          # 看新会话
nmem threads show <thread_id>         # 看消息（默认只列前 10 条，用 total_messages 判断总数）
nmem threads search "某个 DeepSeek 会话里的关键词"
```

---

## 常用开关

| 开关 | 说明 |
|---|---|
| `--inspect` | 只打印结构与首条样本，不做任何写入。第一次务必先跑这个 |
| `--import` | 转换并写入 Mem |
| `--dry-run` | 打印导入计划，不写库 |
| `--limit N` | 只处理前 N 个会话（试跑） |
| `--since YYYY-MM-DD` | 只导入更新时间不早于该日期的会话 |
| `--stamp` | 在会话开头加一条 `system` 消息保存原始时间（见下方"实测要点"） |
| `--md` | 额外输出人可读的 Nowledge 交换格式 Markdown，便于存档或人工检查 |
| `--chunk-size 80` | 超长会话分批导入（`import` + `append`），默认 80，`0` 关闭 |
| `--distill` | 导入后调用 `nmem threads distill` 把会话提炼成结构化记忆（会消耗模型额度） |
| `--library` | 把原始导出文件也加入 Mem Library 作为存档 |
| `--space <名字>` | 导入到指定 Space |
| `--force` | 忽略本地进度记录（`mem_out/import_state.json`）重新导入 |
| `--nmem <路径>` | 手动指定 nmem 可执行文件 |
| `--include-think` | 官方导出包：把模型思考过程（THINK 片段）也写进消息正文 |
| `--include-tools` | 官方导出包：把联网搜索记录、引用网页等工具记录也写进正文 |
| `--main-branch` | 官方导出包：只保留当前主分支回复，丢弃重新生成的其它版本 |
| `--attachments` | 官方导出包：把上传过的图片/文件解到 `mem_out/attachments/`（配 `--library` 可存进 Mem Library） |

---

## 已经导入了、后来才想加「会话时间」怎么办（`stamp_existing.py`）

Mem **不保存消息的原始时间戳**（导入后消息的 `timestamp` 是 `null`），所以时间信息只能靠
脚本写的一条 `system` 记录。如果你先跑了不带 `--stamp` 的导入，之后才想要时间，
**不需要删掉重导**：

```powershell
cd "C:\Users\ZAlex\Documents\Strata\Workspace\deepseek2mem"

# 1) 先核对：能对上多少个已导入的会话（不写库）
python stamp_existing.py exports\deepseek_export_2026-11-17.zip --dry-run

# 2) 正式补（1052 个会话约 13 分钟）
python stamp_existing.py exports\deepseek_export_2026-11-17.zip --delay 0.2
```

它怎么对上你库里的会话：导入时每个会话的标识是 `stable_hash(会话id, 标题, 消息条数)`，
连同 Mem 返回的 `thread_id` 一起记在 `mem_out/import_state.json`。脚本用**同一份导出包**、
**同一套默认解析参数**重算这个标识，于是能精确定位每个 thread，只追加一条时间记录，
不碰正文，也不影响库里其它来源（插件、hermes 等）的数据。

要点（实测）：
- 时间记录是 `append` 上去的，所以落在**会话末尾**（不是开头）。要它出现在开头只能删除重导。
- 追加的是一条 `role=system` 消息，内容形如：`会话时间 2026-09-15 00:22 → 2026-09-15 01:04 · 来源 DeepSeek`。
- 重复运行安全：已补过的记在 `mem_out/stamp_state.json` 会跳过；每次追加还带 `--idempotency-key`，
  Mem 侧也按内容去重。中断后重跑同一条命令即续传。
- 核对单个会话：`nmem threads show <thread_id> --offset 15 -n 4`（`show` 默认只列前 10 条，要看尾巴用 `--offset`）。
- 前提：必须接着一次成功的 `--import` 之后用（依赖 `import_state.json`）。
  如果你的 `import_state.json` 丢了或当初是浏览器插件导入的，就没有这个映射，只能删除重导。

---

## 官方导出包（zip）的真实结构 —— 已用你这份真实导出包验证

`ds2m.official()` 下载下来的是一个 zip（`export_format_version: 3`）：

```
manifest.json                      {"export_format_version":3}
user.json                          账号信息
chat_session_index.json            会话摘要（id/title/message_count/时间）
chat_sessions/<会话id>.json        每个会话一个文件（消息树 + 片段）
chat_sessions/<会话id>_files/...   你上传过的图片/文件（二进制）
```

会话文件：`{id, title, pinned, current_message_id, inserted_at, updated_at, messages:[...]}`；
每条消息：`{id, parent_id, role: USER|ASSISTANT, status, inserted_at(ISO), fragments:[{type, ...}]}`。

片段类型与这份导出包里的实际数量：

| 片段类型 | 数量 | 默认是否入库 |
|---|---|---|
| `REQUEST` 你说的话 | 2050 | ✅ |
| `RESPONSE` / `TEMPLATE_RESPONSE` 回答正文 | 1974 / 88 | ✅ |
| `THINK` 思考过程 | 3103 | ❌ 加 `--include-think` 才写 |
| `TOOL_SEARCH` / `TOOL_OPEN` 联网搜索与引用网页 | 1447 / 3484 | ❌ 加 `--include-tools` 才写 |
| `FILE` 你上传的附件 | 60 | ✅ 写成「[用户附件] 图片: 文件名」 |
| `CONTENT_RISK` / `TIP` 平台提示语 | 480 / 1 | ❌ |
| `READ_LINK` / `TOOL_FIND` / `TOOL_IMAGE_SEARCH` | 48 | ❌ |

这份导出包的实测数字：
- **1052** 个会话、**4172** 条消息，单会话最多 **42** 条，没有空会话。
- 默认策略保留 **4113** 条消息（丢掉 59 条「只有思考、没有正文」的半截回复；`--include-think` 能多留 39 条）。
- 保留全部分支 4113 条，只留主分支 3862 条 → 其中 **251 条**是重新生成的另一版回答。
- 消息状态：FINISHED 4011、TIMEOUT 85、INCOMPLETE 73、CONTENT_FILTER 3；非 FINISHED 的回复正文末尾会加一行
  `[该回复在 DeepSeek 端状态：TIMEOUT]`，免得你以为是自己丢的内容。
- 全量导入 **1052 个会话 / 4113 条消息**，耗时约 **25 分钟**（`--delay 0.3`），失败 0；中途断了重跑同一条命令即可续跑。
- 时间字段是 ISO（`2026-09-14T16:29:55.165Z`），脚本能识别（`--stamp` 已适配 ISO；早期版本只认 epoch，已修）。


---

## 实测要点（这些是跑出来的结论，不是猜的）

1. **必须走 JSON，不要走 Markdown。**
   `nmem threads import --file xxx.md` 会把整篇 Markdown 塞成 **1 条**消息（我用官方示例文件验证过），
   消息级拆分、检索、提炼都会变差。所以本脚本默认输出 `{"title": ..., "messages": [{"role","content"}]}`。
2. **Mem 不保存你消息的原始时间戳。** 我在 messages 里带 `created_at` 时，落库后 `timestamp: null`。
   所以想要时间信息，用 `--stamp`：它会在会话开头插入一条
   `system` 消息「会话时间 2025-02-19 08:00 → 2025-02-20 05:20 · 来源 DeepSeek」（`system` 角色实测可用）。
3. **Mem 自带内容级去重。** 同一份内容重复导入不会重复建 Thread，日志会显示「Mem 内容去重」。
   换句话说，中途断了直接重跑 `--import` 就是安全的续传；`import_state.json` 只是本地进度缓存。
4. **超长会话分批有效。** 90 条消息的会话按 40 条分 3 批（`import` + 两次 `append`）导入，落库 `total_messages = 90`，顺序正确。
5. **重新生成（分支回复）会被保留。** DeepSeek 的消息是 parent_id 树；脚本按父→子、同级按时间排序展开，
   所以一条提问下的多个回答版本都会进入同一个 Thread。用 `--md` 输出的 Markdown 里会有分支提示行。
6. **`nmem threads show` 默认只列前 10 条消息**，别被它误导；看 `total_messages`。
7. 会话列表 API 的翻页游标有两种模式，脚本先试 `lte`（从新到旧），失败自动退回 `gte`；会话按 id 去重。

---

## 导入完成后可以做的两件事

```powershell
# 让 Mem 对导入的会话建记忆（可选，逐条消耗模型额度）
nmem threads distill <thread_id>

# 或者跑一次批量后台加工（看你自己 Mem 的 provider 配置是否就绪）
nmem feed inbox
nmem stats
```

---

## 隐私说明

取数脚本只在你自己已登录的 DeepSeek 标签页里运行，产出的是本地 JSON 文件；
导入走本机 `127.0.0.1:14242`（Nowledge Mem 本地服务）。没有任何数据发到第三方。
