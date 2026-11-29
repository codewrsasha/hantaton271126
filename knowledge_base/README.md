# Локальная база знаний по приказу ФСТЭК № 117

## Корпус и источники

Рабочий корпус включает 84 записи фиксированного каталога [requirements-117-2026-05-08.json](../backend/app/modules/requirements/requirements-117-2026-05-08.json) (SHA-256: `d994cdbec765afb9eef7c804943055f79eaecdbd2b0f4ea334a817731b7b589c`).

| Материал | Источник | Использование |
| --- | --- | --- |
| Приказ ФСТЭК № 117 от 11.04.2025 | [Официальный портал](https://publication.pravo.gov.ru/document/0001202506170011) | Предоставленный JSON включён в поиск; архивный PDF в `data/knowledge_base/originals/order-117-mirror.pdf` |
| Приказ ФСТЭК № 137 от 08.05.2026 | [Официальный портал](https://publication.pravo.gov.ru/document/0001202608110006) · [Текст изменений](https://klerk.systems/docs/prikaz_137_2026-05-08/article/app_1/) | Реквизиты и переходная дата (01.03.2027 для п. 32) хранятся в [publications.json](../backend/app/modules/requirements/publications.json) |
| Методика оценки угроз от 05.02.2021 | [PDF на сайте ФЦБС Минздрава](https://cbs.minzdrav.gov.ru/rails/active_storage/blobs/redirect/eyJfcmFpbHMiOnsibWVzc2FnZSI6IkJBaHBJUT09IiwiZXhwIjpudWxsLCJwdXIiOiJibG9iX2lkIn19--d0bf86ea88f3f112a7c14e327cd606bf28fa7f3a/met_doc_2021.02.05.pdf?disposition=attachment) | Архивный оригинал в `data/knowledge_base/originals/threat-method-2021.pdf`, в нормативный поиск не включён |

Архивные и непроверенные материалы не используются в качестве доказательств несоответствия. После 1 марта 2027 года прежняя формулировка пункта 32 исключается из выдачи до загрузки проверенного обновлённого текста.

## Сборка векторного индекса

Поиск по номеру пункта, идентификатору `FSTEC117-*` и терминам (BM25) работает без модели эмбеддингов. Для семантического гибридного поиска (RRF) используется индекс `data/knowledge_base/vectors.sqlite3` (84 вектора размерности 1024, модель `bge-m3:latest`), привязанный к SHA-256 каталога.

Пересборка индекса из корня проекта (при работающей локальной Ollama на `127.0.0.1:11434`):

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -X utf8 -m app.tools.build_knowledge
.\.venv\Scripts\python.exe -X utf8 -m app.tools.build_knowledge --refresh-vectors
```

Скрипт обновляет реестры (`DOCUMENT_REGISTRY.json`, `DOCUMENT_REGISTRY.csv`), матрицу покрытия `REQUIREMENTS_COVERAGE.csv`, вспомогательные каталоги карточек, отчёты в `data/knowledge_base/` и атомарно устанавливает `data/knowledge_base/vectors.sqlite3`.

## Обучение головы ранжирования и сценарии

- `knowledge_base/synthetic_cases.jsonl` — вымышленные учебные выдержки для проверки генерации (не попадают в нормативный корпус).
- Дополнительный скрипт обучения компактного ранжировщика по [learning_queries.json](../backend/app/modules/requirements/learning_queries.json):

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -X utf8 -m app.tools.train_knowledge
```

Результаты замеров и сводка по моделям описаны в [сводном отчёте](../reports/SUMMARY.md).
