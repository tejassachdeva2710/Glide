<h1 align="center">
  <b>Glide</b>
</h1>

<p align="center">
  <b>Talk to your computer. Glide opens apps, clicks, types, and gets things done.</b>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?logo=windows" alt="Windows 10 / 11">
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 or later">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
</p>

<p align="center">
  <a href="#3-minute-windows-setup">3-Minute Setup</a> ·
  <a href="#everyday-voice-controls">Voice Controls</a> ·
  <a href="WINDOWS_QUICKSTART.md">Windows Quickstart</a> ·
  <a href="#use-any-ai-model">Supported Models</a> ·
  <a href="#safety-first">Safety</a>
</p>

---

**Glide** is a fast, open-source voice and screen desktop agent for **Windows 10/11** and **macOS**. Speak naturally — *"Open Spotify"*, *"Search Chrome for flight deals"*, *"Open Notepad and summarize my notes"* — and Glide watches your screen in real time, plans each step with any AI model you choose, launches or focuses the right app, and smoothly drives your mouse and keyboard while keeping you in full control.

* No paid subscription required — works with **free Google Gemini API keys** (`$0`) or **100% offline local Ollama models**.
* Pure-Python Windows setup — **no Rust, C#, Xcode, or Visual Studio build tools needed**.

---

## 3-Minute Windows Setup

Anyone can set up Glide in four simple steps:

### 1. Install Python (one-time)
1. Download **Python 3.11 or newer** from [python.org/downloads](https://www.python.org/downloads/) (or run `winget install Python.Python.3.12` in PowerShell).
2. During installation, make sure to check **"Add python.exe to PATH"**.

### 2. Download & Install Glide
Open **PowerShell** and paste these lines:

```powershell
git clone https://github.com/tejassachdeva2710/Glide.git
cd Glide
python -m venv .venv
.\.venv\Scripts\pip install -e ".[voice]"
```

### 3. Add a Free AI Key (`$0` via Google AI Studio)
1. Go to **[aistudio.google.com/apikey](https://aistudio.google.com/apikey)** and click **Create API key**.
2. Create your local `.env` file (stays private on your PC — never uploaded anywhere):
   ```powershell
   copy .env.example .env
   notepad .env
   ```
3. Paste your key after `GEMINI_API_KEY=` and save the file (`Ctrl+S`), then close Notepad.

### 4. Start Glide!
Check that your screen capture, microphone, and key are ready:

```powershell
.\test_glide.ps1 -Mode doctor
```

Start **continuous hands-free voice mode** (stay talking across multiple tasks):

```powershell
.\test_glide.ps1 -Mode voice
```

Or run a single command by typing instead of speaking:

```powershell
.\test_glide.ps1 -Mode text -Prompt "open Notepad and type hello from Glide"
```

> **Want to test with `$0` and no API key at all?** Run an offline dry-run simulation on your screen:
> ```powershell
> .\.venv\Scripts\glide run --provider fake:demo --decider local --dry-run --text "demo"
> ```

---

## Everyday Voice Controls

Once `.\test_glide.ps1 -Mode voice` is running, just speak normally whenever you see `[ready] listening for next voice command`:

| What you say or press | What happens |
|---|---|
| *"Open Spotify"* / *"Open Chrome and check..."* | Launches or focuses the app (Desktop, Start Menu, & Microsoft Store) and acts |
| Say **`"stop"`**, **`"cancel"`**, or **`"abort"`** | Immediately cancels **only the current task** and goes back to listening |
| Say **`"glide exit"`** or **`"glide quit"`** | Closes the continuous voice session cleanly |
| Press **`Esc` twice** within 1 second | **Instant hardware kill switch** — releases held keys and stops everything |
| **Move your mouse** or type | Pauses Glide so you take control back right away |

---

## Why Glide

- **Pure-Python Windows Engine:** Zero native compilation step. Captures displays at high speed with DXGI Desktop Duplication (`dxcam`, automatic `mss` fallback), handles high-DPI monitors accurately (Per-Monitor DPI Awareness v2), and smoothly glides the mouse via Win32 `SendInput`.
- **Smart App Launching & Window Focusing:** Saying `open "Spotify"` or `open "Notepad"` restores and focuses already-open windows first, then checks registered Windows URI schemes (`ms-settings:`, `spotify:`), PATH/Start Menu shortcuts, and Microsoft Store (`shell:AppsFolder`) apps.
- **Continuous Voice Loop (`--continuous`):** Stays ready after each completed or aborted task without re-initializing capture or microphone streams.
- **Zero-Key & Offline Ready:** Works with Google AI Studio free tier (`gemini:`), OpenRouter (`openrouter:`), local Ollama (`ollama:`), or local Whisper (`--stt whisper-local`) so voice stays on your PC.
- **Six Latency Clocks & MCP Support:** Logs observation, transport, inference, parsing, dispatch, and app response timing to local JSONL (`glide replay`), and exposes tools via `glide mcp` for Claude Code, Codex, and Cursor.

---

## How It Works

```mermaid
flowchart LR
    S[Screen Stream<br/>DXGI / MSS, DPI-aware] --> P
    V[Microphone Voice<br/>VAD + STT, abort/exit detection] --> P
    P[Planner AI Model<br/>streams 1 command per line] -->|line by line| G
    D{Safety & Decision Gate<br/>rules, risk, confirmation} --> G
    G[Executor<br/>Win32 SendInput + App Launcher] --> PC[Your PC]
    PC -->|fresh frames| S
    U[You: Esc x2, voice 'stop',<br/>or move mouse] -.->|instant stop / pause| G
```

---

## Use Any AI Model

Pick any model via `--provider vendor:model` or `-Provider` in `test_glide.ps1`:

| Provider Spec | Service | Cost / Notes |
|---|---|---|
| `gemini:gemini-3.5-flash-lite` | Google AI Studio | Free tier available with `GEMINI_API_KEY` |
| `gemini-live:gemini-4-live` | Gemini Live WebSocket | Multimodal live session (`-UseLiveWs`) |
| `openrouter:<model>` | OpenRouter | Access 100+ vision/tool models (including `:free` models) |
| `ollama:<model>` | Local Ollama | `$0`, 100% private on your own GPU/CPU (e.g., `ollama:qwen2.5vl:7b`) |
| `openai:<model>` | OpenAI Responses API | Requires `OPENAI_API_KEY` |
| `anthropic:<model>` | Anthropic Messages API | Requires `ANTHROPIC_API_KEY` |
| `openai-compatible:<model>` | LM Studio / vLLM / NVIDIA NIM | Set `GLIDE_OPENAI_COMPATIBLE_BASE_URL` + `OPENAI_COMPATIBLE_API_KEY` |

See **[WINDOWS_QUICKSTART.md](WINDOWS_QUICKSTART.md)** for copy-paste examples of every `$0` provider.

---

## Command-Line Reference

```powershell
glide doctor                                  # Check screen capture, hooks, mic, and API keys
glide run --voice --continuous --live         # Hands-free continuous voice + screen session
glide run --text "..." --live                 # Execute a single typed instruction live
glide run --text "..." --dry-run              # Safe simulation: prints planned commands without clicking
glide models --provider openrouter --vision --tools  # List compatible OpenRouter models
glide bench                                   # Measure screen capture and JPEG encoding latency
glide replay                                  # Print timing breakdown of the most recent run
glide mcp                                     # Start MCP server over stdio (or --http 127.0.0.1:8766)
glide serve                                   # Start local WebSocket brain server
```

### Using Glide from Claude Code, Codex, or Cursor (MCP)

Expose Glide's screen observation, task execution, and safety-gated actions to other coding agents:

```bash
claude mcp add glide -- glide mcp
```

Or add to `.cursor/mcp.json` / `~/.codex/config.toml`:

```json
{ "mcpServers": { "glide": { "command": "glide", "args": ["mcp"] } } }
```

---

## Safety First

- **Dry-run by default:** `glide run` never clicks or types unless you pass `--live` (and confirm `"live"` or pass `--yes-live`).
- **Double-`Esc` kill switch:** Pressing `Esc` twice within 1 second stops Glide immediately and releases any held keys/mouse buttons (`--live` refuses to start without input hooks).
- **UIPI protection:** Glide proactively detects elevated (Administrator) foreground windows and warns if Windows blocks non-elevated input.
- **Dangerous action rules:** Destructive shell text (`del /f /s /q`, `format`, `Remove-Item -Recurse -Force`, `rm -rf`, etc.), credential entry, sending messages, payments, and `Shift+Delete` are gated or require explicit confirmation.
- **No telemetry, local logs only:** Timing logs remain on your machine under `runs/`. `.env` keys are loaded into process memory at startup and never written to logs.

---

## Project Architecture & Mac App

* **Windows CLI & Execution Engine:** `src/glide/` — pure-Python Windows platform layer (`_win32.py`, `act/windows.py`, `act/interrupt_win.py`, `capture/backends.py` with `dxcam` + `mss`, `audio/`).
* **macOS Companion App:** Upstream macOS Swift app in `app/` (macOS 14+, Xcode Command Line Tools). Build with `make app` on macOS. See [WINDOWS_V1_PLAN.md](WINDOWS_V1_PLAN.md) for v0.1 scope and roadmap.

---

## Contributing & Tests

Tests run offline without network access or live input injection:

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests/test_commands.py tests/test_brain.py tests/test_windows_input.py tests/test_windows_display.py tests/test_windows_hook.py tests/test_windows_policy.py tests/test_windows_doctor.py tests/test_audio_cli.py tests/test_platform.py tests/test_ci_gate.py tests/test_protocol_spec.py
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) before submitting changes.

---

## License & Attribution

Licensed under the **MIT License** — see [LICENSE](LICENSE).

Glide is a Windows-first fork derived from [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall) (MIT License).
