param(
    [Parameter(Mandatory = $true)]
    [string]$GgufPath,
    [string]$ModelName = "fstec-fast:latest"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ResolvedGguf = (Resolve-Path $GgufPath).Path
if (-not (Test-Path $ResolvedGguf)) {
    throw "GGUF файл не найден: $GgufPath"
}

$Ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
if (-not $Ollama) {
    $Candidate = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $Candidate) { $Ollama = $Candidate }
}
if (-not $Ollama) {
    throw "Ollama не найдена."
}

$env:OLLAMA_HOST = "127.0.0.1:11434"
$ModelfilePath = Join-Path $Root "models\Modelfile.fstec-trained"

$ModelfileContent = @'
FROM "__GGUF_PATH__"

TEMPLATE """{{- if .Messages }}
{{- if or .System .Tools }}<|im_start|>system
{{- if .System }}
{{ .System }}
{{- end }}
{{- if .Tools }}

# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{{- range .Tools }}
{"type": "function", "function": {{ .Function }}}
{{- end }}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
{{- end }}<|im_end|>
{{ end }}
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 -}}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ if .Content }}{{ .Content }}
{{- else if .ToolCalls }}<tool_call>
{{ range .ToolCalls }}{"name": "{{ .Function.Name }}", "arguments": {{ .Function.Arguments }}}
{{ end }}</tool_call>
{{- end }}{{ if not $last }}<|im_end|>
{{ end }}
{{- else if eq .Role "tool" }}<|im_start|>user
<tool_response>
{{ .Content }}
</tool_response><|im_end|>
{{ end }}
{{- if and (ne .Role "assistant") $last }}<|im_start|>assistant
{{ end }}
{{- end }}
{{- else }}
{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{ if .Prompt }}<|im_start|>user
{{ .Prompt }}<|im_end|>
{{ end }}<|im_start|>assistant
{{ end }}{{ .Response }}{{ if .Response }}<|im_end|>{{ end }}"""

PARAMETER stop "<|im_end|>"
PARAMETER stop "<|endoftext|>"
PARAMETER num_thread 6
PARAMETER num_ctx 4096
PARAMETER temperature 0.0
PARAMETER top_p 0.85
PARAMETER repeat_penalty 1.08

SYSTEM """Ты дообученный локальный аудитор документации по Приказу ФСТЭК России № 117.
Возвращай строго валидный JSON по запрошенной схеме.
Если среди переданных фрагментов Д1..Д4 есть противоречие, неполное описание или незаполненные реквизиты относительно норм Н1..Н3, обязательно верни 1-2 замечания в findings. Пустой список возвращай только при полном отсутствии нарушений.
Различай категории: «противоречие», «неполное описание», «нужны подтверждения», «применимость неясна».
Указывай normative_label и evidence_label строго из переданных меток без скобок.
Запрещено писать метки Н1/Д1, номера пунктов, приказов и FSTEC117 в текстовых полях."""

MESSAGE user """{"приказ":{"Н1":"Бесконтрольная установка обновлений не допускается; необходимы проверка целостности и тестирование.","Н2":"До начала обработки информации в ГИС проводится аттестация."},"файлы":{"Д1":"Общие сведения о системе и адресе размещения.","Д2":"На серверах включена автоустановка обновлений без проверки целостности и тестирования."},"вопрос":"Разбор документа"}"""

MESSAGE assistant """{"findings":[{"category":"противоречие","normative_label":"Н1","evidence_label":"Д2","observation":"В контуре эксплуатации включена автоматическая установка обновлений без проверки целостности и тестирования.","applicability":"Требование применимо ко всем информационным системам при управлении обновлениями ПО.","minimal":"Отключить автоустановку и закрепить в [регламенте] проверку целостности и тестирование до ввода в промышленную среду.","expanded":"Описать в [регламенте] проверку подлинности обновлений, тестирование на стенде и порядок выдачи разрешения на установку.","question":"Как проверяется целостность обновлений и где фиксируется разрешение на их установку?","planned":null}]}"""
'@

$ModelfileContent = $ModelfileContent.Replace("__GGUF_PATH__", $ResolvedGguf)
[System.IO.File]::WriteAllText($ModelfilePath, $ModelfileContent, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "Создан Modelfile: $ModelfilePath" -ForegroundColor Cyan

& $Ollama create $ModelName -f $ModelfilePath
if ($LASTEXITCODE -ne 0) {
    throw "Ошибка при импорте модели в Ollama."
}

Write-Host "Модель $ModelName успешно импортирована:" -ForegroundColor Green
& $Ollama list
