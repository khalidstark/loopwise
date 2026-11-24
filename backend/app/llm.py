"""Muse Spark client: chat completions with a strict JSON schema answer.

The API is OpenAI-shaped (https://api.meta.ai/v1). The key is read from
MODEL_API_KEY, sent in the Authorization header and never logged.
"""
from __future__ import annotations

import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Any

import httpx

BASE_URL = "https://api.meta.ai/v1"
RETRY_STATUSES = {429, 500, 502, 503, 504}
_slots = threading.Semaphore(6)
_client = httpx.Client(timeout=httpx.Timeout(120.0, connect=15.0))


def _load_env() -> None:
    path = Path(__file__).resolve().parent.parent / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


_load_env()


class LLMError(Exception):
    pass


def model() -> str:
    return os.environ.get("MUSE_MODEL", "muse-spark-1.3")


def has_key() -> bool:
    return bool(os.environ.get("MODEL_API_KEY", "").strip())


def _post(body: dict[str, Any]) -> dict[str, Any]:
    key = os.environ.get("MODEL_API_KEY", "").strip()
    if not key:
        raise LLMError("MODEL_API_KEY is not set (backend/.env)")
    last = "no attempt"
    for attempt in range(3):
        try:
            with _slots:
                response = _client.post(
                    f"{BASE_URL}/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json=body,
                )
            if response.status_code == 200:
                return response.json()
            try:
                message = response.json().get("error", {}).get("message", "")
            except Exception:
                message = response.text[:200]
            last = f"Muse API {response.status_code}: {message}"
            if response.status_code not in RETRY_STATUSES:
                raise LLMError(last)
        except httpx.HTTPError as error:
            last = f"Muse API unreachable: {type(error).__name__}"
        time.sleep(1.2 * 2**attempt + random.random())
    raise LLMError(last)


def strict(schema: Any) -> Any:
    """Make a JSON schema strict: every object closed, every property required."""
    if isinstance(schema, dict):
        out = {k: strict(v) for k, v in schema.items()}
        if out.get("type") == "object" and "properties" in out:
            out["additionalProperties"] = False
            out["required"] = list(out["properties"].keys())
        return out
    if isinstance(schema, list):
        return [strict(v) for v in schema]
    return schema


def ask_json(system: str, user: str, schema: dict[str, Any], name: str = "answer", effort: str = "low", max_tokens: int = 8000) -> dict[str, Any]:
    """One structured answer. Retries once when the answer is cut off or isn't JSON."""
    body = {
        "model": model(),
        "reasoning_effort": effort,
        "max_completion_tokens": max_tokens,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": strict(schema)}},
    }
    problem = ""
    for _ in range(2):
        data = _post(body)
        choice = (data.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content")
        if choice.get("finish_reason") == "length":
            problem = "answer was cut off"
            body["max_completion_tokens"] = int(max_tokens * 1.6)
            continue
        if not content:
            problem = "empty answer"
            continue
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            problem = "answer was not JSON"
    raise LLMError(f"Model answer unusable: {problem}")


def ask_text(system: str, user: str, effort: str = "low", max_tokens: int = 2500) -> str:
    data = _post(
        {
            "model": model(),
            "reasoning_effort": effort,
            "max_completion_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
    )
    content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content")
    if not content:
        raise LLMError("Model gave an empty answer")
    return content.strip()
