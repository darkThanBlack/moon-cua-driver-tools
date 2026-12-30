# wechat — 微信操作（给 agent 用）

把微信常见操作封装成确定性 CLI，供宿主机上的其他 agent 直接调用；模型只做需要语义判断的事（判断新消息、生成回复、决定点哪个结果），OCR、坐标换算、键鼠操作和失败分类由脚本完成。

所有命令在仓库根目录执行：

```bash
cd ~/Documents/github/moon-cua-driver-tools
python3 -m wechat.<模块> ...
```

前置条件：macOS，`cua-driver` 已安装并授权，微信 4.x 已登录并运行；首次调用会自动编译 `tools/ocr`。

## 能力速查

| 想做什么 | 命令 |
|---|---|
| 打开某个联系/群的聊天 | `python3 -m wechat.find_chat --name "精确显示名"` |
| 读取当前打开的聊天 | `python3 -m wechat.read_chat --name "显示名" --wxid "wxid_xxx" --brief` |
| 发送消息 | `python3 -m wechat.send_message --name "显示名" --text "内容"` |
| 监听新消息事件 | `python3 -u -m wechat.watch_messages --interval 2` |
| 记录已核实的消息文本 | `python3 -m wechat.record_message --wxid "wxid_xxx" --timestamp 1798104634.875 --text "文本"` |

输出约定：每个命令打印一个 JSON 对象，带 `ok` 布尔值，失败带 `error`（结构化错误码）；退出码 0 表示 `ok=true`。`watch_messages` 是常驻事件流（JSON Lines），不适用该约定。

---

## `wechat.find_chat` — 找联系人并打开聊天

只打开目标聊天并校验标题，**不发送任何消息**。

```bash
python3 -m wechat.find_chat --name "精确的联系人名或群名"
```

| 参数 | 说明 |
|---|---|
| `--name` | 必填。联系人或群名的精确显示名（空白会被规范化；群名带/不带成员数后缀均可） |
| `--evidence` | 保留调试截图，返回 `evidence_dir` |
| `--no-fast` | 跳过快速路径强制走搜索（仅调试用，正常不用） |

**行为保证**

- 不改用户状态：临时使用的剪贴板内容会恢复；会临时激活微信，结束时切回原来的前台 App（结果带 `front_before` / `restore`）
- 窗口尺寸动态获取（`list_windows` 当前 bounds），只校验最小 760×560，不假定固定尺寸或位置
- 快速路径：当前聊天标题已是目标（`via=current_chat`）或侧栏可见（`via=visible_list`）直接成功；否则走搜索（`via=search`）

**输出字段**：`ok`、`via`、`observed_title`、`title_matched`、`chosen_section`、`main{pid, window_id, bounds}`、`timings`、`total_ms`；失败时有 `error` 及上下文（`sections`、`section_first_rows`、`candidates`、`detail` 等）。

**错误码与 agent 处理建议**

| `error` | 含义 | 建议 |
|---|---|---|
| `wechat_not_running` / `main_window_missing` | 微信未运行 / 没有主窗口 | 结束流程，提示用户打开微信 |
| `geometry_changed` | 微信主窗口小于 760×560 | 提示用户调大窗口后重试 |
| `bring_to_front_failed` / `window_not_ready` | 无法激活或被遮挡 | 稍后重试或提示用户把微信窗口挪出遮挡 |
| `cleanup_failed` | 残留弹层清不掉 | 提示用户手动关闭微信弹层 |
| `popup_not_found` | 搜索后结果弹层未出现 | 可重试一次 |
| `not_found_no_whitelisted_section` / `not_found` | 没有匹配的联系/群 | **不要猜**；报告用户或换更精确的名字 |
| `ambiguous` | 多个分区都命中（`candidates` 列出） | 不点击；交给用户确认 |
| `click_failed` / `popup_not_closed` | 点击结果行失败 / 弹层未关闭 | 可重试一次 |
| `title_mismatch` | 打开后的标题与目标不符 | 不要发送消息；重试或报告用户 |

---

## `wechat.read_chat` — 读取当前聊天上下文

**只读当前已打开的聊天窗口，不寻人、不切换聊天**；调用前必须先由 `find_chat` 打开目标聊天。

```bash
python3 -m wechat.read_chat --name "显示名" --wxid "wxid_xxx" --brief
```

| 参数 | 说明 |
|---|---|
| `--name` | 可选。传了就校验顶部标题，不符返回 `title_mismatch` |
| `--wxid` | 可选。原样回显在输出中 |
| `--brief` | 推荐给 agent：只输出 `ok/error/target/wxid/observed_title/title_matched/current_time/current_epoch/timestamps/lines` |
| `--evidence` | 保留截图目录 |

**输出要点**

- `current_time` / `current_epoch`：脚本执行时的当前时间
- `timestamps`：屏幕上识别到的时间分割标签及解析后的绝对时间（`datetime` / `epoch`）
- `lines`：聊天区 OCR 行，带窗口坐标、`direction`（`in` / `out` / `system` 启发式，按左右半区判断）、所属 `timestamp_label` 与 `datetime`
- `window` / `ocr_items`：仅完整模式输出

**注意**：一次会 OCR 出屏幕上的历史消息。agent 必须结合 `current_time`、事件 `timestamp` 和每行的 `datetime` 判断哪些属于本次新消息，不能把旧历史当成新消息记录或回复。

---

## `wechat.send_message` — 发送消息

```bash
python3 -m wechat.send_message --name "显示名" --text "内容" [--dry-run] [--evidence] [--require-away]
```

流程：`find_chat` 打开并校验聊天 → 聚焦输入框并清空 → 粘贴文本 → 点击发送。

- `--dry-run`：只清空并粘贴文本，**不点发送**，用来验证寻人和输入框
- `--require-away`：点击「发送」前复核离场状态（`$CUA_TMP_DIR/away.flag` 不存在、且上次 `cua-driver` 调用之后没有他人键鼠输入）；不满足则放弃发送，返回 `ok=false`、`error=away_check_failed:<reason>`（`away_flag` / `recent_input`）。配合 `core.away_guard` 使用，默认不启用
- **不验证发送结果、不重试**：是否发出、是否需要重发由 agent 看结果判断（避免脚本盲目重试造成重复发送）
- 失败返回 `ok=false`；`error` 可能是 `find_chat_failed:<code>`、`main_window_unknown`、`window_not_ready`、`driver_error:...`
- 成功返回 `ok=true`、`dry_run`、`dispatched`（真实发出为 `true`）、`send_point`、`main`、`find`、`front_before`、`restore`、`timings`、`total_ms`
- 结束后同样恢复用户原本的前台 App 和剪贴板

---

## `wechat.watch_messages` — 监听新消息事件

常驻进程：轮询 macOS 通知中心数据库，只在有新微信通知时向 stdout 打印事件，无事件时静默。不操作界面、不发送消息。

```bash
python3 -u -m wechat.watch_messages --interval 2 --merge-window 4 [--pid-file PATH]
```

- `--interval`：轮询间隔秒，默认 2 秒
- `--merge-window`：连续事件的静默合并窗口，默认 4 秒（窗口内的多条事件一次性连续输出，便于 agent 按同一个 `wxid` 批处理）
- `--pid-file`：启动时把自己的 pid 写入该文件（退出时清理），供 `core.away_guard --kill-pidfile` 读取
- 启动时以当前最新通知为基线，不回放历史消息；stderr 第一行输出 `watch ready baseline=...`
- 事件行（stdout，每行一个 JSON）：`{"wxid":"wxid_xxx","timestamp":1798104634.875}`

**事件字段**：`wxid` 是通知里的 `chatname`（单聊 wxid / 群 `<id>@chatroom` / 系统通知 `notifymessage`），`timestamp` 是通知入库时间（Unix 秒）。**不含消息正文和显示名**，正文需要 `find_chat` + `read_chat` 获取。

**如何配合 agent**：用 Claude Code 的 `Monitor` 工具（`persistent: true`）监听 stdout 每行事件，或交给 launchd 常驻。

**监听运行时提示词**（本文件是命令参考手册，下面是在线运行监听时交给 agent 的 prompt / 角色设定）：

- [`WATCH_PROMPT.md`](WATCH_PROMPT.md) — 基础 prompt：启动方式、事件格式、标准处理链路、上下文压缩、异常处理
- [`WATCH_ROLE_SERVER.md`](WATCH_ROLE_SERVER.md) — 角色：服务器小号监听（高权限、身份卡口吻、简短回复）
- [`WATCH_ROLE_LOCAL.md`](WATCH_ROLE_LOCAL.md) — 角色：本机监听 · 用户长期未处理时 Agent 接管（初稿）

**注意**

- 系统会清理通知历史，通知库只适合当**实时事件源**，不是历史存储；历史上下文请用 `read_chat`
- 通知正文可能只是占位「你收到了一条消息」，不要依赖它
- 同一个 `wxid` 的一批事件建议只 `find_chat` / `read_chat` 一次；多个 `wxid` 分组串行处理

---

## `wechat.record_message` — 记录已核实的消息

OCR 读出真实消息文本后调用，把消息按 `wxid + timestamp` 关联落盘（JSON Lines，append-only，幂等去重）。

```bash
python3 -m wechat.record_message --wxid "wxid_xxx" --timestamp 1798104634.875 --text "真实消息文本"
```

- 仅在设置了 `CUA_MESSAGES_DIR` 时写入：`messages.jsonl`（全部）和 `chats/<safe wxid>.jsonl`（按会话分文件）；未设置时返回 `written: 0`，不生成文件
- 只记录收到的消息；发送出去的内容不记录

---

## 典型流程：微信新消息自动回复

```
watch_messages（Monitor 常驻监听 stdout 事件）
  → 过滤白名单 wxid / 忽略 notifymessage
  → python3 -m wechat.find_chat --name "显示名"
  → python3 -m wechat.read_chat --name "显示名" --wxid "wxid_xxx" --brief
  → 结合 current_time 与事件 timestamp 区分旧历史与新消息
  → python3 -m wechat.record_message --wxid ... --timestamp ... --text "真实消息"
  → 生成短回复 → python3 -m wechat.send_message --name "显示名" --text "回复内容"
  → 看返回的 ok / dispatched，决定是否结束
```

- 同一批同一 `wxid` 的多条事件合并处理（一次 `find_chat`/`read_chat`，分别 `record_message`，只回一条）
- 任一步返回 `ok=false` 都不要猜、不要盲发；记录错误并按情况结束本条处理
- 角色（服务器小号 / 本机接管）与完整在线规则见上面的 `WATCH_PROMPT.md` 及角色文档

---

## 环境变量

| 变量 | 默认值 | 用途 |
|---|---|---|
| `CUA_TMP_DIR` | 系统临时目录下的 `cua`（`$TMPDIR/cua`） | 截图/OCR 临时目录；脚本用完即删 |
| `CUA_RUNS_DIR` | 未设置（不落盘） | 每次运行的元数据 JSON：`find_*.json` / `read_*.json` / `send_*.json` |
| `CUA_MESSAGES_DIR` | 未设置（不落盘） | 监听事件 `events.jsonl`、消息 `messages.jsonl` 与 `chats/<wxid>.jsonl` |

所有目录支持 `~` 展开；`CUA_RUNS_DIR` / `CUA_MESSAGES_DIR` 只有显式设置时才创建并写入，默认不生成任何落盘文件。示例：

```bash
export CUA_TMP_DIR="$HOME/.cache/cua/tmp"
export CUA_RUNS_DIR="$HOME/.cache/cua/runs"
export CUA_MESSAGES_DIR="$HOME/.local/share/cua/messages"
```

---

## 行为边界（重要）

- **`find_chat` 无副作用**（不发送消息）；**`send_message` 会真实发出**，确认用户意图后再调用；不确定时先用 `--dry-run`
- 同一时刻不要并发跑多个微信脚本（会争抢前台窗口和 Vision OCR）；按顺序调用
- `read_chat` 只读当前窗口、不切聊天；输出包含屏幕上的历史消息，务必按时间区分新旧
- 微信主窗口最小 760×560（否则 `geometry_changed`）；不要假定微信窗口的固定尺寸或位置
- 通知事件只有 `wxid + timestamp`，没有正文和显示名；`find_chat` 按显示名匹配，需要自己维护 `wxid → 显示名` 映射或向用户确认
- `send_message` 不验证、不重试：看返回的 `ok` / `dispatched` 自行决定
- `--evidence` 会生成临时目录，排查完可清理；默认无落盘
- `watch_messages` 是常驻进程，用 `Monitor(persistent: true)` 或 launchd 启动，不要前台阻塞等待它退出
- 窗口/弹层/SOP 实现细节见 `config.py` 与 `find_chat.py` 内注释
