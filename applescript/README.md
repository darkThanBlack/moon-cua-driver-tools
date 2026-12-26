# applescript — AppleScript 直连操作路径

与 `ios/` 的 Python 路径（cua-driver + 截图/OCR 视觉识别）**分开存放的两条不同操作路径**：

| 路径 | 目录 | 特点 |
|---|---|---|
| 视觉/驱动路径（cua-driver） | `ios/`（`ios.sim`、`ios.xcode`） | 截图 + OCR + 键鼠/AX/菜单，和「看得见的界面」交互：模拟器内容与手势、Xcode 的运行态（`Running <scheme> on <device>`）/菜单触发 |
| AppleScript 直连路径 | `applescript/` | 直接问 Xcode 的 scripting dictionary：workspace / scheme / run destination、build / run / stop、scheme action result（构建错误列表、警告数、日志）。不截图、不依赖窗口坐标，速度更快、信息更全 |

两条路径互不依赖，最终都由上层 agent 按需调度。灵感来自前 AI 时代的 `XiaoMai/b/Scripts`（`build_modules.applescript` 等）。

## 通用约定

```bash
osascript applescript/xcode/<script>.applescript [args...]
```

- 参数按位置传递，跳过某个参数传 `""`
- `workspace`：workspace 文档名或唯一子串（如 `SmartSales`）；传 `""` 省略时使用 Xcode 当前 active workspace document
- `scheme`：需精确名（先 `schemes.applescript` 查）
- `destination`：run destination 精确名或唯一子串（如 `"iPhone 16"` → `"iPhone 16 (18.4)"`；多命中报错 `destination_ambiguous`）
- Xcode 未运行时不唤醒它，直接报错 `xcode_not_running`
- 指定 scheme/destination 的脚本会修改 Xcode 当前 active scheme / run destination（和用户在 Xcode 工具栏选择的等价），不会自动恢复
- 输出：**TSV（`key<TAB>value` 行）**；列表类脚本每行一条记录；`build.applescript` 的 `build_error` 行用 US（ASCII 31）分隔字段
- 错误：osascript 非零退出（exit 1），stderr 输出 `错误码: 详情 (number)`：
  - `xcode_not_running` (1000)
  - `workspace_not_open` (1001)
  - `scheme_not_found` (1002)
  - `destination_not_found` (1003)
  - `destination_ambiguous` (1004)
  - `timeout` (1010)

## 脚本一览（`applescript/xcode/`）

| 脚本 | 参数 | 输出 / 说明 |
|---|---|---|
| `workspaces.applescript` | 无 | 每行：`name<TAB>loaded<TAB>active_scheme` |
| `schemes.applescript` | `[workspace]` | 每行一个 scheme 名 |
| `destinations.applescript` | `[workspace]` | 每行：`name<TAB>platform<TAB>architecture<TAB>device<TAB>generic` |
| `status.applescript` | `[workspace]` | key<TAB>value：`workspace` / `loaded` / `scheme` / `action_id` / `action_status` / `action_completed` / `error_message`(可选) |
| `select.applescript` | `[workspace] [scheme] [destination]` | 只切换 active scheme / destination，不触发构建或运行；输出 `workspace` / `scheme` / `destination` |
| `build.applescript` | `[workspace] [scheme] [destination] [timeout_sec] [include_log(0\|1)]` | 触发构建并等待完成（默认 timeout 600s）；输出 `workspace` / `scheme` / `status`（`succeeded` / `failed` / `error occurred` / `cancelled`） / `errors_count` / `warnings_count` / `error_message`(可选) / `build_error<TAB><message><US><file><US><line><US><col>`（最多 50 条） / `build_log`（仅 include_log=1，最后一行，可能很大） |
| `run.applescript` | `[workspace] [scheme] [destination]` | 触发 run 并返回 `workspace` / `scheme` / `destination` / `action_id` / `status` / `error_message`(可选)。**只负责触发**：`status=running` 可能在构建中也可能已启动，确认启动请用 `python3 -m ios.xcode status`（AX）或 `python3 -m ios.sim wait <文本>` |
| `stop.applescript` | `[workspace] [timeout_sec]` | 停止当前运行；输出 `workspace` / `status`（未运行时 `not_running`） |

## 示例

```bash
# 看打开了哪些 workspace、当前 scheme 与最近一次 action 状态
osascript applescript/xcode/workspaces.applescript
osascript applescript/xcode/status.applescript SmartSales

# 构建某个 scheme（返回错误列表 / 警告数）
osascript applescript/xcode/build.applescript SmartSales SnapKit "iPhone 16 (18.4)" 300 0

# 选择目标并触发运行；是否真的跑起来用视觉/驱动路径确认
osascript applescript/xcode/run.applescript SmartSales SmartSales "iPhone 16 (18.4)"
python3 -m ios.xcode status
python3 -m ios.sim wait "登录成功" --timeout 60

# 停止
osascript applescript/xcode/stop.applescript SmartSales
```
