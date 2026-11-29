import json
import logging
import os
from collections.abc import Iterator
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from threading import Lock

from . import config  # noqa: F401 - ensures .env is loaded before reading env vars

MODEL = "fstec-expert:latest"
REVIEW_MODEL = "fstec-fast:latest"
EMBEDDING_MODEL = "bge-m3:latest"
EMBEDDING_SIZE = 1024
PORT = 11434
generation_slot = Lock()
logger = logging.getLogger("uvicorn.error")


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
                raise ModelError("Запрошенная модель или метод не найдены в локальной Ollama.")
            if response.status != 200:
                raise ModelError("Локальная Ollama не смогла выполнить запрос.")
            body = json.loads(response.read(1024 * 1024))
    except TimeoutError:
        raise
    except (OSError, HTTPException):
        raise ModelError("Не удалось подключиться к локальной Ollama. Проверьте, запущена ли она.") from None
    except ValueError:
        raise ModelError("Локальная Ollama вернула некорректный ответ.") from None
    if not isinstance(body, dict):
        raise ModelError("Локальная Ollama вернула некорректный ответ.")
    return body


def model() -> str:
    return (os.getenv("FSTEC_CHAT_MODEL") or "").strip() or MODEL


def review_model() -> str:
    raw = os.getenv("FSTEC_REVIEW_MODEL")
    if raw is None:
        return REVIEW_MODEL
    return raw.strip() or model()


def doc_model() -> str:
    return (os.getenv("FSTEC_DOC_MODEL") or "").strip() or model()


def embedding_model() -> str:
    return (os.getenv("FSTEC_EMBEDDING_MODEL") or "").strip() or EMBEDDING_MODEL


def num_threads() -> int:
    raw = (os.getenv("FSTEC_NUM_THREADS") or "").strip()
    if raw:
        try:
            value = int(raw)
            if 1 <= value <= 64:
                return value
        except ValueError:
            pass
    return min(6, os.cpu_count() or 4)


def has_installed_model(installed_names: set[str], target: str) -> bool:
    if target in installed_names:
        return True
    if ":" not in target:
        return f"{target}:latest" in installed_names
    if target.endswith(":latest"):
        return target[:-7] in installed_names
    return False


def available() -> bool:
    try:
        models = request("/api/tags").get("models")
        if not isinstance(models, list):
            return False
        installed = {item["name"] for item in models if isinstance(item, dict) and isinstance(item.get("name"), str)}
        return has_installed_model(installed, model())
    except (ModelError, TimeoutError):
        return False


def embed(texts: list[str], *, timeout: int = 30) -> list[list[float]]:
    body = request("/api/embed", payload={
        "model": embedding_model(), "input": texts,
        "truncate": False, "keep_alive": "15m",
    }, timeout=timeout)
    vectors = body.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ModelError("Ollama не вернула векторы для поиска.")
    return vectors


def _chat_payload(
    messages: list[dict[str, str]],
    *,
    selected: str,
    max_tokens: int,
    stream: bool,
    schema: dict | None = None,
    temperature: float | None = None,
    num_ctx: int = 4096,
) -> dict:
    resolved_temp = 0 if schema is not None else (0.2 if temperature is None else temperature)
    payload: dict = {
        "model": selected,
        "messages": messages,
        "stream": stream,
        "keep_alive": "15m",
        "options": {
            "num_ctx": num_ctx,
            "num_predict": max_tokens,
            "num_thread": num_threads(),
            "temperature": resolved_temp,
        },
    }
    if "qwen3" in selected.casefold():
        payload["think"] = False
    if schema is not None:
        payload["format"] = schema
    return payload


def answer(messages: list[dict[str, str]], *, max_tokens: int = 500, timeout: int = 120,
           schema: dict | None = None, model_name: str | None = None,
           temperature: float | None = None, num_ctx: int = 4096) -> str:
    selected = model_name or (model() if schema is None else review_model())
    payload = _chat_payload(
        messages,
        selected=selected,
        max_tokens=max_tokens,
        stream=False,
        schema=schema,
        temperature=temperature,
        num_ctx=num_ctx,
    )
    body = request("/api/chat", payload=payload, timeout=timeout)
    if schema is not None:
        logger.info(
            "Ollama review model=%s load_ns=%s input_tokens=%s input_ns=%s output_tokens=%s output_ns=%s done=%s",
            selected, body.get("load_duration"), body.get("prompt_eval_count"), body.get("prompt_eval_duration"),
            body.get("eval_count"), body.get("eval_duration"), body.get("done_reason"),
        )
    message = body.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ModelError("Локальная модель вернула пустой ответ.")
    return content.strip()


def stream_answer(messages: list[dict[str, str]], *, max_tokens: int = 900, timeout: int = 180,
                  model_name: str | None = None, temperature: float | None = None,
                  num_ctx: int = 4096) -> Iterator[str]:
    selected = model_name or model()
    payload = _chat_payload(
        messages,
        selected=selected,
        max_tokens=max_tokens,
        stream=True,
        temperature=temperature,
        num_ctx=num_ctx,
    )

    emitted = False
    try:
        with closing(HTTPConnection("127.0.0.1", PORT, timeout=timeout)) as connection:
            connection.request("POST", "/api/chat", json.dumps(payload), {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status == 404:
                raise ModelError("Запрошенная модель или метод не найдены в локальной Ollama.")
            if response.status != 200:
                raise ModelError("Локальная Ollama не смогла выполнить запрос.")
            while True:
                raw_line = response.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                chunk = json.loads(line)
                if not isinstance(chunk, dict):
                    raise ModelError("Локальная Ollama вернула некорректный ответ.")
                if chunk.get("error"):
                    raise ModelError("Локальная Ollama не смогла выполнить запрос.")
                message = chunk.get("message")
                delta = message.get("content") if isinstance(message, dict) else None
                if isinstance(delta, str) and delta:
                    emitted = True
                    yield delta
                if chunk.get("done"):
                    break
    except TimeoutError:
        raise
    except (OSError, HTTPException):
        raise ModelError("Не удалось подключиться к локальной Ollama. Проверьте, запущена ли она.") from None
    except ValueError:
        raise ModelError("Локальная Ollama вернула некорректный ответ.") from None
    if not emitted:
        raise ModelError("Локальная модель вернула пустой ответ.")
