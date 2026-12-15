# Glide — Pure-Python Windows v0.1 Port Plan

> **Goal:** Ship a fast, minimal, pure-Python Windows v0.1 CLI (`glide doctor`, `--dry-run`, `--live` Drive mode, and `--voice`) with zero Rust, C#, or Visual Studio build steps, while keeping upstream attribution (`walidboulanouar/freefall`, MIT) and macOS compatibility intact.

---

## 0. Current Baseline Audit

Glide is a Windows-first fork derived from `walidboulanouar/freefall` (MIT). Its Python brain (`src/glide/`) includes Windows scaffolding (`src/glide/_win32.py`, `src/glide/platforms.py`, `src/glide/act/windows.py`, `src/glide/act/interrupt_win.py`, `src/glide/capture/displays_win.py`, `WINDOWS_DENY_TEXT` in `src/glide/safety/gate.py`, and `sys_platform == 'darwin'` / `'win32'` markers in `pyproject.toml`), while `app/` (macOS Swift) and `clients/windows/` (Rust) are left untouched and out of scope for v0.1.

---

## 1. Exact macOS-Coupled Files & `platform/` Abstraction

### A. `src/` Files with macOS Coupling or Windows Gaps

| File | Current macOS Coupling / Windows Gap | v0.1 Action (`platform/` Abstraction) |
|---|---|---|
| `src/glide/act/quartz.py` | Uses `Quartz` (`CGEvent*`, `CGEventSource*`) and `AppKit` (`NSEvent`). Also hosts `DryRunBackend`, forcing `act/backend.py` and `server/dispatch.py` to import `.quartz`. | Move `DryRunBackend` into a neutral module (or `act/backend.py`); move macOS live input into `platform/macos.py` (`QuartzBackend` adapter). |
| `src/glide/act/backend.py` | Inline `sys.platform == "win32"` branch importing `.windows` vs `.quartz`. | Delegate live backend creation to `platform.get_backend()`. |
| `src/glide/act/windows.py` | Implements `SendInput` (`MOUSEEVENTF_ABSOLUTE \| MOUSEEVENTF_VIRTUALDESK`, `KEYEVENTF_UNICODE`, `OUR_TAG`), but lacks a **proactive UIPI foreground-window elevation check** (only fails after `SendInput` returns 0). | Wrap/expose via `platform/windows.py`; add pre-dispatch / doctor UIPI foreground-window elevation check. |
| `src/glide/act/ax.py` | Hardcoded `ApplicationServices` (`AXUIElementCreateSystemWide`, `AXUIElementCopyElementAtPosition`, `AXUIElementPerformAction`, `AXIsProcessTrusted`). | Isolate behind `platform/macos.py`; return empty/`None` on Windows in v0.1 (`ax_chain=None`). |
| `src/glide/act/interrupt.py` & `interrupt_win.py` | `interrupt.py` contains inline `CGEventTapCreate` / `CFRunLoop` macOS logic alongside `sys.platform == "win32"` dispatch to `interrupt_win.py`. | Route hook lifecycle (`start`/`stop`) through `platform/macos.py` vs `platform/windows.py` while keeping `UserInputMonitor.handle` shared. |
| `src/glide/act/keys.py` & `act/events.py` | Canonical `KEY_CODES` are macOS Quartz keycodes (`ESC=53`); `normalize_key` has a `sys.platform == "win32"` special case for `delete -> forwarddelete`; `TYPE_CHUNK = 20` is sized for `CGEventKeyboardSetUnicodeString`. | Keep canonical key names platform-neutral; keep Quartz keycode table isolated from Windows execution (`VK_NAMES`). |
| `src/glide/capture/backends.py` | Implements `SCKBackend` (`ScreenCaptureKit` + `Quartz`) and `MSSBackend` (`mss`), defaulting to `mss` on Windows. **No DXGI (`dxcam`) backend yet.** | Move `SCKBackend` into `platform/macos.py`; add `DXCAMBackend` (`dxcam`, DXGI Desktop Duplication) as primary Windows backend with `MSSBackend` fallback. |
| `src/glide/capture/displays.py` & `displays_win.py` | Inline `Quartz` (`CGGetActiveDisplayList`, `CGDisplayBounds`, `CGEventGetLocation`) vs `displays_win.py`. | Route `list_displays()` and `cursor_position()` through `platform/macos.py` vs `platform/windows.py`. |
| `src/glide/cli.py` | Contains `_perm_checks_macos()` (`Quartz`, `AVFoundation`), `app_selection()` (`/usr/bin/defaults`, `/usr/bin/security` macOS Keychain), `cmd_bench` (`bench live` macOS-only), `exit_with_app()` (`SIGTERM`), `--capture-backend` choices `["auto", "sck", "mss"]` (no `dxcam`), and `"this Mac"` copy in `voice_check`/`serve_notes`/`--stt`. | Delegate permission/health checks and app-selection checks to `platform/`; add `dxcam` to `--capture-backend`; probe PortAudio mic & DXGI/hooks in Windows `doctor`; replace `"this Mac"` with `"this PC"` / platform name. |
| `src/glide/brain/prompt.py` & `brain/loop.py` | `_WINDOWS_SHORTCUTS` and `GLOBAL_COMBOS["windows"]` exist, but `OPEN_COMMAND_LINE` still hardcodes `open "Safari"` and `press cmd+v`, and `GUIDE_PROMPT` defaults to `"Mac"` before `.replace(...)`. | Ensure all Windows prompt variants (`system_prompt`, `build_context`, `OPEN_COMMAND_LINE`) use `ctrl+` and Windows-appropriate examples. |
| `src/glide/providers/chatgpt.py` | Assumes POSIX `os.getuid()`, `_TRUSTED_GIDS = {0, 80}`, `/usr/bin`, `/opt/homebrew/bin`, `codex` binary name, `os.kill(pid, 15)`, and `"user's Mac"` / `"press cmd+t"` in `TOOL_DESCRIPTION`. Fails closed on Windows via `ownership_issue()`. | Keep fail-closed guard on Windows in v0.1 (full NTFS ACL verification deferred to v0.2); clean up Windows wording if needed. |
| `src/glide/providers/fake.py` | `DEFAULT_SCRIPT` hardcodes `open "Safari"`. | Keep `fake:demo` neutral (`DEMO_SCRIPT` has no macOS app name); optionally make `DEFAULT_SCRIPT` platform-aware. |
| `src/glide/bench_live.py` | Uses macOS `say`, `afconvert`, `pkill`, `open -g -n`, and `app/build/FixtureApp.app`. | Keep `bench live` macOS-only in v0.1 (`cli.py` already rejects it on `win32`). |
| `src/glide/audio/stt.py` & `server/session.py` | User-facing error/log messages hardcode `"this Mac"` (`loopback_url`, `probe_local`, `memory_hint`, `voice_stays_local`). | Replace with OS-neutral wording (`"this computer"` / `"this machine"`). |
| `src/glide/telemetry.py`, `tasks/__init__.py`, `update.py` | Pass POSIX modes (`0o700`, `0o600`) that are no-ops on Windows NTFS. | No runtime blocker; keep intact. |

### B. `app/` (Swift macOS App) & `pyproject.toml` & `tests/`

- **`app/`**: Entirely macOS Swift 6 / AppKit / SwiftUI (`Package.swift` links `ScreenCaptureKit`, `AVFoundation`, `ApplicationServices`, `AppKit`, `Carbon`, `CoreAudio`, `AudioToolbox`, `ServiceManagement`, `Security`; `FreefallApp/AppState.swift`, `FreefallClient/Capture.swift`, `EventPoster.swift`, `InputTap.swift`, `AX.swift`, `KeychainWrite.swift`, etc.). **Not used on Windows**—v0.1 targets the pure-Python `glide` CLI only.
- **`pyproject.toml`**:
  - All 9 `pyobjc-*` packages are already gated behind `; sys_platform == 'darwin'`, and `uv pip compile` resolves all 42 `.[dev,voice]` dependencies cleanly for `x86_64-pc-windows-msvc` with **zero C/Rust/VS build step**.
  - **Gap**: `dxcam` is not yet declared. Note that `scripts/ci/gate.py pins` requires every entry in `pyproject.toml` to be pinned as `name==version` (with optional `; marker`), so adding `dxcam==0.3.0; sys_platform == 'win32'` (plus exact pins for its Windows transitive deps `comtypes` and `numpy` if required by `gate.py` / `pip-audit`) keeps CI pin checks green.
- **`tests/`**:
  - `tests/conftest.py` currently skips 46 tests on `win32` via `WINDOWS_KNOWN_FAILURES` (20 in `test_chatgpt_provider.py` due to `os.getuid()`, `/tmp` hardcodes in `test_elements.py`/`test_guide.py`, POSIX `0700`/`0600` mode tests in `test_data_dir.py`/`test_safety_tasks_capture.py`, `Path.home()` ignoring `HOME` on Windows, loopback socket check in `test_instant.py`, `MAC_KEYS`/`MAC_ZOOM`, and `test_windows_control.py::test_windows_serve_and_bridge_end_to_end`).

### C. Target `src/glide/platform/` Layout

```
src/glide/platform/
├── __init__.py    # PlatformBackend protocol + get_platform() dispatch (win32 vs darwin)
├── macos.py       # Quartz/SCK/AX/AVFoundation/Keychain/defaults wrappers
└── windows.py     # Win32 DPI-v2, DXCAM+MSS capture, SendInput+UIPI, LL hooks, doctor checks
```

---

## 2. Pure-Python Windows Backend (v0.1)

1. **Screen Capture (`dxcam` + `mss` fallback)**:
   - Enforce `DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2` (`SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))`, falling back to `shcore.SetProcessDpiAwareness(2)`) before any monitor/cursor/capture call so display rects, cursor coordinates, and captured frames share physical virtual-screen pixels (`scale = 1.0`).
   - Implement `DXCAMBackend` using `dxcam` (DXGI Desktop Duplication) as the default Windows backend (`--capture-backend auto|dxcam|mss`) for low-latency GPU framebuffer capture, automatically falling back to `MSSBackend` (`mss`) if DXGI initialization fails (e.g., headless RDP/VM session, secure desktop, or multi-GPU adapter mismatch).
   - Keep `ChangeGate` frame-diffing and `downscale(..., max_edge=1280)` in `Capturer`.

2. **Drive Mode Input (`SendInput` + UIPI Check)**:
   - Use `ctypes` Win32 `SendInput` (`INPUT_MOUSE` with `MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK` normalized over `SM_XVIRTUALSCREEN..SM_CYVIRTUALSCREEN` to `0..65535`; `INPUT_KEYBOARD` with `VK_NAMES` + `KEYEVENTF_EXTENDEDKEY` and `KEYEVENTF_UNICODE` UTF-16LE code units).
   - Tag every injected `MOUSEINPUT` and `KEYBDINPUT` with `dwExtraInfo = OUR_TAG` (`0x05C7D1FE`).
   - Add a **UIPI check** (`GetForegroundWindow` -> `GetWindowThreadProcessId` -> `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` -> `OpenProcessToken` -> `GetTokenInformation(TokenElevation)`): if Glide is non-elevated and the foreground target process is elevated (or `OpenProcess` returns `ERROR_ACCESS_DENIED`), surface a clear warning in `doctor` and live execution logs before/when `SendInput` is blocked.

3. **Kill Switch & Takeover**:
   - Run `WH_KEYBOARD_LL` + `WH_MOUSE_LL` listen-only hooks on a dedicated `GetMessageW` thread (`act/interrupt_win.py`).
   - Filter out agent-injected events where `dwExtraInfo == OUR_TAG`.
   - Double-`Esc` (`vkCode == 0x1B`) within `1.0 s` triggers `KillSwitch`, immediately halts command dispatch, and calls `Executor.release_all()` to release any held modifier keys (`ctrl`, `alt`, `shift`, `win`) and mouse buttons.
   - Any untagged human mouse move/click/scroll or key press triggers `brain.interrupt(...)` in `--live` Drive mode so the user takes over immediately.

4. **OS Quirks & Packaging**:
   - Ensure `cmd+` is swapped to `ctrl+` across prompts, `instant.py`, `gemini_computer_use.py`, and `live/agent.py` on Windows (and `delete` -> `forwarddelete` vs `backspace`).
   - Keep/verify PowerShell & `cmd` destructive-command rules in `safety/gate.py` (`WINDOWS_DENY_TEXT`, `WINDOWS_CONFIRM_COMBOS` for `shift+forwarddelete`).
   - Keep `pyproject.toml` isolating `pyobjc-*` behind `; sys_platform == 'darwin'` and pin `dxcam==0.3.0; sys_platform == 'win32'` (prebuilt `win_amd64` wheels, zero compiler needed) so `pip install -e ".[dev]"` and `pip install -e ".[dev,voice]"` work out of the box on Windows.

---

## 3. Explicitly Deferred to v0.2

- **Background Mode (Windows UI Automation / `IUIAutomation`)**: Element tree enumeration, `InvokePattern`/`ValuePattern` cursorless actions, and per-window capture (`--exclude-app` / Private mode).
- **Native Tray & Overlay App**: Windows system tray UI, consent dialogs, and click-through `draw` overlay (and any Rust `clients/windows/` packaging).
- **Open-Model Set-of-Mark (SoM) & Pointer Lane**: SoM visual grounding optimizations and Windows support for `dexter` pointer lane.
- **Codex CLI Windows Trust**: Native Windows NTFS ACL / Authenticode ownership checks in `providers/chatgpt.py`.

---

## 4. 3-Step Execution Plan

### Turn 1: Dependencies + `platform/` Abstraction + Passing `pytest`
- Pin `dxcam==0.3.0; sys_platform == 'win32'` (and verify `scripts/ci/gate.py pins` + clean `pip install -e ".[dev]"` on Windows).
- Create `src/glide/platform/{__init__.py,macos.py,windows.py}`: move `DryRunBackend` out of `act/quartz.py`, isolate all `Quartz`/`AppKit`/`ScreenCaptureKit`/`ApplicationServices`/`AVFoundation`/`defaults`/`security` imports into `platform/macos.py`, and wire `cli.py`, `act/backend.py`, `act/interrupt.py`, `capture/backends.py`, `capture/displays.py` through `platform/`.
- Clean up `/tmp`-only or macOS-assumed tests where appropriate and verify `pytest` passes cleanly offline on Windows.

### Turn 2: Windows Capture (`dxcam` + `mss`) + Drive Mode (`SendInput` + UIPI) + Kill Switch
- Implement `DXCAMBackend` in `capture/backends.py` (with `MSSBackend` fallback, `--capture-backend dxcam|mss|auto`, DPI-v2 virtual-screen alignment, `ChangeGate` + `downscale`).
- Add proactive UIPI foreground-window elevation detection to `platform/windows.py` / `act/windows.py` and verify `OUR_TAG` filtering, double-`Esc` kill switch, `Executor.release_all()`, and human mouse takeover.
- Add unit tests for `DXCAMBackend` (mocked) and UIPI detection, and verify `glide run --dry-run` and `--live` Drive mode.

### Turn 3: Windows Voice + `doctor` + End-to-End Smoke Test
- Upgrade `glide doctor` on Windows: report DPI-v2 status, `dxcam`/`mss` capture readiness, `WH_KEYBOARD_LL`/`WH_MOUSE_LL` hook install check, UIPI/admin status, PortAudio microphone enumeration (`sounddevice.query_devices()`), and Windows-accurate fix hints.
- Verify `--voice-file` (with `tests/fixtures/voice/*.wav`) and `--voice` mic streaming on Windows.
- Run final verification: full offline `pytest`, `glide doctor`, `glide run --provider fake:demo --dry-run --text "demo"`, and a `--live` Drive smoke test.
