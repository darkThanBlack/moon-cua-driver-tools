# cua — 本机 GUI 操作编排

目标是复用本地 `cua-driver` + macOS 自带能力，把常见操作做成**确定性、可测耗时的脚本**；
模型只做需要语义判断的事。当前只实现微信「寻人」：给 `x` 发消息的前置步骤。

## 范围

- 只考虑 **给 x 发消息** 这一件事（x = 单聊/群聊；文件传输助手归在「功能」section 也支持；公众号/服务号/订阅号等忽略）
- 阶段：1 找 x → 2 打开聊天窗口 → 3 填入并发送
- 当前已实现：**1 找 x + 2 打开并校验标题**（不发送消息）
- 发送阶段留待下一步（需要单独的安全门）

## 目录

```
core/      通用层（与具体 App 无关）
  driver.py    cua-driver CLI 封装（list_windows/bring_to_front/get_window_state/click/hotkey/press_key）
  ocr.py       调用 tools/ocr（macOS Vision 离线 OCR；二进制不入库，缺失时自动 swiftc 编译）
  clipboard.py pbpaste/pbcopy
  paths.py     运行时目录（环境变量可覆盖）
wechat/    微信适配层
  find_chat.py 微信寻人：搜索→弹层 OCR→section 校验→点首行→标题校验
  watch_messages.py 轮询通知中心数据库，输出新消息事件（可选落盘）
  read_chat.py 读取当前已打开的聊天窗口并 OCR，解析消息与时间戳（不寻人）
  WATCH_PROMPT.md 给宿主机 agent 的监听/自动回复快捷启动提示词
simulator/ iOS Simulator 手势与 Xcode 运行控制（cua-driver + OCR）
  sim.py     窗口自动发现、截图+OCR 文本/坐标识别、tap/tap_text/swipe/wait/type/key；CLI `python3 -m simulator.sim dump|tap-text|swipe|wait`
  xcode.py   Xcode 当前 workspace status/run/stop（invoke_menu Product > Run/Stop + 状态轮询）；CLI `python3 -m simulator.xcode status|run|stop`
tools/     ocr.swift（macOS Vision OCR 源码）+ 本机编译产物 ocr（gitignore，首次运行自动编译）
tmp/       仅历史遗留；默认临时目录已改为系统临时目录 $TMPDIR/cua（CUA_TMP_DIR 可覆盖）
runs/      可选调试输出（仅设置 CUA_RUNS_DIR 时生成，默认不落盘；已 gitignore）
messages/  可选消息/事件记录（仅设置 CUA_MESSAGES_DIR 时生成，默认不落盘；已 gitignore）
```

> 为什么不是 `os/`：Python 里 `os` 是标准库，顶层包命名 `os` 会遮蔽标准库导致崩溃，故用 `core/`。

## 通用规则（与 App 无关）

- **脚本一次跑到底**：语义/漂移判断后置，安全门前置；避免人工/模型往返期间被用户操作/新消息/焦点切换干扰
- **唤起/预检**：
  - 找进程与主窗口（按窗口 metadata），必要时 `bring_to_front` 并校验 `focused && unobstructed`
  - 校验窗口几何与基线一致（微信基线 1140×855），不符返回 `geometry_changed`
  - 清理残留弹层（按 pid 列出所有 layer 的窗口；layer>0 弹层用 Escape，独立搜索窗口用 Cmd+W）
  - 锁屏/休眠不专门检测（失败归入唤起失败，由用户侧保证不休眠/不锁屏）
- **恢复用户前台 App**：脚本开始前用 `list_apps` 的 `active` 记录当前前台应用；结束时（成功/失败）若原应用不是微信且前台仍是微信，则 `bring_to_front`（无窗口时退回 `open -b`）切回原应用；若原本就是微信则直接跳过，若期间用户自己切走则不抢回。结果里带 `front_before` / `restore`。`send_message` 内部调用 `find_chat(restore_frontmost=False)`，由外层整个发送流程结束时统一恢复。
- **证据**：每次运行把 timings / 窗口几何 / OCR 摘要写入 `runs/find_*.json`；截图默认删除
- **错误分类**：网络/渲染异常 → 有限重试；输入不精确/无命中 → 不重试，返回 `not_found`/`ambiguous` 抛回 agent

## 微信寻人 SOP（顶部搜索统一路径）

1. 预检：微信主窗口存在、可见、`bring_to_front` 成功；窗口尺寸 = 1140×855（不等 → `geometry_changed`）；无残留弹层
2. 点搜索框（主窗口本地坐标 `(150, 26)`，foreground）→ `Cmd+A` → `Delete` 清空
3. 用剪贴板粘贴精确关键字（`pbcopy` + `Cmd+V`）；**绝不按回车**（回车会打开外面的「搜一搜」窗口）
4. 等搜索结果弹层出现：**按 pid 列所有窗口**（含 layer 3），轮询最多 0.8s；`list_windows app:"微信"` 会漏掉 layer-3 弹层
5. 弹层出现后固定等 **300ms**；截弹层图 + OCR 一次：
   - 只认白名单 section：`最常使用`、`联系人`、`群聊`、`功能`（按 section header 的 y 切分区域）
   - 忽略：网络搜索/搜索网络结果、聊天记录、公众号、服务号、查看全部…（不点「查看全部」）
   - 每个 section 取第一行标题文本（副标题不参与匹配），做规范化（去空白、小写）包含匹配
   - 没识别到任何白名单 section（例如只出网络搜索结果 / 「文件」这种无命中）→ **彻底失败** `not_found_no_whitelisted_section`
   - section 存在但第一行不匹配 → `not_found`；命中多个 section（歧义）→ `ambiguous`，不点击
   - 仍无结果/解析失败 → 等 200ms 重试 OCR 一次
6. 点击选中行：对 **layer-3 弹层窗口**用 `delivery_mode: "background"` 点击行中心（foreground 会 `foreground_unavailable`）
7. 等弹层关闭（最多 1.5s）；截主窗口 + OCR 顶部标题，必须规范化后 **等于目标名**，否则 `title_mismatch`
8. 恢复剪贴板；返回 `{ok, section, timings, ...}`（寻人阶段无副作用：点错聊天不会再点发送）

### 关键几何/事实（微信 4.x，当前基线）

- 主窗口截图 1140×855；搜索框本地坐标约 `(150, 26)`
- 搜索结果弹层是**独立 window、layer 3**，宽 368；锚定主窗口约 `+48, +35`
- 分区 header OCR 可靠（`联系人` 置信度 1.0，`群聊` 同）；结果行文本置信度仅 ~0.3（小字）
- 弹层关闭：清空关键字后弹层可能还在（高度缩到 ~208）；主窗口 `Escape` 可关
- 对 layer-3 弹层 foreground click 会被拒绝，必须用 background click

## 快速路径（旁路）

- 先截主窗口：
  1. 顶部标题区裁剪 OCR（`TITLE_CROP=(300,0,500,60)`）：标题 == 目标 → `via=current_chat`，直接成功
  2. 否则左侧会话列表裁剪 OCR（`SIDEBAR_CROP=(64,24,240,800)`）：唯一精确匹配 → 点击该行 → 标题裁剪 OCR 校验 → `via=visible_list`
  3. 都不中 → 走顶部搜索路径（`via=search`）
- 搜索结果弹层仍按完整弹层截图 OCR，不裁剪。
- 标题校验（包括搜索路径成功后）统一只用 `TITLE_CROP` 裁剪 OCR，不再整窗 OCR。
- **必须保留 `current_chat` 预检**：实测把当前已选中的侧栏行再点一次（尤其在 `bring_to_front` 之后）会让微信聊天区变空并退回无会话态，随后只能走搜索，耗时从 ~0.7–1.1s 变成 ~5.5s。去掉标题预检时这也让 visible_list 目标多一次点击但少一次 OCR，实测 1.9–2.0s，收益不足以抵消当前聊天退化。
- 标题与侧栏两次裁剪 OCR **串行执行**：实测并行会争抢 Vision 资源，同屏双任务总耗时只省约 85–160ms，但单次 OCR 变慢 40–70%，`current_chat` 反而从 ~1.1s 涨到 ~1.2–1.5s，端到端无净收益，已回退。



## 环境变量（运行时目录随时可改）

| 变量 | 默认值 | 用途 |
|---|---|---|
| `CUA_TMP_DIR` | 系统临时目录下的 `cua`（`$TMPDIR/cua`） | 临时目录：`find_chat` 的截图/OCR 暂存目录（`wechat_find_*`）、`read_chat` 截图目录（`wechat_read_*`）、`send_message` 发送前定位截图（`wechat_send_*`）；脚本用完即删 |
| `CUA_RUNS_DIR` | 未设置（不落盘） | 可选：每次运行的元数据 JSON：`find_*.json` / `read_*.json` / `send_*.json` |
| `CUA_MESSAGES_DIR` | 未设置（不落盘） | 可选：监听事件 `events.jsonl`、消息 `messages.jsonl` 与 `chats/<wxid>.jsonl`（OCR 后文本）；发送内容不记录 |

所有目录都支持 `~` 展开；`CUA_TMP_DIR` 不存在时自动创建，脚本用完立即删除；`CUA_RUNS_DIR` / `CUA_MESSAGES_DIR` 只有显式设置时才创建并写入，默认不生成任何落盘文件。示例：

```bash
export CUA_TMP_DIR="$HOME/.cache/cua/tmp"
# 可选：需要保留调试/消息记录时再设置
export CUA_RUNS_DIR="$HOME/.cache/cua/runs"
export CUA_MESSAGES_DIR="$HOME/.local/share/cua/messages"
cd ~/Documents/github/moon-cua-driver-tools && python3 -u -m wechat.watch_messages --interval 2
```

## 消息记录：两阶段落盘（可选，默认关闭）

> 未设置 `CUA_MESSAGES_DIR` 时：`watch_messages` 只往 stdout 输出事件，`record_message` 直接返回 `written: 0`，不生成任何文件。

### 阶段 1：监听事件（只有 wxid + timestamp）

`watch_messages.py` 只输出并追加写最小事件，不保存通知正文：

```
$CUA_MESSAGES_DIR/events.jsonl
```

每行：

```json
{"wxid":"wxid_xxx","timestamp":1798104634.875}
```

- `wxid`：来自通知的 `chatname`（单聊 wxid、群聊 `<id>@chatroom`，系统通知 `notifymessage`）
- `timestamp`：通知入库时间（Unix 秒，`delivered_date + 978307200`）
- `rec_id` 仅在进程内用作游标，不输出、不落盘
- 不再依赖通知预览文本（它可能只是占位「你收到了一条消息」）

### 阶段 2：OCR 后关联真实消息文本

收到事件、打开聊天并 OCR 读出最新消息后，调用脚本落盘：

```bash
python3 -m wechat.record_message \
  --wxid "wxid_xxx" --timestamp 1798104634.875 --text "对方真实消息文本"
```

写入（JSON Lines，append-only，按 wxid+timestamp 幂等去重）：

```
$CUA_MESSAGES_DIR/messages.jsonl                 # 全部已核实消息
$CUA_MESSAGES_DIR/chats/<safe wxid>.jsonl        # 按 wxid 分文件
```

单行格式：

```json
{"wxid":"wxid_xxx","timestamp":1798104634.875,"text":"真实消息文本"}
```

- 发送出去的内容目前不记录；
- `<safe wxid>` 只保留 `A-Za-z0-9_.@-`，其余字符替换为 `_`。

## 监听微信新消息（通知中心数据库）

数据源：

```
~/Library/Group Containers/group.com.apple.usernoted/db2/db
```

- 只读连接 `sqlite3 file:<db>?mode=ro`，查 `record r JOIN app a ON r.app_id=a.app_id WHERE lower(a.identifier)='com.tencent.xinwechat' AND r.rec_id > ? ORDER BY r.rec_id ASC`。
- `record.data` 是二进制 plist，解 `req.body` 和 `req.usda`（`NSKeyedArchiver` plist，可取 `chatname` / `unique_id`）。
- 启动时以当前 `MAX(rec_id)` 为基线，仅输出之后的新记录，避免回放历史消息；`--interval` 默认 2 秒（Monitor 下可调更短，3 秒以内即可）；`--merge-window` 默认 4.0 秒，同一批/连续事件会静默合并后一起输出，Monitor 合并成一次通知。
- 有新事件才往 stdout 打印 JSON（无事件时静默，不产生 OCR/键鼠操作）；`--merge-window`（默认 4.0s）内的连续事件会积攒后一次性输出，Monitor 合成一次通知，供 agent 按同一 `wxid` 批处理。可用 Claude Code 的 `Monitor` 监听 stdout，每行事件会唤醒 agent；也可由 launchd 常驻。
- 系统会清理通知记录（实测微信历史记录会整批消失），因此通知库只适合当**实时事件源**，不是历史存储；历史对话请依赖聊天窗口 OCR（或显式设置 `$CUA_MESSAGES_DIR` 落盘）。
- 通知里拿不到显示名：`chatname` 是 wxid/群 id，需要白名单映射（wxid → 备注名/显示名）或 UI 反查；手动搜索框可以搜索 wxid，但 `find_chat` 的弹层匹配按首行显示名做，自动回复建议用映射后的显示名调用 `find_chat`。

### 自动回复参考链路（调试期）

```
watch_messages.py (stdout JSON)
  → 过滤白名单（chatname）
  → find_chat(显示名) 打开目标聊天（结束后恢复原前台 App）
  → python3 -m wechat.read_chat --name 显示名 [--wxid wxid_xxx]
       （只读当前窗口：OCR 聊天区并解析时间戳/方向，不导航）
  → 结合 current_time 与事件 timestamp 区分旧历史与新消息
  → python3 -m wechat.record_message --wxid ... --timestamp ... --text "真实消息"
  → archive_style / archive_turns 查说话风格与历史 few-shot
  → 生成短回复 → send_message 发送（发送内容不落盘）
```


## 读取聊天上下文（read_chat.py）

```bash
python3 -m wechat.read_chat --name "显示名" [--wxid wxid_xxx] [--brief] [--evidence]
```

流程：只读取当前已打开的微信主窗口（**不寻人、不切换聊天**，调用前必须先由主流程 `find_chat` 打开目标聊天）→ 标题裁剪 OCR 校验（传了 `--name` 时）→ 截图 → 裁剪聊天区（排除侧栏、标题、输入框）→ Vision OCR → 解析时间标签。

输出 JSON 要点：

- `current_time` / `current_epoch`：脚本执行时的当前时间
- `timestamps`：OCR 识别到的时间分割标签及解析后的绝对时间
- `lines`：OCR 文本行，带窗口坐标、`direction`（`in` / `out` / `system` 启发式）、所属 `timestamp_label` 与 `datetime`
- `ocr_items`：原始 OCR 项；`window`：窗口尺寸与 crop
- `--brief`：只输出 `ok/current_time/timestamps/lines` 等必要字段，不打印 `ocr_items/window`，推荐给监听自动回复流程使用以控制上下文体积

时间标签解析支持：`HH:MM`（若晚于当前时间则归为昨天）、`昨天/前天 HH:MM`、`星期X HH:MM`、`YYYY年M月D日 HH:MM`、`M月D日 HH:MM`、`YYYY-M-D HH:MM`。

**注意**：聊天窗口会一次性 OCR 出屏幕上的历史消息。agent 必须结合 `current_time`、事件里的 `timestamp` 判断哪些行属于本次新消息，不能把 `yesterday` 等旧历史当成新消息写入 `record_message` 或一起回复。


## 开发中踩过的坑

- **微信 4.x 的 AX 树基本为空**：只能截图 + macOS Vision OCR + 坐标；OCR 工具在 `tools/ocr.swift` / `tools/ocr`。
- **搜索结果弹层是独立 layer-3 window**：`list_windows app:"微信"` 会漏，必须按 pid 列全部窗口；点击 layer-3 弹层用 `delivery_mode:"background"`，foreground 会报 `foreground_unavailable`。
- **群聊标题带成员数后缀**（如 `群名（6）`）：标题比较前用 `norm_title` 去掉尾部括号数字。
- **窗口尺寸会变**：不再死锁 1140×855，只校验最小尺寸（760×560）；标题/侧栏裁剪、输入框坐标按当前 bounds 动态计算；发送按钮通过底部裁剪 OCR 定位「发送」。
- **右侧联系详情面板会吞掉第一次点击**：面板展开时第一次点输入框可能只是收起面板，文字未粘入、发送按钮置灰；发送前 OCR 定位「发送」能避免点错位置，但调试时要确认输入框确实聚焦。
- **不要点击当前已选中的侧栏行**：`bring_to_front` 后再点当前聊天行会让聊天区进入空白无会话态，随后只能回退搜索且耗时暴涨；因此快速路径必须保留 `current_chat` 标题预检（标题裁剪 OCR 命中直接返回、不点击）。
- **并行标题/侧栏 OCR 不划算**：两个 Vision 子进程会互相争抢，单次 OCR 变慢 40–70%，端到端 `current_chat` 反而变慢；保持串行。
- **发送前临时截图清理**：曾把 `send_before_click.png` 留在 `runs/`，现已改为 OCR 完立即删除；临时/运行目录也可通过 `CUA_TMP_DIR` / `CUA_RUNS_DIR` 外置（`CUA_RUNS_DIR` 默认不设置即不落盘）。
- **通知正文可能只是占位**：`body` 有时是「你收到了一条消息」，不能假定一定含真实内容；`chatname` 是 wxid 不是备注名。

## 实测耗时（2026-12-24，脚本单步）

| 阶段 | 耗时 |
|---|---:|
| bring_to_front | 66 ms |
| 点击搜索框（foreground） | 330 ms |
| 剪贴板粘贴关键字 | 206 ms |
| 结果弹层出现（粘贴后） | ≤ 99 ms |
| 弹层截图（368×829） | 171 ms |
| 弹层 OCR（Vision） | 563 ms（内部 453 ms） |
| 点击结果行（background） | ~0.2–0.3 s |
| 主窗口截图 + 标题 OCR（整窗） | 195 ms + 753 ms |
| 标题裁剪 OCR（TITLE_CROP） | 349–512 ms（第 1 次含 Vision 预热，后续约 380–420 ms） |
| 侧栏裁剪 OCR（SIDEBAR_CROP） | ~530–550 ms |
| 快速路径 current_chat（主窗已打开目标） | **~0.7–1.1s** |
| 快速路径 visible_list（侧栏可见 → 点击 → 标题校验） | **~2.0–2.5s**（去掉 current_chat 预检可到 1.9–2.0s，但当前聊天会退化） |
| 搜索路径（含标题裁剪 OCR） | **~4.1s** |

纯脚本寻人合计约 3–4.1s（搜索路径）；标题已是当前聊天或侧栏可见时 1.2–2.7s。模型逐步操作时每步往返间隔 6–10s，远大于脚本时间；因此收紧为一脚本一次跑完。

## 用法

```bash
cd ~/Documents/github/moon-cua-driver-tools
python3 -m wechat.find_chat --name "精确的联系人名或群名"          # 寻人+打开+标题校验
python3 -m wechat.find_chat --name "xxx" --evidence                # 保留临时截图证据
python3 -m wechat.find_chat --name "xxx" --no-fast                 # 调试用：跳过快速路径，强制走搜索
```

输出 `ok=true` 表示已打开目标聊天且标题校验通过；`not_found` / `ambiguous` / `geometry_changed` / `title_mismatch` 等错误直接交回 agent/用户处理。

## 发送阶段（`wechat/send_message.py`）

- `send_message(name, text, dry_run=False)`：
  1. 调 `find_chat(name)`；不 ok 直接返回（error 带 `find_chat_failed:...`）
  2. 轻量 preflight（bring_to_front + focused/unobstructed）
  3. 点输入框 `INPUT_BOX_POINT` → `Cmd+A` → `Delete` 清空一次
  4. `pbcopy` 文本 → `Cmd+V` 粘贴 → 恢复原剪贴板
  5. 点发送按钮 `SEND_BUTTON_POINT`（`--dry-run` 时跳过）
- **不做发送后验证、不做重试**：是否发出、是否需要重试由 agent 看结果决定（避免脚本盲目重试导致重复发送）
- 失败/异常返回结构化 error，由 agent 处理

```bash
python3 -m wechat.send_message --name "精确名" --text "消息内容" --dry-run   # 只填入不发送
python3 -m wechat.send_message --name "精确名" --text "消息内容"             # 发送
```
