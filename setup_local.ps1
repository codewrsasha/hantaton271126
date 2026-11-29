param(
    [switch]$SkipModels,
    [switch]$SkipFrontend,
    [switch]$Start,
    [string]$ReleaseUrl = "https://github.com/codewrsasha/hantaton271126/releases/download/v1.0-models/fstec-qwen25-3b-q4_k_m.gguf"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host "=== FSTEC Inspector: локальная установка ===" -ForegroundColor Cyan

# 1. Python venv + зависимости backend
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    $SysPython = $null
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($ver in @("-3.13", "-3.12", "-3")) {
            try {
                & py $ver --version *> $null
                if ($LASTEXITCODE -eq 0) { $SysPython = @("py", $ver); break }
            } catch {}
        }
    }
    if (-not $SysPython -and (Get-Command python -ErrorAction SilentlyContinue)) {
        $SysPython = @("python")
    }
    if (-not $SysPython) {
        throw "Python 3.12/3.13 не найден. Установите Python и повторите."
    }
    Write-Host "[1/5] Создание .venv..." -ForegroundColor Yellow
    if ($SysPython.Count -eq 2) {
        & $SysPython[0] $SysPython[1] -m venv (Join-Path $Root ".venv")
    } else {
        & $SysPython[0] -m venv (Join-Path $Root ".venv")
    }
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать .venv" }
}

Write-Host "[1/5] Установка Python-зависимостей (backend\requirements.txt)..." -ForegroundColor Yellow
& $VenvPython -m pip install -r (Join-Path $Root "backend\requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Ошибка установки Python-зависимостей" }
& (Join-Path $Root "setup_ocr.ps1")

# 2. Конфигурация .env
$EnvFile = Join-Path $Root ".env"
$EnvExample = Join-Path $Root ".env.example"
if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "[2/5] Создан .env из .env.example" -ForegroundColor Green
} else {
    Write-Host "[2/5] Файл .env уже существует" -ForegroundColor DarkGray
}

# 3. Ollama + локальные модели
if (-not $SkipModels) {
    $Ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
    if (-not $Ollama) {
        $Candidate = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
        if (Test-Path $Candidate) { $Ollama = $Candidate }
    }
    if (-not $Ollama) {
        throw "Ollama не найдена. Установите Ollama (https://ollama.com/download/windows) и повторите."
    }

    $env:OLLAMA_HOST = "127.0.0.1:11434"
    $env:OLLAMA_NUM_PARALLEL = "1"
    $env:OLLAMA_MAX_LOADED_MODELS = "3"
    $env:OLLAMA_KEEP_ALIVE = "15m"
    $env:OLLAMA_FLASH_ATTENTION = "1"

    $ollamaReady = $false
    try {
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2
        $ollamaReady = $true
    } catch {}

    if (-not $ollamaReady) {
        Write-Host "[3/5] Запуск Ollama (headless)..." -ForegroundColor Yellow
        Start-Process -FilePath $Ollama -ArgumentList "serve" -WindowStyle Hidden
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Seconds 1
            try {
                $null = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2
                $ollamaReady = $true
                break
            } catch {}
        }
        if (-not $ollamaReady) { throw "Ollama не ответила на http://127.0.0.1:11434" }
    }

    foreach ($baseModel in @("qwen2.5:7b", "qwen2.5:3b", "bge-m3:latest")) {
        Write-Host "[3/5] ollama pull $baseModel..." -ForegroundColor Yellow
        & $Ollama pull $baseModel
        if ($LASTEXITCODE -ne 0) { throw "Не удалось скачать $baseModel" }
    }

    Write-Host "[3/5] Создание fstec-expert:latest из models\Modelfile.fstec-expert..." -ForegroundColor Yellow
    & $Ollama create fstec-expert:latest -f (Join-Path $Root "models\Modelfile.fstec-expert")
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать fstec-expert:latest" }

    $GgufPath = Join-Path $Root "models\fstec-qwen25-3b-q4_k_m.gguf"
    if (-not (Test-Path $GgufPath)) {
        Write-Host "[3/5] Загрузка дообученной GGUF-модели из GitHub Releases..." -ForegroundColor Yellow
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $GgufPath) | Out-Null
        $downloaded = $false
        if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
            & curl.exe -fL --retry 3 -o $GgufPath $ReleaseUrl
            if ($LASTEXITCODE -eq 0 -and (Test-Path $GgufPath) -and ((Get-Item $GgufPath).Length -gt 100MB)) {
                $downloaded = $true
            } else {
                Remove-Item $GgufPath -Force -ErrorAction SilentlyContinue
            }
        }
        if (-not $downloaded) {
            try {
                Invoke-WebRequest -Uri $ReleaseUrl -OutFile $GgufPath -UseBasicParsing
            } catch {
                Remove-Item $GgufPath -Force -ErrorAction SilentlyContinue
            }
        }
    }

    if ((Test-Path $GgufPath) -and ((Get-Item $GgufPath).Length -gt 100MB)) {
        Write-Host "[3/5] Импорт дообученной QLoRA-модели в fstec-fast:latest..." -ForegroundColor Yellow
        & powershell -ExecutionPolicy Bypass -File (Join-Path $Root "training\import_gguf_to_ollama.ps1") -GgufPath $GgufPath -ModelName "fstec-fast:latest"
        if ($LASTEXITCODE -ne 0) { throw "Не удалось импортировать GGUF в Ollama" }
    } else {
        Write-Warning "GGUF-модель не скачалась ($ReleaseUrl). Создаю резервную fstec-fast:latest на базе qwen2.5:3b..."
        & $Ollama create fstec-fast:latest -f (Join-Path $Root "models\Modelfile.fstec-fast")
        if ($LASTEXITCODE -ne 0) { throw "Не удалось создать fstec-fast:latest" }
    }
} else {
    Write-Host "[3/5] Установка моделей Ollama пропущена (-SkipModels)" -ForegroundColor DarkGray
}

# 4. Сборка frontend
if (-not $SkipFrontend) {
    $Npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
    if (-not $Npm) {
        $NodeCandidate = "C:\Program Files\nodejs\npm.cmd"
        if (Test-Path $NodeCandidate) {
            $Npm = $NodeCandidate
            $env:PATH = "C:\Program Files\nodejs;" + $env:PATH
        }
    }
    if (-not $Npm) {
        throw "Node.js / npm.cmd не найден. Установите Node.js 22+ и повторите."
    }
    Write-Host "[4/5] Установка npm-зависимостей и сборка frontend..." -ForegroundColor Yellow
    Push-Location (Join-Path $Root "frontend")
    try {
        & $Npm install
        if ($LASTEXITCODE -ne 0) { throw "npm install завершился с ошибкой" }
        & $Npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build завершился с ошибкой" }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[4/5] Сборка frontend пропущена (-SkipFrontend)" -ForegroundColor DarkGray
}

# 5. Финал
Write-Host "[5/5] Установка завершена!" -ForegroundColor Green
if ($Start) {
    & powershell -ExecutionPolicy Bypass -File (Join-Path $Root "start_local.ps1")
} else {
    Write-Host "Для запуска выполните: powershell -ExecutionPolicy Bypass -File `"$Root\start_local.ps1`"" -ForegroundColor Cyan
}
