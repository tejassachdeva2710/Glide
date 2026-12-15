"""Screen grab backends. Each returns a PIL image already at the target size.

- ScreenCaptureKit (macOS 14+): SCScreenshotManager with an SCContentFilter
  that can exclude apps by bundle id. The GPU scales to the target size, so a
  5K display costs about the same as a 1280 px one.
- DXGI Desktop Duplication (Windows): dxcam with numpy processor and mss fallback.
- mss: portable fallback (CGWindowListCreateImage on macOS, GDI on Windows). Scales on CPU.
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Any

from PIL import Image

from ..types import DisplayGeometry
from .gate import downscale, fit_size


class CaptureError(RuntimeError):
    pass


def _cgimage_to_pil(cgimage) -> Image.Image:
    import Quartz as Q

    w = Q.CGImageGetWidth(cgimage)
    h = Q.CGImageGetHeight(cgimage)
    bpr = Q.CGImageGetBytesPerRow(cgimage)
    data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(cgimage))
    img = Image.frombuffer("RGBA", (w, h), bytes(data), "raw", "BGRA", bpr, 1)
    return img.convert("RGB")


def _wait(fn, timeout: float = 5.0):
    """Call an ObjC API that takes a completion handler; block for its result."""
    done = threading.Event()
    box: dict = {}

    def handler(*args):
        box["args"] = args
        done.set()

    fn(handler)
    if not done.wait(timeout):
        raise CaptureError("ScreenCaptureKit timed out")
    return box["args"]


class SCKBackend:
    name = "screencapturekit"

    def __init__(self, exclude_bundle_ids: list[str] | None = None, shows_cursor: bool = True):
        import ScreenCaptureKit  # noqa: F401  (import check)

        self.exclude = set(exclude_bundle_ids or [])
        self.shows_cursor = shows_cursor
        self._filter = None
        self._filter_display: int | None = None
        self._filter_at = 0.0

    def _content(self):
        import ScreenCaptureKit as SCK

        content, error = _wait(
            lambda h: (
                SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                    False, True, h
                )
            )
        )
        if content is None:
            raise CaptureError(f"no shareable content (Screen Recording permission?): {error}")
        return content

    def _get_filter(self, display: DisplayGeometry):
        import ScreenCaptureKit as SCK

        now = time.monotonic()
        if self._filter is not None and self._filter_display == display.display_id and now - self._filter_at < 5.0:
            return self._filter
        content = self._content()
        sc_display = next((d for d in content.displays() if int(d.displayID()) == display.display_id), None)
        if sc_display is None:
            raise CaptureError(f"display {display.display_id} not shareable")
        apps = [a for a in content.applications() if a.bundleIdentifier() in self.exclude]
        self._filter = SCK.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(
            sc_display, apps, []
        )
        self._filter_display = display.display_id
        self._filter_at = now
        return self._filter

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        import ScreenCaptureKit as SCK

        filt = self._get_filter(display)
        w, h = fit_size(int(display.width_pt * display.scale), int(display.height_pt * display.scale), max_edge)
        cfg = SCK.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(w)
        cfg.setHeight_(h)
        cfg.setShowsCursor_(self.shows_cursor)
        cfg.setScalesToFit_(True)
        image, error = _wait(
            lambda hnd: SCK.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(filt, cfg, hnd)
        )
        if image is None:
            raise CaptureError(f"capture failed: {error}")
        return _cgimage_to_pil(image)


class MSSBackend:
    name = "mss"

    def __init__(self) -> None:
        import mss

        # mss objects are thread-affine on Windows (capture runs on the
        # Capturer thread), so create one per grab instead of sharing it.
        self._mss = mss.MSS

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        region = {
            "left": int(display.x),
            "top": int(display.y),
            "width": int(display.width_pt),
            "height": int(display.height_pt),
        }
        with self._mss() as sct:
            shot = sct.grab(region)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return downscale(img, max_edge)


class DXCAMBackend:
    """Windows DXGI Desktop Duplication via dxcam, with optional MSS fallback."""

    name = "dxcam"

    def __init__(self, fallback: MSSBackend | None = None) -> None:
        from .._win32 import ensure_dpi_aware

        ensure_dpi_aware()
        import dxcam

        self._dxcam = dxcam
        self._fallback = fallback
        self._lock = threading.Lock()
        self._cameras: dict[tuple[int, int | None], Any] = {}
        # Eagerly initialize the primary output so headless/RDP/locked-desktop
        # failures surface at backend creation and allow immediate MSS fallback.
        self._get_or_create_camera(0, None)

    def _create_camera(self, device_idx: int, output_idx: int | None):
        return self._dxcam.create(
            device_idx=device_idx,
            output_idx=output_idx,
            output_color="RGB",
            processor_backend="numpy",
        )

    def _get_or_create_camera(self, device_idx: int, output_idx: int | None):
        key = (device_idx, output_idx)
        cam = self._cameras.get(key)
        if cam is None or getattr(cam, "is_released", False):
            cam = self._create_camera(device_idx, output_idx)
            self._cameras[key] = cam
        return cam

    def _resolve_target(self, display: DisplayGeometry) -> tuple[int, int | None]:
        if display.is_main:
            return (0, None)
        factory_cls = getattr(self._dxcam, "DXFactory", None)
        if factory_cls is None:
            return (0, None)
        try:
            from .displays_win import _display_number

            factory = factory_cls()
            outputs_by_device = getattr(factory, "outputs", ())
            target_bounds = (
                int(round(display.x)),
                int(round(display.y)),
                int(round(display.width_pt)),
                int(round(display.height_pt)),
            )
            for dev_idx, outputs in enumerate(outputs_by_device):
                for out_idx, out in enumerate(outputs):
                    desc = getattr(out, "desc", None)
                    rect = getattr(desc, "DesktopCoordinates", None)
                    if rect is not None:
                        bounds = (
                            int(rect.left),
                            int(rect.top),
                            int(rect.right - rect.left),
                            int(rect.bottom - rect.top),
                        )
                        if bounds == target_bounds:
                            return (dev_idx, out_idx)
            for dev_idx, outputs in enumerate(outputs_by_device):
                for out_idx, out in enumerate(outputs):
                    if _display_number(getattr(out, "devicename", ""), out_idx + 1) == display.display_id:
                        return (dev_idx, out_idx)
        except Exception:
            pass
        return (0, None)

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        target = self._resolve_target(display)
        try:
            with self._lock:
                cam = self._get_or_create_camera(*target)
                frame = cam.grab(new_frame_only=False)
                if frame is None:
                    # On the first grab of a static desktop DXGI may have no cached
                    # frame yet; retry briefly before giving up.
                    for _ in range(3):
                        time.sleep(0.015)
                        frame = cam.grab(new_frame_only=False)
                        if frame is not None:
                            break
            if frame is None:
                raise CaptureError("dxcam returned no frame")
            img = frame if isinstance(frame, Image.Image) else Image.fromarray(frame, mode="RGB")
            return downscale(img, max_edge)
        except Exception as exc:
            if self._fallback is not None:
                return self._fallback.grab(display, max_edge)
            if isinstance(exc, CaptureError):
                raise
            raise CaptureError(f"dxcam capture failed: {exc}") from exc

    def close(self) -> None:
        with self._lock:
            for cam in self._cameras.values():
                try:
                    cam.release()
                except Exception:
                    pass
            self._cameras.clear()


def make_backend(prefer: str = "auto", exclude_bundle_ids: list[str] | None = None):
    errors = []
    if sys.platform == "win32":
        if exclude_bundle_ids:
            raise CaptureError("--exclude-app requires macOS. Windows captures the entire selected display.")
        if prefer in ("sck", "screencapturekit"):
            raise CaptureError("sck is macOS-only; use --capture-backend dxcam or mss on Windows")
        if prefer in ("auto", "dxcam"):
            fallback = None
            if prefer == "auto":
                try:
                    fallback = MSSBackend()
                except Exception:
                    fallback = None
            try:
                return DXCAMBackend(fallback=fallback)
            except Exception as exc:
                errors.append(f"dxcam: {exc}")
                if prefer == "dxcam":
                    raise CaptureError("; ".join(errors)) from exc
            if fallback is not None:
                return fallback
            prefer = "mss"
    elif prefer == "dxcam":
        raise CaptureError("dxcam is Windows-only; use --capture-backend auto, sck, or mss")
    if prefer in ("auto", "sck", "screencapturekit"):
        try:
            return SCKBackend(exclude_bundle_ids)
        except Exception as exc:  # pyobjc missing or macOS < 14
            errors.append(f"sck: {exc}")
    if prefer in ("auto", "mss"):
        try:
            return MSSBackend()
        except Exception as exc:
            errors.append(f"mss: {exc}")
    raise CaptureError("; ".join(errors) or f"unknown capture backend {prefer}")
