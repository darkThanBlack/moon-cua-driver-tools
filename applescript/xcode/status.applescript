-- workspace / active scheme / 最近一次 scheme action 状态（AppleScript 视角）
-- 用法: osascript applescript/xcode/status.applescript [workspace]
-- 输出: key<TAB>value 行（workspace / loaded / scheme / action_id / action_status / action_completed / error_message）
-- 注意: 是否真的在运行（已启动）请用 cua-driver 路径的 `python3 -m ios.xcode status` 确认
on run argv
    if not (application "Xcode" is running) then error "xcode_not_running" number 1000
    set wsArg to ""
    if (count of argv) > 0 then set wsArg to item 1 of argv
    tell application "Xcode"
        set wd to missing value
        if wsArg is not "" then
            repeat with cand in workspace documents
                set candName to (name of cand as string)
                if candName is wsArg or candName contains wsArg then
                    set wd to cand
                    exit repeat
                end if
            end repeat
            if wd is missing value then error "workspace_not_open: " & wsArg number 1001
        end if
        if wd is missing value then
            try
                set wd to active workspace document
            end try
        end if
        if wd is missing value then error "workspace_not_open" number 1001
        set out to "workspace" & tab & (name of wd as string) & linefeed
        set out to out & "loaded" & tab & (loaded of wd as string) & linefeed
        set out to out & "scheme" & tab & (name of active scheme of wd as string) & linefeed
        set r to missing value
        try
            set r to last scheme action result of wd
        end try
        if r is not missing value then
            set out to out & "action_id" & tab & (id of r as string) & linefeed
            set out to out & "action_status" & tab & (status of r as string) & linefeed
            set out to out & "action_completed" & tab & (completed of r as string) & linefeed
            try
                set em to (error message of r as string)
                if em is not "missing value" then set out to out & "error_message" & tab & em & linefeed
            end try
        end if
        return out
    end tell
end run
