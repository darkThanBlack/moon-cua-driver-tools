-- 构建 workspace 的 scheme 并等待完成（用 active scheme / destination，可先指定）
-- 用法: osascript applescript/xcode/build.applescript [workspace] [scheme] [destination] [timeout_sec] [include_log(0|1)]
--   workspace/scheme/destination 传 "" 表示沿用当前；scheme 需精确名；destination 支持精确名或唯一子串
--   timeout_sec 默认 600；include_log=1 时在最后追加 build_log<TAB><完整日志>（可能很大）
-- 输出: key<TAB>value 行：
--   workspace / scheme / status / errors_count / warnings_count / error_message(可选)
--   build_error<TAB><message><US><file><US><line><US><col>  (US=ASCII 31，最多 50 条)
--   build_log<TAB><text>  (仅 include_log=1，最后一行)
-- status: succeeded / failed / error occurred / cancelled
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
    set timeoutArg to "600"
    set logArg to "0"
    if (count of argv) > 0 then set wsArg to item 1 of argv
    if (count of argv) > 1 then set schemeArg to item 2 of argv
    if (count of argv) > 2 then set destArg to item 3 of argv
    if (count of argv) > 3 and (item 4 of argv) is not "" then set timeoutArg to item 4 of argv
    if (count of argv) > 4 then set logArg to item 5 of argv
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
        set ar to build wd
        set maxTries to (timeoutArg as integer) * 2
        set tries to 0
        repeat while (completed of ar is false) and (tries < maxTries)
            delay 0.5
            set tries to tries + 1
        end repeat
        if (completed of ar is false) then error "timeout" number 1010
        set out to "workspace" & tab & (name of wd as string) & linefeed
        set out to out & "scheme" & tab & (name of active scheme of wd as string) & linefeed
        set out to out & "status" & tab & (status of ar as string) & linefeed
        set out to out & "errors_count" & tab & ((count of build errors of ar) as string) & linefeed
        set out to out & "warnings_count" & tab & ((count of build warnings of ar) as string) & linefeed
        try
            set em to (error message of ar as string)
            if em is not "missing value" then set out to out & "error_message" & tab & em & linefeed
        end try
        set errCount to count of build errors of ar
        set lim to errCount
        if lim > 50 then set lim to 50
        repeat with i from 1 to lim
            set e to item i of build errors of ar
            set msg to ""
            set fp to ""
            set ln to ""
            set col to ""
            try
                set msg to (message of e as string)
            end try
            try
                set fp to (file path of e as string)
            end try
            try
                set ln to (starting line number of e as string)
            end try
            try
                set col to (starting column number of e as string)
            end try
            set out to out & "build_error" & tab & msg & (ASCII character 31) & fp & (ASCII character 31) & ln & (ASCII character 31) & col & linefeed
        end repeat
        if logArg is "1" then
            set out to out & "build_log" & tab & (build log of ar as string) & linefeed
        end if
        return out
    end tell
end run
