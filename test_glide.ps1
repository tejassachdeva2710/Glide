<#
.SYNOPSIS
    One-command Windows test launcher for Glide.
    Reads API keys from your environment or gitignored .env (loaded by glide).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("doctor", "text", "voice")]
    [string]$Mode,

    [string]$Prompt = "open Notepad and type hello from Glide",

    [string]$Provider,

    [switch]$DryRun,

    [switch]$YesLive,

    [switch]$UseLiveWs
)

$ErrorActionPreference = "Stop"

$RepoRoot = $PSScriptRoot
$GlideExe = Join-Path $RepoRoot ".venv\Scripts\glide.exe"
if (-not (Test-Path -LiteralPath $GlideExe)) {
    Write-Error "Glide executable not found at $GlideExe. Run: .\.venv\Scripts\python.exe -m pip install -e '.[dev,voice]'"
    exit 2
}

function Test-DotEnvKey {
    param([string]$KeyName)
    $val = [Environment]::GetEnvironmentVariable($KeyName)
    if ($val) { return $true }
    $envFile = Join-Path $RepoRoot ".env"
    if (-not (Test-Path -LiteralPath $envFile)) { return $false }
    foreach ($raw in Get-Content -LiteralPath $envFile) {
        $line = $raw.Trim()
        if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { continue }
        if ($line.StartsWith("export ")) { $line = $line.Substring(7).Trim() }
        $parts = $line.Split("=", 2)
        $k = $parts[0].Trim()
        $v = $parts[1].Trim().Trim('"').Trim("'")
        if ($k -eq $KeyName -and $v.Length -gt 0) {
            return $true
        }
    }
    return $false
}

Push-Location $RepoRoot
try {
    if ($Mode -eq "doctor") {
        $argv = [string[]]@("doctor")
        & $GlideExe @argv
        exit $LASTEXITCODE
    }

    $hasGemini = Test-DotEnvKey "GEMINI_API_KEY"
    $decider = "local"

    $modeFlags = [System.Collections.Generic.List[string]]::new()
    if ($DryRun) {
        $modeFlags.Add("--dry-run")
    } else {
        $modeFlags.Add("--live")
        if ($YesLive) { $modeFlags.Add("--yes-live") }
    }

    if ($Mode -eq "text") {
        $selectedProvider = if ($Provider) {
            $Provider
        } elseif ($hasGemini) {
            "gemini:gemini-3.5-flash-lite"
        } else {
            Write-Error "GEMINI_API_KEY is not set in your environment or .env. Set GEMINI_API_KEY or pass -Provider (e.g. openrouter:google/gemma-3-27b-it:free)."
            exit 2
        }

        $cmdArgs = [System.Collections.Generic.List[string]]::new()
        $cmdArgs.Add("run")
        $cmdArgs.Add("--provider")
        $cmdArgs.Add($selectedProvider)
        $cmdArgs.Add("--decider")
        $cmdArgs.Add($decider)
        $cmdArgs.Add("--text")
        $cmdArgs.Add($Prompt)
        foreach ($f in $modeFlags) { $cmdArgs.Add($f) }
        $argv = [string[]]$cmdArgs.ToArray()
        & $GlideExe @argv
        exit $LASTEXITCODE
    }

    if ($Mode -eq "voice") {
        $cmdArgs = [System.Collections.Generic.List[string]]::new()
        $cmdArgs.Add("run")
        if ($UseLiveWs) {
            if (-not $hasGemini -and -not $Provider) {
                Write-Error "GEMINI_API_KEY is required for -UseLiveWs."
                exit 2
            }
            $cmdArgs.Add("--provider")
            $cmdArgs.Add($(if ($Provider) { $Provider } else { "gemini-live:gemini-4-live" }))
            $cmdArgs.Add("--decider")
            $cmdArgs.Add($decider)
        } else {
            $selectedProvider = if ($Provider) {
                $Provider
            } elseif ($hasGemini) {
                "gemini:gemini-3.5-flash-lite"
            } else {
                Write-Error "GEMINI_API_KEY is not set in your environment or .env. Set GEMINI_API_KEY or pass -Provider."
                exit 2
            }
            $cmdArgs.Add("--provider")
            $cmdArgs.Add($selectedProvider)
            $cmdArgs.Add("--decider")
            $cmdArgs.Add($decider)
        }
        if ($hasGemini) {
            $cmdArgs.Add("--stt")
            $cmdArgs.Add("gemini:gemini-3.5-flash-lite")
        }
        $cmdArgs.Add("--voice")
        $cmdArgs.Add("--continuous")
        foreach ($f in $modeFlags) { $cmdArgs.Add($f) }
        $argv = [string[]]$cmdArgs.ToArray()
        & $GlideExe @argv
        exit $LASTEXITCODE
    }
} finally {
    Pop-Location
}
