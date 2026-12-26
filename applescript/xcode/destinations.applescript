-- 列出 workspace 的 run destinations
-- 用法: osascript applescript/xcode/destinations.applescript [workspace]
-- 输出: 每行  name<TAB>platform<TAB>architecture<TAB>device<TAB>generic(true/false)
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
        repeat with d in run destinations of wd
            set dev to device of d
            set out to out & (name of d as string) & tab & (platform of d as string) & tab & (architecture of d as string) & tab & (name of dev as string) & tab & (generic of dev as string) & linefeed
        end repeat
        return out
    end tell
end run
