-- 停止 workspace 当前正在运行的 scheme action
-- 用法: osascript applescript/xcode/stop.applescript [workspace] [timeout_sec]
-- 输出: key<TAB>value 行（workspace / status）；未在运行时输出 status<TAB>not_running
on run argv
    if not (application "Xcode" is running) then error "xcode_not_running" number 1000
    set wsArg to ""
    set timeoutArg to "25"
    if (count of argv) > 0 then set wsArg to item 1 of argv
    if (count of argv) > 1 and (item 2 of argv) is not "" then set timeoutArg to item 2 of argv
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
        set r to missing value
        try
            set r to last scheme action result of wd
        end try
        if (r is missing value) or ((status of r as string) is not "running") then
            return "workspace" & tab & (name of wd as string) & linefeed & "status" & tab & "not_running" & linefeed
        end if
        stop wd
        set maxTries to (timeoutArg as integer) * 4
        set tries to 0
        repeat while ((status of r as string) is "running") and (tries < maxTries)
            delay 0.25
            set tries to tries + 1
        end repeat
        if (status of r as string) is "running" then error "timeout" number 1010
        set out to "workspace" & tab & (name of wd as string) & linefeed
        set out to out & "status" & tab & (status of r as string) & linefeed
        return out
    end tell
end run
