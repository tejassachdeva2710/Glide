"""Small Win32 helpers shared by the Windows-only backends.

ctypes only: no new dependency, and nothing here is imported on other platforms
except for the shared tag constant (which is plain data).
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

# Marks our own injected events in dwExtraInfo so the input hook can tell
# agent input from real user input, like Quartz's kCGEventSourceUserData tag.
OUR_TAG = 0x05C7D1FE

_DPI_AWARE = False


def ensure_dpi_aware() -> None:
    """Put the process in per-monitor DPI-aware mode (once).

    Display rects, cursor positions and mouse injection then all share the
    same physical virtual-screen pixel space instead of being virtualized by
    Windows at non-100% scaling.
    """
    global _DPI_AWARE
    if _DPI_AWARE or sys.platform != "win32":
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    # Windows 10 1703+ supports per-monitor awareness v2.
    set_context = getattr(user32, "SetProcessDpiAwarenessContext", None)
    if set_context and set_context(ctypes.c_void_p(-4)):
        _DPI_AWARE = True
        return

    # Earlier builds support v1. If the host already set a DPI mode, Windows
    # rejects changes. Verify that the current mode still gives physical pixels.
    shcore = ctypes.WinDLL("shcore", use_last_error=True)
    per_monitor = 2
    if shcore.SetProcessDpiAwareness(per_monitor) != 0:
        current = ctypes.c_int()
        if shcore.GetProcessDpiAwareness(None, ctypes.byref(current)) != 0 or current.value != per_monitor:
            raise RuntimeError("Per-monitor DPI awareness unavailable. Run Glide in a fresh Python process.")
    _DPI_AWARE = True


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION_CLASS = 20
ERROR_ACCESS_DENIED = 5
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
SW_RESTORE = 9
VK_MENU = 0x12
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

_START_APPS_CACHE: dict[str, str] | None = None

_APP_URIS: dict[str, str] = {
    "spotify": "spotify:",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
    "clock": "ms-clock:",
    "alarms": "ms-clock:",
    "weather": "bingweather:",
    "photos": "ms-photos:",
    "camera": "microsoft.windows.camera:",
    "maps": "bingmaps:",
}

_WINDOW_STEM_ALIASES: dict[str, tuple[str, ...]] = {
    "edge": ("msedge", "edge"),
    "microsoft edge": ("msedge", "edge"),
    "chrome": ("chrome",),
    "google chrome": ("chrome",),
    "firefox": ("firefox",),
    "code": ("code",),
    "vscode": ("code",),
    "visual studio code": ("code",),
    "paint": ("mspaint",),
    "calculator": ("calc", "calculatorapp"),
    "calc": ("calc", "calculatorapp"),
    "terminal": ("windowsterminal", "wt", "powershell", "cmd"),
    "windows terminal": ("windowsterminal", "wt"),
    "explorer": ("explorer",),
    "file explorer": ("explorer",),
    "spotify": ("spotify",),
    "notepad": ("notepad",),
}

_UNSAFE_OPEN_CHARS = re.compile(r'[&|;<>`$"\r\n\x00-\x1f]')

_USER_FOLDERS = {
    "home": ".",
    "desktop": "Desktop",
    "documents": "Documents",
    "downloads": "Downloads",
    "music": "Music",
    "pictures": "Pictures",
    "videos": "Videos",
}

_EDGE_PATHS = (
    "msedge.exe",
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
)
_CHROME_PATHS = (
    "chrome.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
)
_VSCODE_PATHS = (
    "Code.exe",
    r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe",
    r"%ProgramFiles%\Microsoft VS Code\Code.exe",
)

_APP_ALIASES: dict[str, tuple[str, ...]] = {
    "notepad": ("notepad.exe",),
    "calc": ("calc.exe",),
    "calculator": ("calc.exe",),
    "paint": ("mspaint.exe",),
    "mspaint": ("mspaint.exe",),
    "explorer": ("explorer.exe",),
    "file explorer": ("explorer.exe",),
    "files": ("explorer.exe",),
    "edge": _EDGE_PATHS,
    "microsoft edge": _EDGE_PATHS,
    "chrome": _CHROME_PATHS,
    "google chrome": _CHROME_PATHS,
    "firefox": (
        "firefox.exe",
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
    ),
    "code": _VSCODE_PATHS,
    "vscode": _VSCODE_PATHS,
    "visual studio code": _VSCODE_PATHS,
    "wt": ("wt.exe",),
    "terminal": ("wt.exe", "powershell.exe", "cmd.exe"),
    "windows terminal": ("wt.exe",),
    "cmd": ("cmd.exe",),
    "command prompt": ("cmd.exe",),
    "powershell": ("pwsh.exe", "powershell.exe"),
    "task manager": ("taskmgr.exe",),
    "taskmgr": ("taskmgr.exe",),
}


class _TOKEN_ELEVATION(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wintypes.DWORD)]


def is_process_elevated(pid: int | None = None) -> bool | None:
    """Return True if `pid` (default: current process) is elevated, False if not,
    or None if elevation could not be determined."""
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL

    close_proc = False
    if pid is None:
        hproc = kernel32.GetCurrentProcess()
    else:
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not hproc:
            err = ctypes.get_last_error()
            if err == ERROR_ACCESS_DENIED and is_process_elevated(None) is False:
                return True
            return None
        close_proc = True

    htoken = wintypes.HANDLE()
    try:
        if not advapi32.OpenProcessToken(hproc, TOKEN_QUERY, ctypes.byref(htoken)):
            err = ctypes.get_last_error()
            if pid is not None and err == ERROR_ACCESS_DENIED and is_process_elevated(None) is False:
                return True
            return None
        elev = _TOKEN_ELEVATION()
        ret_len = wintypes.DWORD(0)
        if not advapi32.GetTokenInformation(
            htoken, TOKEN_ELEVATION_CLASS, ctypes.byref(elev), ctypes.sizeof(elev), ctypes.byref(ret_len)
        ):
            return None
        return bool(elev.TokenIsElevated)
    finally:
        if htoken:
            kernel32.CloseHandle(htoken)
        if close_proc and hproc:
            kernel32.CloseHandle(hproc)


def foreground_uipi_blocked() -> str | None:
    """Return an actionable warning if a non-elevated Glide targets an elevated
    foreground window (blocked by Windows UIPI), else None."""
    if sys.platform != "win32":
        return None
    if is_process_elevated(None) is True:
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int

    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    if is_process_elevated(int(pid.value)) is not True:
        return None
    buf = ctypes.create_unicode_buffer(256)
    length = user32.GetWindowTextW(hwnd, buf, 256)
    title = buf.value.strip() if length > 0 else ""
    label = f"{title!r} " if title else ""
    return (
        f"foreground window {label}(pid {pid.value}) is elevated (Administrator); "
        "UIPI blocks non-elevated SendInput. Focus a standard window or run Glide as Administrator."
    )


def _expand_windows_candidate(candidate: str) -> str | None:
    expanded = os.path.expandvars(candidate)
    if os.path.isabs(expanded):
        return expanded if os.path.isfile(expanded) else None
    return shutil.which(expanded)


def _find_start_menu_shortcut(name: str) -> Path | None:
    key = name.strip().lower()
    if not key:
        return None
    roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    partial: Path | None = None
    for root in roots:
        if not root.is_dir():
            continue
        for entry in root.rglob("*.lnk"):
            stem = entry.stem.lower()
            if stem == key:
                return entry
            if partial is None and key in stem:
                partial = entry
    return partial


def _spawn_detached(argv: list[str]) -> None:
    subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
    )


def _process_image_stem(kernel32, pid: int) -> str:
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return ""
        return Path(buf.value).stem.lower()
    finally:
        kernel32.CloseHandle(hproc)


def _bring_window_to_foreground(user32, kernel32, hwnd: int) -> bool:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_RESTORE)
    if user32.SetForegroundWindow(hwnd):
        return True

    fg = user32.GetForegroundWindow()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)
    cur_tid = kernel32.GetCurrentThreadId()
    attached_fg = False
    attached_target = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if target_tid and target_tid not in (cur_tid, fg_tid):
            attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY, 0)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
        user32.ShowWindow(hwnd, SW_RESTORE)
        ok = bool(user32.SetForegroundWindow(hwnd))
        return ok or user32.GetForegroundWindow() == hwnd
    finally:
        if attached_target:
            user32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)


def _focus_existing_window(target: str) -> bool:
    """Focus a matching visible top-level window if one is already open."""
    if sys.platform != "win32":
        return False
    key = target.strip().lower().removesuffix(".exe")
    if not key:
        return False
    alias_stems = _WINDOW_STEM_ALIASES.get(key, (key,))
    own_pid = os.getpid()

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        wndenumproc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [wndenumproc, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        user32.AttachThreadInput.restype = wintypes.BOOL
        user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]

        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        matches: list[tuple[int, int]] = []

        @wndenumproc
        def _enum_cb(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(256)
            length = user32.GetWindowTextW(hwnd, buf, 256)
            title = buf.value.strip() if length > 0 else ""
            if not title:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value or int(pid.value) == own_pid:
                return True
            stem = _process_image_stem(kernel32, int(pid.value))
            title_low = title.lower()
            score: int | None = None
            if stem in alias_stems or stem == key:
                score = 0
            elif stem and any(a in stem for a in alias_stems):
                score = 1
            elif title_low == key or re.search(rf"\b{re.escape(key)}\b", title_low):
                score = 2
            if score is not None:
                matches.append((score, int(hwnd)))
            return True

        user32.EnumWindows(_enum_cb, 0)
        if not matches:
            return False
        matches.sort(key=lambda item: item[0])
        return _bring_window_to_foreground(user32, kernel32, matches[0][1])
    except OSError:
        return False


def _is_uri_registered(uri: str) -> bool:
    if sys.platform != "win32":
        return False
    scheme = uri.split(":", 1)[0]
    if not scheme:
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme):
            return True
    except OSError:
        return False


def _get_start_apps() -> dict[str, str]:
    """Query Microsoft Store / Start Menu AppsFolder IDs once and cache per process."""
    global _START_APPS_CACHE
    if _START_APPS_CACHE is not None:
        return _START_APPS_CACHE
    mapping: dict[str, str] = {}
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            raw = json.loads(proc.stdout)
            entries = [raw] if isinstance(raw, dict) else raw if isinstance(raw, list) else []
            for item in entries:
                if not isinstance(item, dict):
                    continue
                app_name = str(item.get("Name") or "").strip().lower()
                app_id = str(item.get("AppID") or "").strip()
                if app_name and app_id and app_name not in mapping:
                    mapping[app_name] = app_id
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    _START_APPS_CACHE = mapping
    return mapping


def _find_start_app_id(target: str) -> str | None:
    key = target.strip().lower().removesuffix(".exe")
    if not key:
        return None
    apps = _get_start_apps()
    if key in apps:
        return apps[key]
    word_hits = [
        (len(name), app_id)
        for name, app_id in apps.items()
        if name.startswith(f"{key} ") or key in name.split()
    ]
    if word_hits:
        return min(word_hits, key=lambda x: x[0])[1]
    sub_hits = [(len(name), app_id) for name, app_id in apps.items() if key in name]
    if sub_hits:
        return min(sub_hits, key=lambda x: x[0])[1]
    return None


def open_target_windows(name: str) -> str | None:
    """Safely focus or launch a Windows app or user folder without shell interpolation.

    Returns None on success or an error string (`open_not_found: ...`) on failure.
    """
    target = (name or "").strip()
    if not target or _UNSAFE_OPEN_CHARS.search(target) or ".." in Path(target).parts:
        return f"open_not_found: invalid app or folder name {name!r}"

    low = target.lower()
    if low in _USER_FOLDERS:
        folder = Path.home() / _USER_FOLDERS[low] if _USER_FOLDERS[low] != "." else Path.home()
        if folder.is_dir():
            explorer = shutil.which("explorer.exe") or "explorer.exe"
            try:
                _spawn_detached([explorer, str(folder)])
                return None
            except OSError as exc:
                return f"open_failed: {exc}"

    # 1. Focus an already-running visible window matching the app name.
    if _focus_existing_window(target):
        return None

    # 2. Common registered URI schemes + PATH / executable aliases + Start Menu .lnk shortcuts.
    uri = _APP_URIS.get(low)
    if uri and _is_uri_registered(uri):
        try:
            os.startfile(uri)
            return None
        except OSError as exc:
            return f"open_failed: {exc}"

    candidates: list[str] = list(_APP_ALIASES.get(low, ()))
    if not candidates:
        candidates.append(target)
        if not low.endswith(".exe"):
            candidates.append(f"{target}.exe")

    for cand in candidates:
        exe = _expand_windows_candidate(cand)
        if exe:
            try:
                _spawn_detached([exe])
                return None
            except OSError as exc:
                return f"open_failed: {exc}"

    shortcut = _find_start_menu_shortcut(target)
    if shortcut is not None:
        try:
            os.startfile(str(shortcut))
            return None
        except OSError as exc:
            return f"open_failed: {exc}"

    # 3. Microsoft Store / MSIX / UWP fallback via shell:AppsFolder\<AppID>.
    app_id = _find_start_app_id(target)
    if app_id:
        explorer = shutil.which("explorer.exe") or "explorer.exe"
        try:
            _spawn_detached([explorer, f"shell:AppsFolder\\{app_id}"])
            return None
        except OSError as exc:
            return f"open_failed: {exc}"

    return f"open_not_found: could not find app or folder {target!r}"
