param(
    [Parameter(Mandatory = $true)][string]$Output,
    [string]$ProcessName = "stellaris",
    [int]$WarmupMs = 400
)

# Capture only the Stellaris client area (never the desktop). Prints one JSON line.
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class StellarisShotNative {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr hWnd, out RECT r);
    [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr hWnd, ref POINT p);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint uFlags);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
}
"@

$topmost = $false
try {
    [void][StellarisShotNative]::SetProcessDPIAware()
    $p = Get-Process -Name $ProcessName -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowHandle -ne 0 } |
        Sort-Object StartTime -Descending | Select-Object -First 1
    if (-not $p) {
        Write-Output (@{ ok = $false; error = "window_not_found" } | ConvertTo-Json -Compress)
        exit 3
    }
    $hwnd = [IntPtr]$p.MainWindowHandle
    if ([StellarisShotNative]::IsIconic($hwnd)) {
        [void][StellarisShotNative]::ShowWindow($hwnd, 9)
        Start-Sleep -Milliseconds 500
    }
    [void][StellarisShotNative]::SetForegroundWindow($hwnd)
    if ([StellarisShotNative]::GetForegroundWindow() -ne $hwnd) {
        # Windows' foreground lock may reject SetForegroundWindow from a
        # background process.  Attaching to the current foreground thread's
        # input is the workaround that has actually worked here.
        $fg = [StellarisShotNative]::GetForegroundWindow()
        [uint32]$fgPid = 0
        $fgThread = [StellarisShotNative]::GetWindowThreadProcessId($fg, [ref]$fgPid)
        $curThread = [StellarisShotNative]::GetCurrentThreadId()
        $attached = [StellarisShotNative]::AttachThreadInput($fgThread, $curThread, $true)
        try {
            [void][StellarisShotNative]::BringWindowToTop($hwnd)
            [void][StellarisShotNative]::SetForegroundWindow($hwnd)
        } finally {
            if ($attached) { [void][StellarisShotNative]::AttachThreadInput($fgThread, $curThread, $false) }
        }
        Start-Sleep -Milliseconds 250
    }
    # Windows' foreground lock may refuse SetForegroundWindow from a background
    # process.  Temporarily make the game's own window topmost so CopyFromScreen
    # cannot pick up the browser/desktop behind it; always restore in catch/finally.
    $topmost = [StellarisShotNative]::SetWindowPos($hwnd, [IntPtr]::new(-1), 0, 0, 0, 0, 0x0003)
    Start-Sleep -Milliseconds $WarmupMs

    $rect = New-Object StellarisShotNative+RECT
    if (-not [StellarisShotNative]::GetClientRect($hwnd, [ref]$rect)) { throw "get_client_rect_failed" }
    $origin = New-Object StellarisShotNative+POINT
    if (-not [StellarisShotNative]::ClientToScreen($hwnd, [ref]$origin)) { throw "client_to_screen_failed" }
    $w = [int]($rect.Right - $rect.Left)
    $h = [int]($rect.Bottom - $rect.Top)
    if ($w -lt 64 -or $h -lt 64) { throw "window_too_small" }

    $bmp = New-Object System.Drawing.Bitmap($w, $h)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    try {
        $g.CopyFromScreen($origin.X, $origin.Y, 0, 0, (New-Object System.Drawing.Size($w, $h)))
        $bmp.Save($Output, [System.Drawing.Imaging.ImageFormat]::Png)
        if ($w -gt 1920) {
            # Keep QQ images manageable: 2560x1440 game PNG is ~4.7MB.
            $nw = 1920
            $nh = [int][Math]::Round($h * (1920.0 / $w))
            $scaled = New-Object System.Drawing.Bitmap($nw, $nh)
            $sg = [System.Drawing.Graphics]::FromImage($scaled)
            try {
                $sg.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                $sg.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
                $sg.DrawImage($bmp, 0, 0, $nw, $nh)
                $scaled.Save($Output, [System.Drawing.Imaging.ImageFormat]::Png)
            } finally {
                $sg.Dispose()
                $scaled.Dispose()
            }
            $w = $nw
            $h = $nh
        }
    } finally {
        $g.Dispose()
        $bmp.Dispose()
    }
    if ($topmost) {
        [void][StellarisShotNative]::SetWindowPos($hwnd, [IntPtr]::new(-2), 0, 0, 0, 0, 0x0003)
        $topmost = $false
    }
    Write-Output (@{ ok = $true; width = $w; height = $h; bytes = (Get-Item -LiteralPath $Output).Length } | ConvertTo-Json -Compress)
} catch {
    if ($topmost -and $hwnd) {
        try { [void][StellarisShotNative]::SetWindowPos($hwnd, [IntPtr]::new(-2), 0, 0, 0, 0, 0x0003) } catch {}
    }
    Write-Output (@{ ok = $false; error = $_.Exception.Message } | ConvertTo-Json -Compress)
    exit 4
}
