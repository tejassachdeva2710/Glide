"""Windows display/capture/doctor selection. Skipped on other platforms."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only")


def test_display_number_from_device_name():
    from glide.capture.displays_win import _display_number

    assert _display_number(r"\\.\DISPLAY1", 9) == 1
    assert _display_number(r"\\.\DISPLAY12", 9) == 12
    assert _display_number("", 4) == 4


def test_windows_displays_and_cursor_are_physical_pixels():
    from glide.capture.displays import list_displays, pick_display

    displays = list_displays()
    assert displays, "expected at least one Windows display"
    assert displays[0].is_main
    assert all(d.width_pt > 0 and d.height_pt > 0 and d.scale == 1.0 for d in displays)
    try:
        picked = pick_display(0)
    except OSError:
        # Non-interactive / locked sessions disallow GetCursorPos; verify explicit display index.
        picked = pick_display(1)
    assert picked in displays


def test_windows_capture_backend_selection(monkeypatch):
    from glide.capture import backends

    class FakeDXCAM:
        name = "dxcam"

        def __init__(self, fallback=None):
            self.fallback = fallback

    monkeypatch.setattr(backends, "DXCAMBackend", FakeDXCAM)
    auto_backend = backends.make_backend("auto")
    assert isinstance(auto_backend, FakeDXCAM)
    assert isinstance(auto_backend.fallback, backends.MSSBackend)
    assert isinstance(backends.make_backend("dxcam"), FakeDXCAM)
    assert isinstance(backends.make_backend("mss"), backends.MSSBackend)

    def broken_dxcam(*_args, **_kwargs):
        raise RuntimeError("DXGI unavailable")

    monkeypatch.setattr(backends, "DXCAMBackend", broken_dxcam)
    assert isinstance(backends.make_backend("auto"), backends.MSSBackend)
    with pytest.raises(backends.CaptureError, match="dxcam"):
        backends.make_backend("dxcam")
    with pytest.raises(backends.CaptureError, match="macOS-only"):
        backends.make_backend("sck")


def test_dxcam_backend_grabs_downscales_and_falls_back(monkeypatch):
    import numpy as np
    from PIL import Image

    from glide import _win32
    from glide.capture import backends
    from glide.types import DisplayGeometry

    calls = []

    class FakeCam:
        is_released = False

        def __init__(self, target):
            self.target = target
            self.grabs = 0
            self.released = False

        def grab(self, new_frame_only=True):
            self.grabs += 1
            if self.target == (0, None) and self.grabs == 1:
                return None  # exercise static-screen retry
            return np.zeros((1080, 1920, 3), dtype=np.uint8)

        def release(self):
            self.released = True

    class FakeFactory:
        outputs = [
            [
                SimpleNamespace(
                    devicename=r"\\.\DISPLAY1",
                    desc=SimpleNamespace(DesktopCoordinates=SimpleNamespace(left=0, top=0, right=1920, bottom=1080)),
                ),
                SimpleNamespace(
                    devicename=r"\\.\DISPLAY2",
                    desc=SimpleNamespace(DesktopCoordinates=SimpleNamespace(left=-1280, top=0, right=0, bottom=720)),
                ),
            ]
        ]

    def fake_create(**kw):
        calls.append(kw)
        return FakeCam((kw["device_idx"], kw["output_idx"]))

    dpi_calls = []
    monkeypatch.setattr(_win32, "ensure_dpi_aware", lambda: dpi_calls.append(True))
    monkeypatch.setitem(
        sys.modules,
        "dxcam",
        SimpleNamespace(create=fake_create, DXFactory=FakeFactory),
    )

    backend = backends.DXCAMBackend()
    assert dpi_calls == [True]
    assert calls[0]["processor_backend"] == "numpy"
    assert calls[0]["output_color"] == "RGB"

    main = DisplayGeometry(1, 0.0, 0.0, 1920.0, 1080.0, 1.0, True)
    img = backend.grab(main, 1280)
    assert isinstance(img, Image.Image) and img.size == (1280, 720)

    secondary = DisplayGeometry(2, -1280.0, 0.0, 1280.0, 720.0, 1.0, False)
    img2 = backend.grab(secondary, 1280)
    assert img2.size == (1280, 720)
    assert calls[-1]["device_idx"] == 0 and calls[-1]["output_idx"] == 1

    # Runtime DXGI error falls back cleanly when fallback is present.
    class FailingCam:
        is_released = False

        def grab(self, new_frame_only=True):
            raise OSError("DXGI lost")

        def release(self):
            pass

    fallback = SimpleNamespace(grab=lambda d, m: Image.new("RGB", (640, 360)))
    backend._fallback = fallback
    backend._cameras[(0, None)] = FailingCam()
    assert backend.grab(main, 1280).size == (640, 360)
    backend.close()


def test_windows_doctor_permission_rows_need_no_macos_fixes():
    from glide.cli import _perm_checks_windows

    rows = _perm_checks_windows()
    names = [name for name, _status, _why in rows]
    assert names == ["Screen capture", "Input hooks", "Input injection", "Microphone"]
    assert all(status not in {"MISSING", "DENIED"} for _name, status, _why in rows)
