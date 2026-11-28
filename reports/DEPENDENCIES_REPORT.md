# Зависимости и модели

Новые системные инструменты и Python-пакеты не установлены. Используются существующие FastAPI, Pydantic, uvicorn, pypdf и Python sqlite3. Версии Python-пакетов зафиксированы в backend/requirements.txt, версии фронтенда в frontend/package-lock.json.

Уже установленные локальные модели Ollama. Генерация — qwen3:4b-instruct, 4B, GGUF Q4_K_M. Основные эмбеддинги — qwen3-embedding:0.6b, 1024 измерения, GGUF Q8_0. BGE-M3 установлен и используется для сравнения. Qwen3 Embedding опубликована разработчиком под Apache-2.0. Перед переносом в закрытый контур сохраните точную версию и лицензию выбранных артефактов.

- [Structured outputs в Ollama](https://docs.ollama.com/capabilities/structured-outputs)
- [API эмбеддингов Ollama](https://docs.ollama.com/api/embed)
- [Qwen3 Embedding](https://github.com/QwenLM/Qwen3-Embedding)
- [Карточка BGE-M3](https://huggingface.co/BAAI/bge-m3)
