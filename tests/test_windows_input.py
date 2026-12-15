"""Windows SendInput backend: pure translations tested with a fake dispatcher.

Nothing here calls SendInput: tests stay offline and inject no real input.
"""

from __future__ import annotations

import ctypes
import sys
from types import SimpleNamespace

import pytest

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only")


def signed32(value: int) -> int:
    return value - (1 << 32) if value >= (1 << 31) else value


@pytest.fixture
def backend(monkeypatch):
    from glide.act.windows import WindowsBackend

    monkeypatch.setattr("glide.act.windows.time", SimpleNamespace(sleep=lambda _s: None))
    instance = WindowsBackend.__new__(WindowsBackend)
    instance._user32 = SimpleNamespace(MapVirtualKeyW=lambda vk, mode: 30)
    instance._virtual_screen = lambda: (0, 0, 1920, 1080)
    sent: list = []
    instance._dispatch = sent.append
    return instance, sent


@windows_only
def test_input_struct_layout_matches_win32():
    from glide.act import windows as W

    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(W.INPUT) == expected


def test_key_map_covers_shared_key_names():
    from glide.act import windows as W
    from glide.act.keys import KEY_CODES

    assert set(KEY_CODES) - set(W.VK_NAMES) == {"fn"}
    assert W.VK_NAMES["a"] == 0x41 and W.VK_NAMES["7"] == 0x37
    assert W.VK_NAMES["cmd"] == 0x5B  # Windows key
    assert W.VK_NAMES["option"] == 0xA4  # Alt
    assert W.VK_NAMES["escape"] == 0x1B and W.VK_NAMES["return"] == 0x0D


def test_normalize_absolute_handles_multi_monitor_and_clamps():
    from glide.act.windows import normalize_absolute

    assert normalize_absolute(0, 0, 0, 0, 1920, 1080) == (0, 0)
    assert normalize_absolute(1919, 1079, 0, 0, 1920, 1080) == (65535, 65535)
    assert normalize_absolute(0, 0, -1920, -200, 3200, 1280) == (
        round(1920 * 65535 / 3199),
        round(200 * 65535 / 1279),
    )
    assert normalize_absolute(-9999, 9999, 0, 0, 1920, 1080) == (0, 65535)


def test_mouse_move_is_absolute_virtual_desk_and_tagged(backend):
    from glide.act import windows as W
    from glide._win32 import OUR_TAG
    from glide.act.events import OSEvent

    b, sent = backend
    b.post(OSEvent("mouse_move", 959.5, 539.5))
    assert len(sent) == 1 and len(sent[0]) == 1
    inp = sent[0][0]
    assert inp.type == W.INPUT_MOUSE
    assert inp.mi.dwFlags == (W.MOUSEEVENTF_MOVE | W.MOUSEEVENTF_ABSOLUTE | W.MOUSEEVENTF_VIRTUALDESK)
    assert inp.mi.dx == round(959.5 * 65535 / 1919)
    assert inp.mi.dy == round(539.5 * 65535 / 1079)
    assert inp.mi.dwExtraInfo == OUR_TAG


def test_mouse_buttons_and_double_click(backend):
    from glide.act import windows as W
    from glide.act.events import OSEvent

    b, sent = backend
    b.post(OSEvent("mouse_down", 10, 20, button="right"))
    flags = [i.mi.dwFlags for i in sent[-1]]
    assert flags[0] == (W.MOUSEEVENTF_MOVE | W.MOUSEEVENTF_ABSOLUTE | W.MOUSEEVENTF_VIRTUALDESK)
    assert flags[-1] == W.MOUSEEVENTF_RIGHTDOWN
    b.post(OSEvent("mouse_up", button="right"))  # hold/release has no coordinates
    assert [i.mi.dwFlags for i in sent[-1]] == [W.MOUSEEVENTF_RIGHTUP]
    b.post(OSEvent("mouse_move", 30, 40))  # move with a held button is a drag on Windows too
    assert [i.mi.dwFlags for i in sent[-1]] == [W.MOUSEEVENTF_MOVE | W.MOUSEEVENTF_ABSOLUTE | W.MOUSEEVENTF_VIRTUALDESK]


def test_scroll_directions_and_wheel_units(backend):
    from glide.act import windows as W
    from glide.act.events import OSEvent

    b, sent = backend
    b.post(OSEvent("scroll", 10, 20, dx=-2, dy=-3))  # CG: dy -3 = down, dx -2 = right
    inputs = sent[-1]
    assert inputs[0].mi.dwFlags & W.MOUSEEVENTF_MOVE
    wheels = [i for i in inputs if i.mi.dwFlags in {W.MOUSEEVENTF_WHEEL, W.MOUSEEVENTF_HWHEEL}]
    assert [i.mi.dwFlags for i in wheels] == [W.MOUSEEVENTF_WHEEL, W.MOUSEEVENTF_HWHEEL]
    assert signed32(wheels[0].mi.mouseData) == -360  # 3 lines down
    assert signed32(wheels[1].mi.mouseData) == 240  # 2 lines right


def test_key_events_use_virtual_keys_scan_codes_and_tags(backend):
    from glide.act import windows as W
    from glide._win32 import OUR_TAG
    from glide.act.events import OSEvent

    b, sent = backend
    b.post(OSEvent("key_down", keycode=55, key="cmd"))
    inp = sent[-1][0]
    assert inp.type == W.INPUT_KEYBOARD
    assert inp.ki.wVk == 0x5B
    assert inp.ki.dwFlags & W.KEYEVENTF_EXTENDEDKEY and not inp.ki.dwFlags & W.KEYEVENTF_KEYUP
    assert inp.ki.dwExtraInfo == OUR_TAG
    b.post(OSEvent("key_up", keycode=0, key="a"))
    inp = sent[-1][0]
    assert inp.ki.wVk == 0x41 and inp.ki.wScan > 0
    assert inp.ki.dwFlags & W.KEYEVENTF_KEYUP and not inp.ki.dwFlags & W.KEYEVENTF_EXTENDEDKEY
    with pytest.raises(ValueError, match="unavailable key"):
        b.post(OSEvent("key_down", keycode=63, key="fn"))


def test_unicode_types_utf16_code_units_without_layout(backend):
    from glide.act import windows as W
    from glide._win32 import OUR_TAG
    from glide.act.events import OSEvent

    b, sent = backend
    b.post(OSEvent("unicode", text="a\U0001f600"))
    inputs = sent[-1]
    assert len(inputs) == 6
    assert [i.ki.wScan for i in inputs] == [0x61, 0x61, 0xD83D, 0xD83D, 0xDE00, 0xDE00]
    assert [i.ki.dwFlags for i in inputs] == [
        W.KEYEVENTF_UNICODE,
        W.KEYEVENTF_UNICODE | W.KEYEVENTF_KEYUP,
    ] * 3
    assert all(i.ki.wVk == 0 and i.ki.dwExtraInfo == OUR_TAG for i in inputs)


def test_send_input_failure_surfaces_uipi(monkeypatch):
    from glide.act.windows import WindowsBackend
    from glide.act.events import OSEvent

    monkeypatch.setattr(ctypes, "get_last_error", lambda: 0, raising=False)
    b = WindowsBackend.__new__(WindowsBackend)
    b._virtual_screen = lambda: (0, 0, 1920, 1080)
    b._user32 = SimpleNamespace(SendInput=lambda *a: 0)
    with pytest.raises(OSError, match="elevated"):
        b.post(OSEvent("mouse_move", 1, 2))
    with pytest.raises(ValueError, match="unknown event kind"):
        b._dispatch = lambda inputs: None
        b.post(OSEvent("bogus"))


@windows_only
def test_backend_factory_selects_by_platform():
    from glide.act.backend import make_input_backend
    from glide.act.quartz import DryRunBackend
    from glide.act.windows import WindowsBackend

    assert isinstance(make_input_backend(False), DryRunBackend)
    assert isinstance(make_input_backend(True), WindowsBackend)


def test_smooth_cursor_glide_ease_out_and_tags():
    from ctypes import wintypes

    from glide._win32 import OUR_TAG
    from glide.act import windows as W
    from glide.act.events import OSEvent

    sleeps: list[float] = []
    sent: list[list[W.INPUT]] = []
    cursor = [0, 0]

    def fake_get_cursor_pos(ptr):
        pt = ctypes.cast(ptr, ctypes.POINTER(wintypes.POINT)).contents
        pt.x, pt.y = cursor[0], cursor[1]
        return True

    b = W.WindowsBackend.__new__(W.WindowsBackend)
    b.glide_ms = W.DEFAULT_GLIDE_MS
    b._sleep = sleeps.append
    b._uipi_check = None
    b._user32 = SimpleNamespace(MapVirtualKeyW=lambda vk, mode: 30, GetCursorPos=fake_get_cursor_pos)
    b._virtual_screen = lambda: (0, 0, 1920, 1080)
    b._dispatch = sent.append

    b.post(OSEvent("mouse_move", 1600.0, 900.0))
    assert W.MIN_GLIDE_STEPS <= len(sent) <= W.MAX_GLIDE_STEPS
    assert len(sleeps) == len(sent) - 1
    total_ms = sum(sleeps) * 1000.0 * len(sent) / max(1, len(sleeps))
    assert W.MIN_GLIDE_MS - 1.0 <= total_ms <= W.MAX_GLIDE_MS + 1.0
    # Every intermediate SendInput step must carry OUR_TAG and virtualdesk absolute move flags.
    for batch in sent:
        assert len(batch) == 1
        inp = batch[0]
        assert inp.mi.dwFlags == (W.MOUSEEVENTF_MOVE | W.MOUSEEVENTF_ABSOLUTE | W.MOUSEEVENTF_VIRTUALDESK)
        assert inp.mi.dwExtraInfo == OUR_TAG
    # Ease-out: first step covers more distance than the last step, and final lands at target.
    dxs = [batch[0].mi.dx for batch in sent]
    assert dxs[0] > (dxs[-1] - dxs[-2])
    expected_nx, expected_ny = W.normalize_absolute(1600.0, 900.0, 0, 0, 1920, 1080)
    assert (sent[-1][0].mi.dx, sent[-1][0].mi.dy) == (expected_nx, expected_ny)

    # glide_ms=0 posts one instant jump with no sleeps.
    sent.clear()
    sleeps.clear()
    b.glide_ms = 0.0
    b.post(OSEvent("mouse_move", 500.0, 400.0))
    assert len(sent) == 1 and sleeps == []


def test_smooth_drag_sequence_glides_start_presses_glides_end_and_releases():
    from ctypes import wintypes

    from glide._win32 import OUR_TAG
    from glide.act import windows as W
    from glide.act.events import OSEvent

    sleeps: list[float] = []
    sent: list[list[W.INPUT]] = []
    cursor = [100, 100]

    def fake_get_cursor_pos(ptr):
        pt = ctypes.cast(ptr, ctypes.POINTER(wintypes.POINT)).contents
        pt.x, pt.y = cursor[0], cursor[1]
        return True

    def record_dispatch(inputs):
        sent.append(inputs)
        last = inputs[-1]
        if last.type == W.INPUT_MOUSE and (last.mi.dwFlags & W.MOUSEEVENTF_ABSOLUTE):
            cursor[0] = round(last.mi.dx * 1919 / 65535)
            cursor[1] = round(last.mi.dy * 1079 / 65535)

    b = W.WindowsBackend.__new__(W.WindowsBackend)
    b.glide_ms = W.DEFAULT_GLIDE_MS
    b._sleep = sleeps.append
    b._uipi_check = None
    b._user32 = SimpleNamespace(MapVirtualKeyW=lambda vk, mode: 30, GetCursorPos=fake_get_cursor_pos)
    b._virtual_screen = lambda: (0, 0, 1920, 1080)
    b._dispatch = record_dispatch

    b.post(OSEvent("mouse_move", 300.0, 200.0))
    move_count = len(sent)
    b.post(OSEvent("mouse_down", button="left"))
    down_idx = len(sent) - 1
    b.post(OSEvent("mouse_drag", 900.0, 600.0))
    drag_count = len(sent) - (down_idx + 1)
    b.post(OSEvent("mouse_up", button="left"))

    assert W.MIN_GLIDE_STEPS <= move_count <= W.MAX_GLIDE_STEPS
    assert W.MIN_GLIDE_STEPS <= drag_count <= W.MAX_GLIDE_STEPS
    assert sent[down_idx][0].mi.dwFlags == W.MOUSEEVENTF_LEFTDOWN
    assert sent[-1][0].mi.dwFlags == W.MOUSEEVENTF_LEFTUP
    assert all(inp.mi.dwExtraInfo == OUR_TAG for batch in sent for inp in batch)


def test_proactive_uipi_check_blocks_with_actionable_error():
    from glide.act import windows as W
    from glide.act.events import OSEvent

    send_called = []
    b = W.WindowsBackend.__new__(W.WindowsBackend)
    b.glide_ms = 0.0
    b._virtual_screen = lambda: (0, 0, 1920, 1080)
    b._user32 = SimpleNamespace(SendInput=lambda *a: send_called.append(True) or 1)
    b._uipi_check = lambda: (
        "foreground window 'Task Manager' (pid 4242) is elevated (Administrator); "
        "UIPI blocks non-elevated SendInput."
    )

    with pytest.raises(PermissionError, match="Administrator"):
        b.post(OSEvent("mouse_move", 10, 20))
    assert send_called == []


def test_foreground_uipi_blocked_detects_elevated_target(monkeypatch):
    from glide import _win32

    monkeypatch.setattr(_win32, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(_win32, "is_process_elevated", lambda pid=None: False if pid is None else True)

    def _get_pid(_hwnd, pid_ptr):
        ctypes.cast(pid_ptr, ctypes.POINTER(ctypes.wintypes.DWORD)).contents.value = 999
        return 1

    def _get_text(_hwnd, buf, _size):
        buf.value = "Administrator: Windows PowerShell"
        return len(buf.value)

    class _Fn:
        def __init__(self, fn):
            self._fn = fn

        def __call__(self, *args):
            return self._fn(*args)

    fake_user32 = SimpleNamespace(
        GetForegroundWindow=_Fn(lambda: 123),
        GetWindowThreadProcessId=_Fn(_get_pid),
        GetWindowTextW=_Fn(_get_text),
    )

    monkeypatch.setattr(_win32.ctypes, "WinDLL", lambda name, **kw: fake_user32)
    msg = _win32.foreground_uipi_blocked()
    assert msg is not None and "Administrator: Windows PowerShell" in msg and "999" in msg and "UIPI" in msg

    # Elevated Glide is never blocked by UIPI.
    monkeypatch.setattr(_win32, "is_process_elevated", lambda pid=None: True)
    assert _win32.foreground_uipi_blocked() is None


def test_windows_open_target_and_live_executor(monkeypatch, tmp_path):
    import asyncio

    from glide import _win32
    from glide.act.executor import Executor
    from glide.act.quartz import DryRunBackend
    from glide.clock import SessionClock
    from glide.commands import parse_line

    launched: list[list[str]] = []
    monkeypatch.setattr(_win32, "_focus_existing_window", lambda _n: False)
    monkeypatch.setattr(_win32, "_is_uri_registered", lambda _u: False)
    monkeypatch.setattr(_win32, "_get_start_apps", lambda: {})
    monkeypatch.setattr(_win32, "_spawn_detached", lambda argv: launched.append(argv))
    monkeypatch.setattr(_win32.shutil, "which", lambda name: f"C:\\Windows\\System32\\{name}" if name == "notepad.exe" else None)

    assert _win32.open_target_windows("Notepad") is None
    assert launched == [["C:\\Windows\\System32\\notepad.exe"]]

    # Rejects unsafe shell metacharacters without launching anything.
    err = _win32.open_target_windows("notepad & calc")
    assert err is not None and err.startswith("open_not_found:")
    assert len(launched) == 1

    # Missing target reports open_not_found.
    monkeypatch.setattr(_win32, "_find_start_menu_shortcut", lambda _n: None)
    assert _win32.open_target_windows("NonExistentAppXYZ").startswith("open_not_found:")

    # Executor routes live `open` to open_target_windows on win32.
    if sys.platform == "win32":
        ex = Executor(DryRunBackend(), SessionClock(), live=True)
        res = asyncio.run(ex.execute(parse_line('open "Notepad"'), None))
        assert res.error is None and res.injected is True and len(launched) == 2


def test_open_target_windows_focuses_existing_window_and_store_fallback(monkeypatch):
    from glide import _win32

    monkeypatch.setattr(_win32, "sys", SimpleNamespace(platform="win32"))
    shown: list[tuple[int, int]] = []
    fg_calls: list[int] = []
    alt_events: list[tuple[int, int]] = []

    windows = [
        (101, True, "Some Random Chrome Page", 2001, "chrome"),
        (202, False, "Spotify Hidden", 3001, "spotify"),
        (303, True, "Spotify Premium", 3002, "spotify"),
    ]

    def fake_enum(cb, lparam):
        for hwnd, *_ in windows:
            if not cb(hwnd, lparam):
                break
        return True

    def fake_is_visible(hwnd):
        return next(w[1] for w in windows if w[0] == hwnd)

    def fake_get_text(hwnd, buf, _n):
        title = next(w[2] for w in windows if w[0] == hwnd)
        buf.value = title
        return len(title)

    def fake_get_pid(hwnd, pid_ptr):
        if pid_ptr is not None:
            pid = next(w[3] for w in windows if w[0] == hwnd)
            ctypes.cast(pid_ptr, ctypes.POINTER(ctypes.wintypes.DWORD)).contents.value = pid
        return 42

    def fake_set_fg(hwnd):
        fg_calls.append(hwnd)
        # First direct attempt fails so Alt/AttachThreadInput fallback runs and succeeds.
        return len(fg_calls) >= 2

    class _Fn:
        def __init__(self, fn):
            self._fn = fn

        def __call__(self, *args):
            return self._fn(*args)

    fake_user32 = SimpleNamespace(
        EnumWindows=_Fn(fake_enum),
        IsWindowVisible=_Fn(fake_is_visible),
        GetWindowTextW=_Fn(fake_get_text),
        GetWindowThreadProcessId=_Fn(fake_get_pid),
        IsIconic=_Fn(lambda _h: True),
        ShowWindow=_Fn(lambda h, cmd: shown.append((h, cmd)) or True),
        SetForegroundWindow=_Fn(fake_set_fg),
        GetForegroundWindow=_Fn(lambda: 101),
        AttachThreadInput=_Fn(lambda *_a: True),
        keybd_event=_Fn(lambda vk, _scan, flags, _extra: alt_events.append((vk, flags))),
    )
    fake_kernel32 = SimpleNamespace(
        OpenProcess=_Fn(lambda _acc, _inh, pid: pid),
        QueryFullProcessImageNameW=_Fn(lambda *_a: True),
        GetCurrentThreadId=_Fn(lambda: 99),
        CloseHandle=_Fn(lambda _h: True),
    )

    def fake_windll(name, **_kw):
        return fake_user32 if name == "user32" else fake_kernel32

    monkeypatch.setattr(_win32.ctypes, "WinDLL", fake_windll)
    monkeypatch.setattr(
        _win32,
        "_process_image_stem",
        lambda _k, pid: next(w[4] for w in windows if w[3] == pid),
    )

    spawned: list[list[str]] = []
    monkeypatch.setattr(_win32, "_spawn_detached", lambda argv: spawned.append(argv))

    # 1. Existing visible Spotify window is restored and brought to foreground without spawning.
    assert _win32.open_target_windows("Spotify") is None
    assert fg_calls == [303, 303]
    assert (303, _win32.SW_RESTORE) in shown
    assert alt_events  # Alt-key fallback fired when initial SetForegroundWindow returned False
    assert spawned == []

    # 2. Store / MSIX fallback via Get-StartApps + shell:AppsFolder\<AppID> (and cached).
    monkeypatch.setattr(_win32, "_focus_existing_window", lambda _n: False)
    monkeypatch.setattr(_win32, "_is_uri_registered", lambda _u: False)
    monkeypatch.setattr(_win32.shutil, "which", lambda name: "C:\\Windows\\explorer.exe" if name == "explorer.exe" else None)
    monkeypatch.setattr(_win32, "_find_start_menu_shortcut", lambda _n: None)
    monkeypatch.setattr(_win32, "_START_APPS_CACHE", None)

    ps_calls: list[list[str]] = []

    def fake_run(argv, **_kw):
        ps_calls.append(argv)
        return SimpleNamespace(
            returncode=0,
            stdout='[{"Name": "Spotify", "AppID": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"}]',
        )

    monkeypatch.setattr(_win32.subprocess, "run", fake_run)
    assert _win32.open_target_windows("Spotify") is None
    assert spawned == [["C:\\Windows\\explorer.exe", "shell:AppsFolder\\SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"]]
    assert len(ps_calls) == 1

    # Cache hit on missing app does NOT re-invoke PowerShell and returns open_not_found.
    err = _win32.open_target_windows("MissingStoreApp999")
    assert err == "open_not_found: could not find app or folder 'MissingStoreApp999'"
    assert len(ps_calls) == 1
