param(
    [switch]$SkipWarmup
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Не найден Python venv: $Python"
}

$BundledPython = Join-Path $Root ".venv\cpython\tools\python.exe"
$PyVenvCfg = Join-Path $Root ".venv\pyvenv.cfg"
if ((Test-Path $BundledPython) -and (Test-Path $PyVenvCfg)) {
    $cfgText = Get-Content $PyVenvCfg -Raw -Encoding UTF8
    if ($cfgText -notmatch [regex]::Escape($BundledPython)) {
        $BundledTools = Split-Path -Parent $BundledPython
        $VenvDir = Join-Path $Root ".venv"
        $newCfg = @(
            "home = $BundledTools"
            "include-system-site-packages = false"
            "version = 3.12.10"
            "executable = $BundledPython"
            "command = $BundledPython -m venv $VenvDir"
        ) -join "`r`n"
        [System.IO.File]::WriteAllText($PyVenvCfg, $newCfg + "`r`n", [System.Text.UTF8Encoding]::new($false))
    }
}

$Ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
if (-not $Ollama) {
    $Candidate = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $Candidate) { $Ollama = $Candidate }
}
if (-not $Ollama) {
    throw "Не найдена Ollama. Установите Ollama и скачайте модели."
}

$env:OLLAMA_HOST = "127.0.0.1:11434"
$env:OLLAMA_NUM_PARALLEL = "1"
$env:OLLAMA_MAX_LOADED_MODELS = "3"
$env:OLLAMA_KEEP_ALIVE = "15m"
$env:OLLAMA_FLASH_ATTENTION = "1"

function Test-OllamaReady {
    try {
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2
        return $true
    } catch {
        return $false
    }
}

if (-not (Test-OllamaReady)) {
    Write-Host "Запуск локального сервера Ollama (headless)..." -ForegroundColor Cyan
    Start-Process -FilePath $Ollama -ArgumentList "serve" -WindowStyle Hidden
    $ready = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        if (Test-OllamaReady) { $ready = $true; break }
    }
    if (-not $ready) {
        throw "Сервер Ollama не ответил на http://127.0.0.1:11434"
    }
}

$tags = (Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 3).models | ForEach-Object { $_.name }
foreach ($required in @("fstec-expert:latest", "fstec-fast:latest", "qwen2.5:3b", "bge-m3:latest")) {
    if ($tags -notcontains $required) {
        Write-Warning "Модель $required не найдена в Ollama. Проверьте 'ollama list'."
    }
}

if (-not $SkipWarmup) {
    Write-Host "Запуск фонового прогрева bge-m3 и fstec-fast..." -ForegroundColor DarkCyan
    $null = Start-Job -ScriptBlock {
        try {
            $embedBody = @{ model = "bge-m3:latest"; input = "прогрев"; keep_alive = "15m" } | ConvertTo-Json
            Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/embed" -Method Post -ContentType "application/json" -Body $embedBody -TimeoutSec 60 | Out-Null
            $genBody = @{ model = "fstec-fast:latest"; prompt = ""; keep_alive = "15m" } | ConvertTo-Json
            Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/generate" -Method Post -ContentType "application/json" -Body $genBody -TimeoutSec 60 | Out-Null
        } catch {}
    }
}

$env:PYTHONPATH = Join-Path $Root "backend"
Write-Host "Запуск веб-интерфейса и API: http://127.0.0.1:8000" -ForegroundColor Green
& $Python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
