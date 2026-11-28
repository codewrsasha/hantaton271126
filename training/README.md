# Дообучение (QLoRA) локальной модели ФСТЭК № 117

Поскольку на текущем ПК отсутствует GPU (только CPU i5-12500T, 16 ГБ RAM), обучение выполняется в два шага: сборка валидированного датасета локально → быстрый QLoRA-прогон на внешней GPU (Google Colab / Kaggle T4) → экспорт `GGUF (Q4_K_M)` и импорт в вашу локальную офлайн-Ollama.

## 1. Генерация / обновление датасета (локально)
Из корня проекта `C:\HACC`:
```powershell
$env:PYTHONPATH = "C:\HACC\backend"
.\.venv\Scripts\python.exe -X utf8 -m app.build_finetune_dataset
```
Создаёт:
- `training\fstec117_train.jsonl` (90% выборки)
- `training\fstec117_val.jsonl` (10% выборки)
- `training\DATASET_REPORT.json` (статистика по задачам и подтверждение 100% валидности JSON-схем)

## 2. Обучение на GPU (Google Colab / Kaggle)
1. Откройте `training\train_fstec_qwen_qlora.ipynb` в Google Colab (среда выполнения: **T4 GPU**) или запустите на сервере с GPU:
   ```bash
   python training/train_qlora.py --train-file training/fstec117_train.jsonl --val-file training/fstec117_val.jsonl
   ```
2. Загрузите `fstec117_train.jsonl` и `fstec117_val.jsonl` в сессию и выполните ячейки по порядку (~15–25 минут на T4).
3. Скачайте экспортированный файл `*-q4_k_m.gguf` из `fstec-qwen25-3b-gguf/` на этот ПК (например, в `C:\HACC\models\fstec-qwen25-3b-q4_k_m.gguf`).

## 3. Импорт дообученной модели в локальную Ollama
```powershell
powershell -ExecutionPolicy Bypass -File .\training\import_gguf_to_ollama.ps1 -GgufPath .\models\fstec-qwen25-3b-q4_k_m.gguf -ModelName fstec-fast:latest
```
После импорта модель работает строго локально (on-premise). Для проверки качества прогоните контрольный замер:
```powershell
$env:PYTHONPATH = "C:\HACC\backend"
.\.venv\Scripts\python.exe -X utf8 -m app.eval_benchmark --live --port 8000
```
