# cua — 给 agent 用的本机 GUI 操作脚本

本仓库把本机常见 GUI 操作封装成**确定性、返回结构化结果的命令行脚本**，供宿主机上的其他 agent 直接调用，而不是让模型自己看屏幕点坐标。模型只做需要语义判断的事（判断哪条是新消息、生成回复、决定点哪个结果）；OCR、坐标换算、键鼠操作和失败分类由脚本完成。

## 模块地图

| 模块 | 文档 | 内容 |
|---|---|---|
| 微信 | [`wechat/README.md`](wechat/README.md) | `find_chat` / `read_chat` / `send_message` / `watch_messages` / `record_message` |
| 微信监听 · 运行时 prompt | [`wechat/WATCH_PROMPT.md`](wechat/WATCH_PROMPT.md) | 基础能力与用法；角色文档 [`WATCH_ROLE_SERVER.md`](wechat/WATCH_ROLE_SERVER.md)（服务器小号高权限）、[`WATCH_ROLE_LOCAL.md`](wechat/WATCH_ROLE_LOCAL.md)（本机长期未处理接管） |
| iOS 开发 · 驱动/视觉路径 | [`ios/README.md`](ios/README.md) | `ios.sim`（模拟器截图 + OCR + 手势）、`ios.xcode`（cua-driver/AX：status / run / stop） |
| iOS 开发 · AppleScript 直连路径 | [`applescript/README.md`](applescript/README.md) | `applescript/xcode/*.applescript`（workspace / scheme / destination / build / run / stop） |
| 通用层 | [`core/README.md`](core/README.md) | cua-driver 封装、OCR、剪贴板、运行时目录、`core.away_guard`（离场守卫：物理键鼠输入即锁屏并中止） |
| OCR 工具 | `tools/ocr.swift` | macOS Vision OCR 源码；编译产物 `tools/ocr` 不入库，首次运行自动编译 |

**文档分工**：各模块 `README.md` 是**参考手册**（命令、参数、输出字段、错误码）；`wechat/WATCH_*.md` 是**运行时 prompt**（真正开启监听时交给 agent 的执行规则与角色设定），两者不重复。

## 运行方式

所有命令在仓库根目录执行：

```bash
cd ~/Documents/github/moon-cua-driver-tools
python3 -m <模块> ...          # 微信 / ios
osascript applescript/xcode/<脚本>.applescript ...   # AppleScript 直连路径
```

前置条件：

- macOS，本机已安装并授权 `cua-driver`（在 `PATH` 中或 `~/.local/bin/cua-driver`）
- 目标 App 正在运行：微信 4.x 已登录 / Simulator 已启动 / Xcode 已打开目标 workspace
- 不需要手动准备 OCR：`tools/ocr` 缺失时首次调用会自动用 `xcrun swiftc` 编译（首次多等几秒）

## 输出约定

- Python CLI（`wechat.*`、`ios.*`）：每个命令打印一个 JSON 对象，带 `ok` 布尔值，失败带 `error`（结构化错误码）；退出码 0 表示 `ok=true`。`wechat.watch_messages` 是常驻事件流（JSON Lines），不适用该约定
- AppleScript 脚本（`applescript/`）：输出 TSV（`key<TAB>value` 行）；错误经 osascript 非零退出 + stderr 错误码
- 脚本**不猜、不盲目重试**：没找到 / 有歧义 / 标题不符时直接返回错误与上下文，由 agent 决定重试、换说法或交给用户
- 默认**不落盘**；调试排查时加 `--evidence` 保留临时截图，返回 `evidence_dir`

## 两条 iOS 开发路径

- **`ios/`（驱动/视觉路径）**：cua-driver + 截图/OCR + 键鼠/AX/菜单，和看得见的界面交互；把操作原子化，避免 agent 每次思考具体实现
- **`applescript/`（AppleScript 直连路径）**：直接调用 Xcode scripting dictionary，不截图、不依赖坐标；适合 workspace / scheme / destination / build / run / stop 与读取构建错误
- 两条路径分开存放、互不依赖，由上层 agent 按需调度（如 AppleScript `build` 拿错误 → `ios.xcode status` 确认运行态 → `ios.sim` 看模拟器界面）

## 环境变量（可选）

| 变量 | 默认值 | 用途 |
|---|---|---|
| `CUA_TMP_DIR` | 系统临时目录下的 `cua`（`$TMPDIR/cua`） | 临时目录：截图/OCR 暂存；脚本用完即删 |
| `CUA_RUNS_DIR` | 未设置（不落盘） | 每次运行的元数据 JSON（微信 `find_*.json` / `read_*.json` / `send_*.json`） |
| `CUA_MESSAGES_DIR` | 未设置（不落盘） | 微信监听事件 `events.jsonl`、消息 `messages.jsonl` 与 `chats/<wxid>.jsonl` |

所有目录支持 `~` 展开；`CUA_RUNS_DIR` / `CUA_MESSAGES_DIR` 只有显式设置时才创建并写入。详见 [`wechat/README.md`](wechat/README.md)。

## Agent 行为边界（跨模块）

- 微信：`find_chat` 无副作用，`send_message` 会真实发出（先确认用户意图，可用 `--dry-run`）；同一时刻不要并发跑多个微信脚本；详见 [`wechat/README.md`](wechat/README.md)
- iOS 开发：窗口几何全部按当前窗口动态获取，不要写死窗口尺寸/坐标；`ok=false` 时先用 `dump` / `wait` / `status` 重新确认状态；详见 [`ios/README.md`](ios/README.md)
- `--evidence` 生成的临时目录排查完可清理；默认无落盘
- `watch_messages` 是常驻进程，用 `Monitor(persistent: true)` 或 launchd 启动，不要前台阻塞等待它退出

## 维护者须知

```
core/          通用层：cua-driver 封装（driver.py）、OCR（ocr.py）、剪贴板（clipboard.py）、运行时目录（paths.py）
wechat/        微信适配层 + 文档：README.md、WATCH_PROMPT.md、WATCH_ROLE_*.md、config.py 及各脚本
ios/           iOS 开发 · 驱动/视觉路径：README.md、sim.py（模拟器 OCR + 手势）、xcode.py（cua-driver/AX：status/run/stop）
applescript/   iOS 开发 · AppleScript 直连路径：README.md、xcode/*.applescript
tools/         ocr.swift（macOS Vision OCR 源码），编译产物 ocr 不入库，首次运行自动编译
```

- 所有窗口几何按**当前窗口动态获取**：微信按 `bounds` 比例计算裁剪/输入框/发送按钮（最小尺寸校验）；Simulator 按截图尺寸 + AX 工具栏高度计算标题栏下边界与内容区；`ios/xcode.py` 用 `list_windows` / AX 树；`applescript/xcode/` 用 Xcode scripting dictionary。新增功能不要引入固定像素的窗口尺寸假设。
- `ios/` 与 `applescript/` 是两条独立操作路径，分开维护，不要互相耦合。
- 微信的窗口/弹层/SOP 细节见 `wechat/config.py` 与 `wechat/find_chat.py` 内注释；`WATCH_ROLE_LOCAL.md` 为初稿，阈值与权限细节待后续细化。
