"""Offline unit tests for Windows `glide doctor` checks."""

from __future__ import annotations

import builtins
import sys
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only")


def test_perm_checks_windows_all_ok(monkeypatch):
    from glide import _win32, cli
    from glide.act import interrupt
    from glide.capture import backends

    class FakeDXCAM:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    class FakeMonitor:
        error = None

        def __init__(self, _ks):
            pass

        def start(self):
            return self

        def stop(self):
            pass

    fake_sd = SimpleNamespace(
        query_devices=lambda kind=None: (
            {"name": "USB Mic"}
            if kind == "input"
            else [{"name": "USB Mic", "max_input_channels": 2}, {"name": "Speakers", "max_input_channels": 0}]
        )
    )

    import importlib.util

    monkeypatch.setattr(_win32, "ensure_dpi_aware", lambda: None)
    monkeypatch.setattr(_win32, "is_process_elevated", lambda pid=None: True)
    monkeypatch.setattr(_win32, "foreground_uipi_blocked", lambda: None)
    monkeypatch.setattr(backends, "MSSBackend", lambda: SimpleNamespace())
    monkeypatch.setattr(backends, "DXCAMBackend", FakeDXCAM)
    monkeypatch.setattr(interrupt, "UserInputMonitor", FakeMonitor)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object() if name == "dxcam" else None)
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    rows = dict((name, (status, why)) for name, status, why in cli._perm_checks_windows())
    assert rows["Screen capture"][0] == "ok" and "dxcam (DXGI) ready" in rows["Screen capture"][1]
    assert rows["Input hooks"][0] == "ok" and "WH_KEYBOARD_LL" in rows["Input hooks"][1]
    assert rows["Input injection"][0] == "ok" and "Administrator" in rows["Input injection"][1]
    assert rows["Microphone"][0] == "ok" and "USB Mic" in rows["Microphone"][1]


def test_perm_checks_windows_fallback_uipi_and_missing_mic(monkeypatch):
    import importlib.util

    from glide import _win32, cli
    from glide.act import interrupt
    from glide.capture import backends

    class FakeMonitor:
        error = "hook error"

        def __init__(self, _ks):
            pass

        def start(self):
            return self

        def stop(self):
            pass

    monkeypatch.setattr(_win32, "ensure_dpi_aware", lambda: None)
    monkeypatch.setattr(_win32, "is_process_elevated", lambda pid=None: False)
    monkeypatch.setattr(_win32, "foreground_uipi_blocked", lambda: "foreground window 'Task Manager' is elevated")
    monkeypatch.setattr(backends, "MSSBackend", lambda: SimpleNamespace())
    monkeypatch.setattr(
        backends,
        "DXCAMBackend",
        lambda: (_ for _ in ()).throw(RuntimeError("(-2147024891, 'Access is denied.')")),
    )
    monkeypatch.setattr(interrupt, "UserInputMonitor", FakeMonitor)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object() if name == "dxcam" else None)
    monkeypatch.delitem(sys.modules, "sounddevice", raising=False)

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "sounddevice":
            raise ImportError("no sounddevice")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    rows = dict((name, (status, why)) for name, status, why in cli._perm_checks_windows())
    assert rows["Screen capture"] == (
        "ok",
        "mss fallback ready (DXGI unavailable in non-interactive session; will use DXGI on desktop)",
    )
    assert rows["Input hooks"] == ("error", "hook error")
    assert rows["Input injection"][0] == "UIPI blocked" and "Task Manager" in rows["Input injection"][1]
    assert rows["Microphone"][0] == "not checked" and "glide[voice]" in rows["Microphone"][1]


def test_perm_checks_windows_dxcam_not_installed(monkeypatch):
    import importlib.util

    from glide import _win32, cli
    from glide.act import interrupt
    from glide.capture import backends

    class FakeMonitor:
        error = None

        def __init__(self, _ks):
            pass

        def start(self):
            return self

        def stop(self):
            pass

    monkeypatch.setattr(_win32, "ensure_dpi_aware", lambda: None)
    monkeypatch.setattr(_win32, "is_process_elevated", lambda pid=None: False)
    monkeypatch.setattr(_win32, "foreground_uipi_blocked", lambda: None)
    monkeypatch.setattr(backends, "MSSBackend", lambda: SimpleNamespace())
    monkeypatch.setattr(interrupt, "UserInputMonitor", FakeMonitor)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setitem(
        sys.modules,
        "sounddevice",
        SimpleNamespace(query_devices=lambda kind=None: {"name": "Mic"} if kind == "input" else []),
    )

    rows = dict((name, (status, why)) for name, status, why in cli._perm_checks_windows())
    assert rows["Screen capture"] == ("ok", "mss fallback ready (dxcam not installed)")
