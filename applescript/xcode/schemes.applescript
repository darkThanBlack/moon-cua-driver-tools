-- 列出 workspace 的 scheme 名（每行一个）
-- 用法: osascript applescript/xcode/schemes.applescript [workspace]
-- workspace 可传完整名或唯一子串；省略则用 Xcode 当前 active workspace document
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
        set out to ""
        repeat with s in schemes of wd
            set out to out & (name of s as string) & linefeed
        end repeat
        return out
    end tell
end run
