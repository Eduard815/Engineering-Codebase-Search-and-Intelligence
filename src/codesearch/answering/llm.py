"""The language model behind one small interface.

The client speaks the OpenAI chat-completions protocol, which Ollama, LM Studio,
llama.cpp, vLLM and most hosted services accept, so switching models or
providers is a matter of configuration.
"""

import json
import urllib.error
import urllib.request
from typing import Any, Protocol

from codesearch.config import Settings


class LLMError(RuntimeError):
    pass


class ChatModel(Protocol):
    def complete(self, system: str, user: str) -> str:
        """The model's reply to one user message under the given instructions."""
        ...


class OpenAICompatibleChat:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str | None,
        timeout: float,
        max_tokens: int,
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._api_key = api_key
        self._timeout = timeout
        self._max_tokens = max_tokens
        # Provider-specific request fields, e.g. to switch a model's reasoning off.
        self._extra_body = extra_body or {}

    def complete(self, system: str, user: str) -> str:
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            # Answers must be reproducible: the same sources give the same answer.
            "temperature": 0,
            "max_tokens": self._max_tokens,
            "stream": False,
            **self._extra_body,
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        request = urllib.request.Request(
            self._url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                data = json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:300]
            raise LLMError(
                f"the language model at {self._url} answered {error.code}: {detail}"
            ) from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise LLMError(
                f"cannot reach the language model at {self._url} ({error}). "
                "Is it running? With the default setup: docker compose up -d ollama"
            ) from error

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise LLMError(f"unexpected reply from the language model: {data!r:.300}") from error
        if not isinstance(content, str):
            raise LLMError(f"the language model returned no text: {data!r:.300}")
        return content


def create_chat_model(settings: Settings) -> ChatModel:
    return OpenAICompatibleChat(
        settings.llm_base_url,
        settings.llm_model,
        api_key=settings.llm_api_key,
        timeout=settings.llm_timeout,
        max_tokens=settings.llm_max_tokens,
        extra_body=settings.llm_extra_body,
    )
