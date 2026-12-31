"""The two OpenRouter calls yukburger makes: a question with a structured answer, and speech with word timings."""

import base64
from copy import copy
from threading import Lock
from typing import Self

import httpx
from pydantic import BaseModel, ValidationError

from yukburger.project import Word

URL = "https://openrouter.ai/api/v1"


class OpenRouterError(Exception):
    pass


class OpenRouter:
    def __init__(self, key: str, transport: httpx.BaseTransport | None = None):
        self.client = httpx.Client(
            base_url=URL,
            headers={"Authorization": f"Bearer {key}"},
            timeout=httpx.Timeout(180, connect=10),
            transport=transport,
        )
        self.prices: dict[str, float] = {}  # dollars for each character that a speech model reads
        self.cost = 0.0
        self.lock = Lock()

    def meter(self) -> Self:
        """The same connection, counting what is spent from here on."""
        meter = copy(self)
        meter.cost, meter.lock = 0.0, Lock()
        return meter

    def ask[Answer: BaseModel](
        self, model: str, system: str, content: str | list[dict], answer: type[Answer]
    ) -> Answer:
        body = self._post(
            "/chat/completions",
            {
                "model": model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": answer.__name__, "strict": True, "schema": answer.model_json_schema()},
                },
                "provider": {"require_parameters": True},
            },
        )
        # An answer in the wrong format costs as much as a good one.
        self._pay((body.get("usage") or {}).get("cost") or 0.0)
        try:
            return answer.model_validate_json(body["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError, ValidationError) as error:
            raise OpenRouterError(f"{model} did not answer in the expected format: {error}") from error

    def speak(self, model: str, voice: str, language: str, text: str) -> tuple[bytes, list[Word]]:
        """Return the MP3 and the time of every word in it."""
        price = self._price(model)
        body = self._post(
            "/audio/speech",
            {
                "model": model,
                "voice": voice,
                "input": text,
                "response_format": "mp3",
                "timestamp_granularities": ["word"],
                "provider": {"options": {"elevenlabs": {"language_code": language}}},
            },
        )
        self._pay(price * len(text))
        try:
            return base64.b64decode(body["audio"]), [Word.model_validate(word) for word in body["words"]]
        except (KeyError, TypeError, ValueError) as error:
            raise OpenRouterError(f"{model} did not return audio with word timings: {error}") from error

    def _pay(self, cost: float) -> None:
        with self.lock:
            self.cost += cost

    def _price(self, model: str) -> float:
        # The answer with the recording doesn't say what it cost, and OpenRouter only knows some seconds later.
        if model not in self.prices:
            body = self._send("GET", "/models", params={"output_modalities": "speech"})
            for one in body.get("data", []):
                self.prices[one["id"]] = float(one["pricing"]["prompt"])
        if model not in self.prices:
            raise OpenRouterError(f"OpenRouter has no speech model {model}.")
        return self.prices[model]

    def _post(self, path: str, payload: dict) -> dict:
        return self._send("POST", path, json=payload)

    def _send(self, method: str, path: str, **request) -> dict:
        try:
            response = self.client.request(method, path, **request)
        except httpx.HTTPError as error:
            raise OpenRouterError(f"Could not reach OpenRouter: {error}") from error
        try:
            body = response.json()
        except ValueError:
            body = {}
        # Errors from the model's provider can arrive with status 200.
        if response.is_error or "error" in body:
            message = (body.get("error") or {}).get("message") or "no details given"
            raise OpenRouterError(f"OpenRouter refused the request ({response.status_code}): {message}")
        return body
