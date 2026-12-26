-- 列出 Xcode 中打开的 workspace 文档
-- 用法: osascript applescript/xcode/workspaces.applescript
-- 输出: 每行  name<TAB>loaded(true/false)<TAB>active_scheme
on run argv
    if not (application "Xcode" is running) then error "xcode_not_running" number 1000
    tell application "Xcode"
        set out to ""
        repeat with cand in workspace documents
            set nm to (name of cand as string)
            set ld to (loaded of cand as string)
            set sc to ""
            try
                set sc to (name of active scheme of cand as string)
            end try
            set out to out & nm & tab & ld & tab & sc & linefeed
        end repeat
        return out
    end tell
end run
