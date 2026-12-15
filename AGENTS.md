# AGENTS.md — Glide Windows v0.1 Port Rules

## Scope (Strict v0.1 Only)
- Target **only** the pure-Python `glide` Windows v0.1 CLI (`glide doctor`, `--dry-run`, `--live` Drive mode, and `--voice`) with zero Rust, C#, or Visual Studio build steps.
- Keep the existing `glide` package (`src/glide/`), wire protocol, and macOS behavior intact.
- **Do not** add unrequested frameworks, GUIs, tray/overlay apps, Background mode (UIA), Set-of-Mark optimizations, or other v0.2 features. Do not modify `app/` or `clients/windows/`.

## Platform & DPI Rules
- **Enforce `DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2`** (`SetProcessDpiAwarenessContext(-4)` with `SetProcessDpiAwareness(2)` fallback) before any display enumeration, cursor query, screen capture, or `SendInput` coordinate mapping on Windows.
- **Isolate all macOS imports** (`Quartz`, `AppKit`, `ScreenCaptureKit`, `ApplicationServices`, `AVFoundation`, `pyobjc-*`) behind platform guards or `src/glide/platform/macos.py` so Windows never raises `ImportError` at import or CLI startup.
- Keep `pyproject.toml` exact `==` pins intact (for `scripts/ci/gate.py pins`) with `sys_platform == 'darwin'` for `pyobjc-*` and `sys_platform == 'win32'` for Windows-only packages (`dxcam`, `comtypes`, `numpy`).

## Safety & Verification
- Never remove or weaken `OUR_TAG` (`dwExtraInfo`) filtering, double-`Esc` (`KillSwitch`), human-input takeover, `Executor.release_all()`, or `WINDOWS_DENY_TEXT` / `WINDOWS_CONFIRM_COMBOS` safety rules.
- **Always run the offline `pytest` suite after edits** (`python -m pytest -p no:cacheprovider`) and never break existing passing tests.
