# Install the Russian recognition weights before the web server starts.
$ErrorActionPreference = "Stop"
$name = "eslav_PP-OCRv5_rec_mobile.onnx"
$digest = "08705d6721849b1347d26187f15a5e362c431963a2a62bfff4feac578c489aab"
$directory = Join-Path $PSScriptRoot ".venv\Lib\site-packages\rapidocr\models"
$target = Join-Path $directory $name
if ((Test-Path -LiteralPath $target) -and (Get-FileHash -LiteralPath $target).Hash -eq $digest) { return }
$temporary = Join-Path $directory ([Guid]::NewGuid().ToString() + ".download")
try {
    Invoke-WebRequest -UseBasicParsing -Uri "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/$name" -OutFile $temporary
    if ((Get-FileHash -LiteralPath $temporary).Hash -ne $digest) { throw "OCR model checksum mismatch" }
    Move-Item -LiteralPath $temporary -Destination $target -Force
} finally {
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
}
