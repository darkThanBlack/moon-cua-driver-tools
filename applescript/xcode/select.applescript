-- 切换 workspace 的 active scheme / run destination（不触发构建或运行）
-- 用法: osascript applescript/xcode/select.applescript [workspace] [scheme] [destination]
-- 参数可传 "" 表示跳过；destination 支持精确名或唯一子串；scheme 需精确名（先用 schemes.applescript 查）
-- 输出: key<TAB>value 行（workspace / scheme / destination）
using terms from application "Xcode"
    on resolveDest(wd, destArg)
        tell application "Xcode"
            repeat with d in run destinations of wd
                if (name of d as string) is destArg then return d
            end repeat
            set hits to {}
            repeat with d in run destinations of wd
                if (name of d as string) contains destArg then set end of hits to d
            end repeat
            if (count of hits) is 1 then return item 1 of hits
            if (count of hits) > 1 then error "destination_ambiguous: " & destArg number 1004
            error "destination_not_found: " & destArg number 1003
        end tell
    end resolveDest
end using terms from

on run argv
    if not (application "Xcode" is running) then error "xcode_not_running" number 1000
    set wsArg to ""
    set schemeArg to ""
    set destArg to ""
    if (count of argv) > 0 then set wsArg to item 1 of argv
    if (count of argv) > 1 then set schemeArg to item 2 of argv
    if (count of argv) > 2 then set destArg to item 3 of argv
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
        set chosenScheme to missing value
        set chosenDest to missing value
        if schemeArg is not "" then
            try
                set chosenScheme to first scheme of wd whose name is schemeArg
            on error
                error "scheme_not_found: " & schemeArg number 1002
            end try
        end if
        if destArg is not "" then
            set chosenDest to my resolveDest(wd, destArg)
        end if
        if chosenScheme is not missing value then set active scheme of wd to chosenScheme
        if chosenDest is not missing value then set active run destination of wd to chosenDest
        set out to "workspace" & tab & (name of wd as string) & linefeed
        set out to out & "scheme" & tab & (name of active scheme of wd as string) & linefeed
        set out to out & "destination" & tab & destArg & linefeed
        return out
    end tell
end run
