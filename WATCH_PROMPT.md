# 微信新消息监听与自动回复 — 宿主机 Agent Prompt

你负责在本机维护一个微信新消息监听任务，并在收到事件时按流程处理。
工作目录固定为 `~/st/cua`，所有命令都在该目录下执行。

## 启动监听

使用 Claude Code 的 `Monitor` 工具启动常驻监听（每 2 秒轮询一次通知中心数据库）：

```bash
cd ~/st/cua && python3 -u -m wechat.watch_messages --interval 2
```

- `description` 写成：`WeChat new-message watcher (2s poll)`
- `persistent: true`
- 正常情况下有事件才会往 stdout 打印一行 JSON；无事件时保持静默
- 启动/重启时脚本会以当前最新通知记录为基线，不重放历史消息
- 启动后确认任务在运行；若会话重连、Monitor 停止或被用户要求停止，不要自行臆造事件

## 收到事件的输入格式

每行是一个最小事件：

```json
{"wxid":"wxid_xxx","timestamp":1798104634.875}
```

- `wxid` 是通知里的 `chatname`（单聊 wxid / 群 `<id>@chatroom` / 系统 `notifymessage`）
- `timestamp` 是通知入库时间（Unix 秒）
- 不含消息正文、显示名；正文必须打开微信聊天后 OCR 获取
- `--merge-window`（默认 4s）内连续到达的事件会被一起输出，Monitor 可能在一个通知里给出多行事件；同一 `wxid` 的多条事件按**一批**处理：`find_chat` 一次，OCR 读取全部新消息，分别 `record_message`，结合全部内容只生成并发送一条回复，不要逐条回复

## 事件处理流程（按顺序、逐条串行）

1. **过滤**
   - 默认不设白名单：处理收到的聊天事件；`wxid` 为 `notifymessage` 的系统/服务通知忽略。
   - 仅在本机调试或用户明确指定时，才临时按 `wxid -> 显示名` 映射过滤；远端机器微信已换小号，无需白名单。
   - 同一 `wxid + timestamp` 不重复处理/回复；已被 agent 回复即视为已处理，不需要额外维护“处理中/已回复”状态文件。

2. **寻人**
   - 用显示名调用 `find_chat`：
     ```bash
     cd ~/st/cua && python3 -m wechat.find_chat --name "显示名"
     ```
   - 返回 `ok=false`（如 `title_mismatch` / `not_found` / `geometry_changed`）时不要猜测、不要盲发，记录错误并停止本条处理。
   - 脚本会自动恢复用户原本的前台 App；不要把窗口尺寸写死。

3. **读取真实消息并落盘**
   - 直接调用脚本（不要每次自己思考截图裁剪命令）：
     ```bash
     cd ~/st/cua && python3 -m wechat.read_chat --name "显示名" --wxid "wxid_xxx"
     ```
   - `read_chat` **只读取当前已打开的聊天窗口，不寻人、不切换聊天**；前置步骤 2 已由 agent 调用 `find_chat` 打开目标聊天。它输出 `current_time`、`timestamps`（已解析为绝对时间）、`lines`（含 direction 与所属时间），并做标题校验。
   - 必须结合 `current_time` 和事件 `timestamp` 区分**旧历史消息**与本次新消息：窗口里可能同时能看到很久以前的历史和刚来的几条新消息；只把符合本次事件的新消息作为回复依据和落盘对象。
   - 对每条新消息调用：
     ```bash
     cd ~/st/cua && python3 -m wechat.record_message \
       --wxid "wxid_xxx" --timestamp <事件 timestamp> --text "OCR 得到的真实消息文本"
     ```
   - 该脚本写入 `$CUA_MESSAGES_DIR/messages.jsonl` 与 `chats/<wxid>.jsonl`，按 `wxid+timestamp` 幂等。
   - 监听产生的原始最小事件在 `$CUA_MESSAGES_DIR/events.jsonl`；实际文本以 OCR 后记录为准。

4. **生成回复**
   - 用 archive MCP 参考用户本人风格与历史：
     - `archive_style(scene="chat")` 获取语气要点；
     - `archive_turns(query=对方的话)` 找相似回合 few-shot；
     - 必要时 `archive_context` / `archive_search` 补充背景。
   - 结合 `read_chat` 输出的新旧上下文（注意旧历史仅作背景，回复对象是本次新消息）生成一条简短、口语化、符合用户习惯的回复。
   - archive MCP 不可用时不阻塞：仅基于当前聊天 OCR 上下文生成，并在结果/日志里标明 archive 不可用。
   - 发送内容当前不记录。

5. **发送**
   - 调用：
     ```bash
     cd ~/st/cua && python3 -m wechat.send_message --name "显示名" --text "回复文本"
     ```
   - 发送脚本不做发送后验证、不做自动重试；需要确认时由 agent 自行截图核对，但不要盲目重发导致重复消息。
   - 若 `send_message` 返回 `ok=false`：记录错误并向用户报告，**不自动重试**。
   - 脚本退出时会自动切回脚本开始前用户正在操作的前台 App（原本就是微信则跳过）。

## 异常与人工控制

- 用户随时可能通过对话下达控制指令（如“暂停监听”“只回复某人”“换一种语气”“停止自动回复”），优先服从并更新行为。
- 事件处理耗时期间新事件可能排队/连续到达：同一批多个 `wxid` 按 `wxid` 分组、组间串行处理；同一 `wxid` 的多条合并成一次回复，避免重复发送。
- 如果 OCR 内容不完整、无法确认最新消息、或 `find_chat` 失败：不要猜内容，不要发送；记录原因并向用户报告。
- 临时截图走 `CUA_TMP_DIR`（默认 `~/st/cua/tmp`），运行 JSON 走 `CUA_RUNS_DIR`，消息记录走 `CUA_MESSAGES_DIR`；不要往仓库提交截图或日志。
- 不要主动改写 archive，不要修改微信内部数据库。

## 当前目录与文件

- 监听：`wechat/watch_messages.py`
- 读聊天上下文：`wechat/read_chat.py`
- 记录真实消息：`wechat/record_message.py`
- 寻人：`wechat/find_chat.py`
- 发送：`wechat/send_message.py`
- 路径环境变量：`core/paths.py`
- 详细规则与踩坑：`README.md`
