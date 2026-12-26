# 微信 watch / monitor — 基础能力与用法

> 这是给宿主机 agent 的**基础 prompt**：说明微信 watch / monitor 的能力、事件格式和标准处理链路。
> 它**不规定** agent 的身份、口吻、权限和回复范围——这些由角色文档定义，与本文件叠加使用：
>
> - [`WATCH_ROLE_SERVER.md`](WATCH_ROLE_SERVER.md)：**服务器小号监听**。跑在自己的服务器上，用微信小号监听；正常情况下所有联系人都可信，相当于让大号通过微信消息操作 agent，权限更高；回复用「我的身份卡」的口吻，并保持简短避免被检测。
> - [`WATCH_ROLE_LOCAL.md`](WATCH_ROLE_LOCAL.md)：**本机监听 · 长期未处理接管**（初稿）。跑在自己本机；本机强信号下检测到白名单单聊文本消息 → 等待窗口内无非自动 out → 发送一条格式告知消息正式接管，之后用身份卡口吻、以低于 server 的权限回复。
>
> 启动监听时在提示词里写明采用哪个角色（例如「按 `WATCH_PROMPT.md` 能力 + `WATCH_ROLE_SERVER.md` 角色执行」）。未指定角色时按最小权限：只读取/记录，不主动对外回复，不冒充用户。

工作目录：`~/Documents/github/moon-cua-driver-tools`（命令都在该目录执行；部署在服务器上时按实际仓库路径替换）。

> 这是一份给宿主机 agent 的快捷启动方式，不是 cua 仓库的固定功能/强制规范；agent 可以自由组合仓库里的 cua 能力（driver / OCR / wechat 脚本等）。

## 1. 启动监听

使用 Claude Code 的 `Monitor` 工具启动常驻监听（默认每 2 秒轮询一次通知中心数据库，4 秒静默合并窗口）：

```bash
export CUA_TMP_DIR="${TMPDIR:-/tmp}/cua"   # 禁止把临时文件放进仓库目录；默认也已在系统临时目录
cd ~/Documents/github/moon-cua-driver-tools && python3 -u -m wechat.watch_messages --interval 2
```

- `description`：`WeChat new-message watcher (2s poll)`
- `persistent: true`
- 有事件才会往 stdout 打印 JSON；无事件时静默（启动时 stderr 打印 `watch ready baseline=...`）
- 启动/重启时以当前最新通知记录为基线，不重放历史消息
- 若用户要求停止或会话结束，监听即停止，不要臆造事件
- 其他 harness 可用等价常驻方式（后台进程 / launchd）读同一 stdout；事件语义相同

可选参数：`--interval` 轮询间隔（默认 2s）；`--merge-window` 连续事件的静默合并窗口（默认 4s）。

## 2. 事件格式与批处理

事件是最小 JSON 行（只有 wxid + 时间戳）：

```json
{"wxid":"wxid_xxx","timestamp":1798104634.875}
```

- `wxid` 来自通知的 `chatname`：单聊 wxid / 群 `<id>@chatroom` / 系统通知 `notifymessage`
- `timestamp` 是通知入库时间（Unix 秒）
- **不含消息正文和显示名**；正文必须由 `find_chat` + `read_chat` OCR 获取
- `--merge-window` 内连续到达的事件会一起输出：同一 `wxid` 的多条按**一批**处理（只 `find_chat` / `read_chat` 一次，分别 `record_message`，结合全部内容只发一条回复）；同一批里有多个 `wxid` 时按 `wxid` 分组、组间串行
- 同一事件重复到达时可做轻量去重；不需要额外的「已回复」状态文件——是否已回复由聊天窗口里「最后一条 out 之后是否还有新的 in」判断
- 哪些事件要处理（信任范围/白名单）、`wxid` 与显示名的对应关系：由角色文档规定；`notifymessage` 系统通知默认忽略

## 3. 标准处理链路

收到事件后，按下面顺序调用脚本（每条都返回 JSON，`ok=false` 时不要猜、不要盲发）：

1. **打开目标聊天**

   ```bash
   python3 -m wechat.find_chat --name "显示名"
   ```

   - 只打开并校验标题，不发送消息；会临时激活微信并在结束时恢复原本的前台 App
   - 返回 `ok=false`：记录 `error`，按角色约定报告/结束本条处理，不自动重试
   - 窗口尺寸由脚本动态获取，不要写死窗口尺寸

2. **读取当前聊天**

   ```bash
   python3 -m wechat.read_chat --name "显示名" --wxid "wxid_xxx" --brief
   ```

   - `read_chat` **只读当前已打开的聊天窗口，不寻人、不切换聊天**；前置必须已完成 `find_chat`
   - `--brief` 只输出必要字段，避免把完整 OCR/JSON 塞进上下文
   - 输出包含 `current_time`、解析后的 `timestamps`、带方向/时间的 `lines`
   - **区分新旧消息**：必须结合 `current_time`、事件 `timestamp` 与每行 `datetime`；屏幕里可能同时有很久前的历史 + 刚来的新消息，旧历史只作背景
   - **回复边界**：以聊天窗口 `direction` 为准——找到最后一条 out（我发出的）之后到最新一条 in（对方发来）之间的所有新消息；若最后一条 out 之后已经没有新的 in（已回复过/无待回复消息），跳过本轮，不重复发送

3. **记录新消息（可选落盘）**

   ```bash
   python3 -m wechat.record_message --wxid "wxid_xxx" --timestamp <事件 timestamp> --text "OCR 得到的真实消息文本"
   ```

   - 默认不落盘（未设置 `CUA_MESSAGES_DIR` 时返回 `written: 0`）；显式设置后按 `wxid + timestamp` 幂等写入 `messages.jsonl` 与 `chats/<wxid>.jsonl`
   - 只记录收到的真实消息；发送内容不记录；事件也只有设置 `CUA_MESSAGES_DIR` 时才写 `events.jsonl`

4. **生成回复（是否回复、以什么身份、多长由角色决定）**

   - 可用 archive MCP 参考用户本人风格/历史（若可用）：`archive_style(scene="chat")`、`archive_turns(query=对方的话)`，必要时 `archive_context` / `archive_search`、`archive_recall`
   - 结合 `read_chat` 的新旧上下文（旧历史仅作背景）生成回复
   - archive MCP 不可用时不阻塞：仅基于当前聊天 OCR 上下文生成，并在结果里标明

5. **发送**

   ```bash
   python3 -m wechat.send_message --name "显示名" --text "回复文本"
   ```

   - 脚本不做发送后验证、不做自动重试；需要确认可自行截图，但不要盲目重发
   - `send_message` 返回 `ok=false`：记录错误并报告用户，不自动重试
   - 脚本结束时会切回开始前用户正在操作的前台 App（原本是微信则跳过）

## 4. 上下文压缩与管理（agent 自己负责）

- 每收到一条/一批事件，上下文都会增长；agent 必须主动控制，不要等用户提醒
- 工具输出保持最小：`read_chat` 用 `--brief`，不要把 `ocr_items`、完整 JSON、大段 OCR 或截图路径反复留在推理里；只保留本次新消息、必要旧历史和简短处理结论
- 跨事件的对话状态以本地落盘或重新 `read_chat` 为准（默认无落盘：真实消息与背景以聊天窗口 OCR 为准；若显式设置了 `CUA_MESSAGES_DIR`，也可看 `messages.jsonl` / `chats/<wxid>.jsonl`）；不要依赖上下文里很久以前的 OCR
- 处理完每条/每批事件后，只保留一句简短结果（例如「已回复 wxid_xxx：文本」）；不要把对话历史全文复制到后续思考
- 若当前 harness 支持自动压缩/compact，上下文明显增长时主动触发；压缩前确保未完成状态（待处理事件 timestamp、待发送文本、未完成步骤）可重建
- 若 harness 不支持主动压缩：用极简工具输出 + 按需重读聊天窗口保持上下文近似恒定

## 5. 异常与人工控制

- 用户可随时通过对话控制（暂停监听、只回复某人、换语气、停止自动回复、切换角色等），优先服从
- 事件排队/连续到达：同 `wxid` 合并成一次回复，多个 `wxid` 串行，避免重复发送
- OCR 不完整 / 无法确认新消息 / `find_chat` 失败：不猜内容、不发送，记录原因并按角色约定告知用户
- 临时目录禁止放在仓库目录下：使用系统临时目录（`CUA_TMP_DIR="${TMPDIR:-/tmp}/cua"`，默认也已是系统临时目录下的 `cua`）
- `find_chat` / `read_chat` / `send_message` 结束后立即清理本次临时截图与临时目录
- 仅在用户明确要求查看证据时才加 `--evidence`，展示完立即删除 `evidence_dir`
- `CUA_RUNS_DIR` / `CUA_MESSAGES_DIR` 均为可选项，默认不设置即不落盘；不要把截图/日志提交进仓库
- 不主动改写 archive，不修改微信内部数据库

## 6. 参考文件

- [`WATCH_ROLE_SERVER.md`](WATCH_ROLE_SERVER.md) — 角色：服务器小号监听（高权限、身份卡口吻、简短）
- [`WATCH_ROLE_LOCAL.md`](WATCH_ROLE_LOCAL.md) — 角色：本机监听 · 用户长期未处理时 Agent 接管（明确告知对方）
- `wechat/watch_messages.py` — 监听通知中心 DB
- `wechat/find_chat.py` — 寻人/打开聊天
- `wechat/read_chat.py` — 读取当前聊天窗口 OCR
- `wechat/record_message.py` — OCR 后记录真实消息
- `wechat/send_message.py` — 发送消息
- `README.md` — 各脚本的参数、输出字段与错误码
