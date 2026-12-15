# Glide on Windows — Quickstart (v0.1)

Glide is a fast, pure-Python Windows desktop agent with DXGI screen capture (`dxcam` + `mss` fallback), smooth Win32 `SendInput` Drive mode, smart app launching/window focusing, and continuous voice support — no Rust, C#, or Visual Studio build tools required.

---

## 1. Install (3 Minutes)

Requires **Python 3.11+** on Windows 10/11 (check **"Add python.exe to PATH"** when installing Python):

```powershell
git clone https://github.com/tejassachdeva2710/Glide.git
cd Glide
python -m venv .venv
.\.venv\Scripts\pip install -e ".[voice]"
```

Create your private `.env` file and paste your free [Google AI Studio](https://aistudio.google.com/apikey) key into `GEMINI_API_KEY=`:

```powershell
copy .env.example .env
notepad .env
```

Verify your screen capture, input hooks, microphone, and keys:

```powershell
.\test_glide.ps1 -Mode doctor
```

> **Note:** `dxcam` (DXGI Desktop Duplication) requires an interactive desktop session. In a headless background shell, `doctor` reports `mss fallback ready`; on your normal desktop session it uses DXGI automatically.

---

## 2. One-Command Launcher (`test_glide.ps1`)

### Continuous Hands-Free Voice Mode (Recommended)

```powershell
.\test_glide.ps1 -Mode voice
```

- Uses `gemini:gemini-3.5-flash-lite` for planning + speech-to-text (`GEMINI_API_KEY`, `$0` free tier).
- Stays listening after each task finishes until you say **`"glide exit"`** / **`"glide quit"`** or press **`Esc` twice**.
- Say **`"stop"`**, **`"cancel"`**, or **`"abort"`** anytime to stop only the running task and return to listening.

### Typed Command Mode

```powershell
.\test_glide.ps1 -Mode text -Prompt "open Notepad and type hello from Glide"
```

### Offline Dry Run (`$0`, no API keys)

Verify capture + planning without clicking or sending anything:

```powershell
.\.venv\Scripts\glide run --provider fake:demo --decider local --dry-run --text "demo"
```

---

## 3. Direct CLI & `$0` Provider Options

### Option A: Google AI Studio (Free Gemini API Key)

```powershell
$env:GEMINI_API_KEY="your-ai-studio-key"
.\.venv\Scripts\glide run --provider gemini:gemini-3.5-flash-lite --decider local --live --text "Open Notepad and type hello from Glide"
```

### Option B: OpenRouter (`:free` Vision + Tools Models)

```powershell
.\.venv\Scripts\glide models --provider openrouter --vision --tools
$env:OPENROUTER_API_KEY="your-openrouter-key"
.\.venv\Scripts\glide run --provider openrouter:google/gemma-3-27b-it:free --decider local --live --text "Open Notepad and type hello from Glide"
```

*(Or pass `-Provider` directly to the launcher: `.\test_glide.ps1 -Mode voice -Provider openrouter:google/gemma-3-27b-it:free`)*

### Option C: NVIDIA NIM (`openai-compatible:` Free Tier)

```powershell
$env:GLIDE_OPENAI_COMPATIBLE_BASE_URL="https://integrate.api.nvidia.com/v1"
$env:OPENAI_COMPATIBLE_API_KEY="your-nvidia-nim-key"
.\.venv\Scripts\glide run --provider openai-compatible:meta/llama-3.2-90b-vision-instruct --decider local --live --text "Open Notepad and type hello from Glide"
```

### Option D: Local Ollama (100% Offline, `$0`)

Start [Ollama](https://ollama.com) with a vision + tool-capable model (for example `qwen2.5vl:7b`), then run:

```powershell
.\.venv\Scripts\glide run --provider ollama:qwen2.5vl:7b --decider local --live --text "Open Notepad and type hello from Glide"
```

---

## 4. Safety & Kill Switch Controls

- **Emergency stop:** Press **`Esc` twice within 1 second** (releases any held modifier keys and exits).
- **Cancel active task only (voice):** Say **`"stop"`**, **`"cancel"`**, or **`"abort"`**.
- **Human takeover:** **Move your mouse** or type while Glide is acting to pause execution cleanly (`Ctrl+C` in PowerShell also exits).
- **UIPI / Admin windows:** Standard terminals cannot inject input into elevated/Administrator windows (e.g., Task Manager or Admin PowerShell). Run PowerShell as Administrator only if you need to automate elevated apps.
