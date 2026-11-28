import json
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from threading import Lock

MODEL = "qwen3:4b-instruct"
EMBEDDING_MODEL = "qwen3-embedding:0.6b"
EMBEDDING_SIZE = 256
PORT = 11435
generation_slot = Lock()


class ModelError(Exception):
    pass


def request(path: str, *, payload: dict | None = None, timeout: int = 3) -> dict:
    try:
        with closing(HTTPConnection("127.0.0.1", PORT, timeout=timeout)) as connection:
            if payload is None:
                connection.request("GET", path)
            else:
                connection.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status == 404:
                raise ModelError("Модель Qwen3 4B Instruct не найдена в локальной Ollama.")
            if response.status != 200:
                raise ModelError("Локальная Ollama не смогла выполнить запрос.")
            body = json.loads(response.read(256 * 1024))
    except TimeoutError:
        raise
    except (OSError, HTTPException):
        raise ModelError("Не удалось подключиться к локальной Ollama. Проверьте, запущена ли она.") from None
    except ValueError:
        raise ModelError("Локальная Ollama вернула некорректный ответ.") from None
    if not isinstance(body, dict):
        raise ModelError("Локальная Ollama вернула некорректный ответ.")
    return body


def available() -> bool:
    try:
        models = request("/api/tags").get("models")
        return isinstance(models, list) and any(isinstance(item, dict) and item.get("name") == MODEL for item in models)
    except (ModelError, TimeoutError):
        return False


def embed(texts: list[str], *, timeout: int = 30) -> list[list[float]]:
    body = request("/api/embed", payload={
        "model": EMBEDDING_MODEL, "input": texts, "dimensions": EMBEDDING_SIZE,
        "truncate": False, "keep_alive": "3m", "options": {"num_ctx": 4096},
    }, timeout=timeout)
    vectors = body.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ModelError("Ollama не вернула векторы для поиска.")
    return vectors


def answer(messages: list[dict[str, str]], *, schema: dict | None = None, max_tokens: int = 500) -> str:
    body = request("/api/chat", payload={
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {"num_ctx": 4096, "num_predict": max_tokens, "temperature": 0 if schema else 0.2},
        **({"format": schema} if schema else {}),
    }, timeout=230 if schema else 120)
    message = body.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ModelError("Локальная модель вернула пустой ответ.")
    return content.strip()
