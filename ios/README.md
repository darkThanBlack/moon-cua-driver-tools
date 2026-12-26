# ios — iOS 开发 · 驱动/视觉路径（cua-driver + OCR）

本目录是 `cua-driver` 的**视觉/驱动路径**：截图 + OCR + 键鼠/AX/菜单，和「看得见的界面」交互；把操作原子化，避免 agent 每次从零思考具体坐标与步骤。

Xcode 还有另一条独立的 **AppleScript 直连路径**（不截图、直接调用 Xcode scripting dictionary，build 错误/日志更全），存放在 [`../applescript/`](../applescript/README.md)；两条路径分开维护，由上层 agent 按需调度。

命令在仓库根目录执行（`cd ~/Documents/github/moon-cua-driver-tools`）。窗口全部自动发现，几何按当前窗口动态获取，不写死 pid / window_id / 尺寸 / 坐标。

## `ios.sim` — 模拟器内容识别与手势

对 Simulator 主窗口截图 + Vision OCR，返回文本与窗口截图坐标；手势直接使用这套坐标。

**窗口与几何动态获取**：窗口通过 `list_windows(app="Simulator")` 自动发现；每次按当前窗口的截图尺寸与 AX 工具栏高度计算 macOS 标题栏下边界和内容安全区，窗口缩放（Point Accurate / Physical Size 等）或换设备后自动适配。

| 命令 | 说明 |
|---|---|
| `dump [--json]` | OCR 当前设备屏幕内所有文本；文本模式输出 `文本 @(cx,cy) conf=...`，`--json` 额外带 `window/width/height/geometry/items` |
| `tap X Y [--count N]` | 按窗口截图坐标点击 |
| `tap-text 文本 [--exact] [--index N]` | OCR 找文本并点击其中心；默认去空白后包含匹配，`--exact` 精确匹配，`--index` 选第几个命中；返回 `text`/`matches`，未命中 `error=not_found`，越界 `index_out_of_range` |
| `swipe up\|down\|left\|right [--distance N] [--x X] [--y Y]` | 单指滑动：`up`=内容向上滚（看后面），`down`=内容向下滚（看前面），`left/right` 对应左右滑；默认距离为窗口高度 45%，起点默认在内容区内（up 偏下、down 偏上），起止点自动限制在内容区内 |
| `wait 文本 [--timeout 10] [--exact]` | 轮询直到文本出现；返回 `item`/`matches`/`elapsed_ms`；超时 `ok=false, error=not_found` |
| `type 文本` | 向 Simulator 输入文本 |
| `key return` | 按一个按键（`return`/`escape` 等） |

- OCR 返回的 `cx`/`cy` 可直接传给 `tap`；坐标一律是**窗口截图坐标**
- `ok=false` 时不要盲目继续点；先 `dump` 或 `wait` 重新确认界面

## `ios.xcode` — Xcode 驱动路径（cua-driver，AX 树 + 菜单）

和 `ios.sim` 同属 cua-driver 流程；窗口自动发现，无写死的窗口尺寸或位置。

| 命令 | 说明 |
|---|---|
| `status [--workspace 名]` | 返回 `{ok, state, running_text, scheme, window}`；`state` 为 `idle` / `running` / `finished`（从 AX 树读 `Running <scheme> on <device>` / `Finished running`） |
| `run [--workspace 名] [--timeout 180]` | 已运行时返回 `skipped=already_running`；否则触发 Product > Run 并轮询到 `running`；超时 `ok=false, error=timeout` |
| `stop [--workspace 名] [--timeout 20]` | 未运行时返回 `skipped=not_running`；否则触发 Product > Stop 并轮询到非 `running` |

需要 `build`、切换 scheme / destination、读取构建错误列表或日志时，用 AppleScript 路径（见 [`../applescript/README.md`](../applescript/README.md)）。

## 典型流程

在 Simulator 里操作页面：

```bash
python3 -m ios.sim dump
python3 -m ios.sim wait "客户列表" --timeout 10
python3 -m ios.sim tap-text "全部客户"
python3 -m ios.sim swipe down --distance 400
```

改完代码在 Xcode 里构建/跑起来验证（AppleScript 路径 + 驱动/视觉路径组合）：

```bash
# AppleScript 路径：构建并拿错误列表
osascript applescript/xcode/build.applescript SmartSales SmartSales "iPhone 16 (18.4)" 300 0
# 触发运行后，用驱动/视觉路径确认是否真的起来 & 看界面
osascript applescript/xcode/run.applescript SmartSales SmartSales "iPhone 16 (18.4)"
python3 -m ios.xcode status
python3 -m ios.sim wait "登录成功" --timeout 60
```

## 行为边界

- 所有窗口几何按当前窗口动态获取（Simulator：截图尺寸 + AX 工具栏高度；Xcode：`list_windows` / AX 树）；新增功能不要引入固定像素的窗口尺寸假设
- `ok=false` 时不要盲目继续操作；先用 `dump` / `wait` 重新确认界面状态
- `ios/`（驱动/视觉路径）与 `applescript/`（直连路径）是两条独立路径，不要互相耦合
