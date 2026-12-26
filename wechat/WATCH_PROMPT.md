# 微信监听自动回复 — Agent 快捷启动提示词

> 这是一份给宿主机 agent 的**快捷启动方式**，不是 cua 仓库的固定功能/必须遵守的规范。
> 本机 agent 可以自由组合 `~/Documents/github/moon-cua-driver-tools` 里的 cua 能力（driver / OCR / wechat 脚本等），后续也不止于微信；这里只是「开启微信监听 + 自动回复」这一场景的现成起手式。
> 当用户说「开启微信监听/自动回复」时，可按下面流程启动并维持。

工作目录固定为 `~/Documents/github/moon-cua-driver-tools`，命令都在该目录执行。

## 1. 启动监听

使用 Claude Code 的 `Monitor` 工具启动常驻监听（默认每 2 秒轮询一次通知中心数据库，4 秒静默合并窗口）：

```bash
export CUA_TMP_DIR="${TMPDIR:-/tmp}/cua"   # 禁止把临时文件放进 ~/Documents/github/moon-cua-driver-tools；默认也已在系统临时目录
cd ~/Documents/github/moon-cua-driver-tools && python3 -u -m wechat.watch_messages --interval 2
```

- `description`：`WeChat new-message watcher (2s poll)`
- `persistent: true`
- 有事件才会往 stdout 打印 JSON；无事件时静默
- 启动/重启时以当前最新通知记录为基线，不重放历史消息
- 若用户要求停止或会话结束，监听即停止，不要臆造事件

## 2. 收到事件

最小事件格式（只有 wxid + 时间戳）：

```json
{"wxid":"wxid_xxx","timestamp":1798104634.875}
```

- `wxid` 来自通知的 `chatname`：单聊 wxid / 群 `<id>@chatroom` / 系统 `notifymessage`
- `timestamp` 是通知入库时间（Unix 秒）
- 不含消息正文和显示名；正文必须由 `read_chat` OCR 获取
- `--merge-window`（默认 4s）内连续到达的事件会被一起输出，Monitor 会合成一条通知；同一 `wxid` 的多条按**一批**处理：只 `find_chat`/`read_chat` 一次，分别 `record_message`，结合全部内容只发一条回复
- 同一批里若有多个 `wxid`：按 `wxid` 分组，组间串行处理

## 3. 事件处理流程

1. **过滤**
   - 默认不设白名单：处理收到的聊天事件，忽略 `notifymessage` 系统通知。
   - 仅在本机调试或用户明确指定时，才按 `wxid -> 显示名` 临时过滤；远端小号无需白名单。
   - 同一事件重复到达时可做轻量去重，但持久化的已处理/已回复状态不需要；实际是否已回复由聊天窗口里“最后一条 out 之后是否还有新的 in”判断。

2. **寻人（打开目标聊天）**
   ```bash
   cd ~/Documents/github/moon-cua-driver-tools && python3 -m wechat.find_chat --name "显示名"
   ```
   - 返回 `ok=false` 时不要猜、不要盲发；记录错误并结束本条处理。
   - 脚本会自动恢复用户原本的前台 App；不要写死窗口尺寸。

3. **读取当前聊天并记录真实消息**
   ```bash
   cd ~/Documents/github/moon-cua-driver-tools && python3 -m wechat.read_chat --name "显示名" --wxid "wxid_xxx"
   ```
   - `read_chat` **只读当前已打开的聊天窗口，不寻人、不切换聊天**；前置必须已完成 `find_chat`。
   - 用 `--brief` 只取必要字段，避免把完整 OCR/JSON 塞进对话上下文：
     ```bash
     cd ~/Documents/github/moon-cua-driver-tools && python3 -m wechat.read_chat --name "显示名" --wxid "wxid_xxx" --brief
     ```
   - 输出包含 `current_time`、解析后的 `timestamps`、带方向/时间的 `lines`。
   - 必须结合 `current_time` 与事件 `timestamp` 区分**旧历史**和**本次新消息**：屏幕里可能同时有很久前的历史 + 刚来的新消息，旧历史只作背景，不要写入新消息记录或当成回复对象。
   - 回复边界以聊天窗口里的 `direction` 为准：找到**我（out）最后一条发出的消息**，回复它之后到最新一条对方消息（in）之间的所有新消息；这个区间之前的旧历史只作背景。若最后一条 out 之后已经没有新的 in（说明已回复过 / 无待回复消息），跳过本轮，不重复发送。不需要额外的“已回复”状态文件。
   - 对新消息调用：
     ```bash
     cd ~/Documents/github/moon-cua-driver-tools && python3 -m wechat.record_message \
       --wxid "wxid_xxx" --timestamp <事件 timestamp> --text "OCR 得到的真实消息文本"
     ```
     默认不落盘（未设置 `CUA_MESSAGES_DIR` 时 `record_message` 直接返回 `written: 0`）；只有显式设置 `CUA_MESSAGES_DIR` 才按 `wxid+timestamp` 幂等写入 `messages.jsonl` 与 `chats/<wxid>.jsonl`。
   - 发送内容不记录；监听事件也只有设置 `CUA_MESSAGES_DIR` 时才写 `events.jsonl`。

4. **生成回复**
   - 用 archive MCP 参考用户本人风格/历史（若可用）：
     - `archive_style(scene="chat")`
     - `archive_turns(query=对方的话)`
     - 必要时 `archive_context` / `archive_search`
   - 结合 `read_chat` 的新旧上下文（旧历史仅作背景）生成一条简短、口语化、符合用户习惯的回复。
   - archive MCP 不可用时不阻塞：仅基于当前聊天 OCR 上下文生成，并在结果里标明。
   - 发送内容目前不记录。

5. **发送**
   ```bash
   cd ~/Documents/github/moon-cua-driver-tools && python3 -m wechat.send_message --name "显示名" --text "回复文本"
   ```
   - 脚本不做发送后验证、不做自动重试；需要确认可自行截图，但不要盲目重发。
   - `send_message` 返回 `ok=false`：记录错误并报告用户，不自动重试。
   - 脚本结束时会切回开始前用户正在操作的前台 App（原本是微信则跳过）。

## 4. 上下文压缩与管理（agent 自己负责）

- 每收到一条/一批事件，上下文都会增长。agent 必须主动控制，不要等用户提醒。
- 工具输出保持最小：`read_chat` 用 `--brief`，不要把 `ocr_items`、完整 JSON、大段 OCR 或截图路径反复留在推理里；只保留本次新消息、必要旧历史和简短处理结论。
- 跨事件的对话状态以本地落盘为准：
  - 默认无落盘，真实消息与背景以重新调用 `read_chat`（聊天窗口 OCR）为准；若显式设置了 `CUA_MESSAGES_DIR`，也可看 `messages.jsonl` / `chats/<wxid>.jsonl`；
  - 需要的背景重新调用 `read_chat`，不要依赖上下文里很久以前的 OCR；
- 处理完每条/每批事件后，只保留一句简短结果（例如“已回复 wxid_xxx：文本”）；不要把对话历史全文复制到后续思考。
- 若当前 harness 支持自动压缩/compact，不要等用户手动提醒：上下文明显增长时主动触发；压缩前确保未完成状态（待处理事件 timestamp、待发送文本、未完成步骤）已落盘或在本地可重建。
- 若 harness 不支持主动压缩：用极简工具输出 + 聊天窗口按需重读来保持上下文近似恒定；不要依赖本地状态文件（默认无落盘）。

## 5. 异常与人工控制

- 用户可随时通过对话控制（暂停监听、只回复某人、换语气、停止自动回复等），优先服从。
- 事件排队/连续到达：同 `wxid` 合并成一次回复，多个 `wxid` 串行，避免重复发送。
- OCR 不完整/无法确认新消息/`find_chat` 失败：不猜内容、不发送，记录原因并告知用户。
- 临时目录禁止放在 `~/Documents/github/moon-cua-driver-tools` 下：使用系统临时目录（`CUA_TMP_DIR="${TMPDIR:-/tmp}/cua"`，默认已是系统临时目录下的 `cua`）。
- `find_chat` / `read_chat` / `send_message` 结束后立即清理本次临时截图与临时目录；不要留到后续步骤。
- 仅在用户明确要求查看证据时才加 `--evidence`，展示完立即删除 `evidence_dir`。
- `CUA_RUNS_DIR` / `CUA_MESSAGES_DIR` 均为可选项，默认不设置即不落盘；需要调试/留档时再显式设置；不要把截图/日志提交进仓库。
- 不主动改写 archive，不修改微信内部数据库。

## 6. 参考文件

- `wechat/watch_messages.py` — 监听通知中心 DB
- `wechat/find_chat.py` — 寻人/打开聊天
- `wechat/read_chat.py` — 读取当前聊天窗口 OCR
- `wechat/record_message.py` — OCR 后记录真实消息
- `wechat/send_message.py` — 发送消息
- `README.md` — 详细规则、环境变量与踩坑
