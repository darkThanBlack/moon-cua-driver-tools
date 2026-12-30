# core — 通用层

与具体 App 无关的工具模块。多数没有对外 CLI；`core.away_guard` 是可调用的命令行脚本。

| 文件 | 用途 |
|---|---|
| `driver.py` | `cua-driver` CLI 封装（list_windows / bring_to_front / get_window_state / click / press_key / type_text / list_apps / invoke_menu…） |
| `ocr.py` | 调用 `tools/ocr`（macOS Vision 离线 OCR）；二进制缺失时自动 `swiftc` 编译 |
| `clipboard.py` | `pbpaste` / `pbcopy` |
| `paths.py` | 运行时目录（`CUA_TMP_DIR` / `CUA_RUNS_DIR` / `CUA_MESSAGES_DIR`） |
| `away_guard.py` | 离场守卫：监听物理键鼠输入，一旦发生就锁屏、杀进程并退出 |

## `core.away_guard` — 离场守卫

给「人不在电脑前才允许 agent 行动」的场景用：用户手动启动；有人碰键鼠 → 立刻锁屏并中止正在跑的自动化，**整条触发链路在脚本里跑完，不经 agent**。

```bash
python3 -m core.away_guard [--interval 0.5] [--dry-run] \
    [--kill-pid PID] [--kill-pidfile PATH] [--kill-match PATTERN] [--flag-file PATH]
```

- 判定：`CGEventSourceSecondsSinceLastEventType(.hidSystemState, any)` 每 `--interval` 秒读一次，并与「最近一次 `cua-driver` 调用结束时间」比对
  - 自身动作之后没人碰键鼠时 `idle ≥ now - self_action_ts`；`idle` 明显更小（差 > 0.3s）说明期间有人动了键鼠
  - 不能只看 `idle` 归零：`cua-driver` 自己的 click（前台/后台都一样）也会让它归零；`ioreg` 的 `HIDIdleTime` 同样会被合成事件清掉
  - `core.driver.call` 每次结束写 `$CUA_TMP_DIR/self_action.ts`；没有这个文件时 `--require-away` 退化为 `idle < 1s` 判定
  - 不需要 TCC 权限（纯读取 + 调 `cua-driver`）
  - 盲区：`cua-driver` 调用进行中（一次调用几百毫秒）发生的物理输入会被自身事件盖住，可能漏检
- 触发后的动作链（本进程内顺序执行）：
  1. 锁屏：借一个有普通窗口的 App 的菜单栏调 `invoke_menu` 的 Apple →「锁定屏幕」项（启动时已预解析 pid / window_id / 菜单标签）
  2. 写 `$CUA_TMP_DIR/away.flag`（默认路径；`--flag-file` 可改）
  3. 对 `--kill-pid`、`--kill-pidfile` 文件里的 pid、`--kill-match`（`pgrep -f` 模式）匹配到的进程：SIGTERM，宽限 1s 后 SIGKILL
  4. 向 stdout 打印一行 `fired` JSON（含 `idle`、`lock` 耗时、`kill` 结果），退出
- 一次性：触发一次即 `exit(0)`，不会重新 arm；启动时 stderr 打一行 `away armed ...`
- `away.flag` 归本脚本管理：触发时写入，下一次启动（arm）时自动清掉上一次的残留
- `--dry-run`：只检测并打印 `fired`，不锁屏 / 不写标记 / 不杀进程
- 配合 `wechat.send_message --require-away`：点击「发送」前复核 `away.flag` 与「自身动作后是否有人动过键鼠」，不满足返回 `ok=false, error=away_check_failed:<reason>`

**注意**

- `--kill-match` 模式要写具体（如 `wechat.send_message`），guard 会用 `pgrep -f` 匹配并 SIGTERM 所有命中进程
- 屏幕被系统自动锁定后，用户唤醒输密码也是一次物理输入 → 同样会触发（启动前知悉）
- 本机 `sysadminctl -screenLock status` 的 delay 大于 0 时，`pmset displaysleepnow` / 屏保不要求密码；「锁定屏幕」菜单项会立即锁并要求密码
