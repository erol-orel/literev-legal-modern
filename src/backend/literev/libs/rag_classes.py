"""Chat generation for the project RAG: OpenAI, or Hactar's gateway."""

from __future__ import annotations

import json
import logging

from typing import Any, cast

import requests

from django.conf import settings
from openai import OpenAI
from pydantic import BaseModel, ValidationError

from literev.libs.openai_chat import chat_request_options

logger = logging.getLogger(__name__)

HACTAR_VERIFY_SSL = settings.HACTAR_VERIFY_SSL
REQUEST_TIMEOUT_S: int = 120
# A chat reply is not streamed: the read timeout covers the whole generation
# (up to 16k tokens). A gateway that accepts the connection and never answers
# must not hold a Celery slot for good.
CHAT_TIMEOUT_S: tuple[int, int] = (30, 600)
STRUCTURED_OUTPUT_INSTRUCTION = (
    "Reply with a single JSON object that follows this JSON schema, and "
    "nothing else:\n{schema}"
)


class HactarConnectionHelper:
    def check_hactar_api_connection(
        self, base_url: str, headers: dict, verify_ssl: bool = True
    ) -> None:
        """Test the connection to Hactar API."""
        try:
            response = requests.get(
                f"{base_url}/models",
                headers=headers,
                verify=verify_ssl,
                timeout=REQUEST_TIMEOUT_S,
            )
            response.raise_for_status()
        except requests.exceptions.RequestException as e:
            raise ValueError(f"Failed to connect to Hactar API: {e}")


class ChatGenerator:
    """A question asked to a chat model about given passages."""

    default_model_name = ""
    default_api_params: dict[str, Any] = {}

    def __init__(
        self,
        *,
        api_key: str,
        prompt_template: str,
        model_name: str | None = None,
        temperature: float = 0.0,
        output_max_length: int = 500,
        system_message: str = "",
        structured_output: type[BaseModel] | None = None,
        api_params: dict[str, Any] | None = None,
    ) -> None:
        self.api_key = api_key
        self.prompt_template = prompt_template
        self.model_name = (
            self.default_model_name if model_name is None else model_name
        )
        self.temperature = temperature
        self.output_max_length = output_max_length
        self.system_message = system_message
        self.structured_output = structured_output
        self.api_params = api_params or dict(self.default_api_params)
        self.logs: dict[str, Any] = {}
        self._setup()

    def _setup(self) -> None:
        """Prepare the connection to the model."""

    def generate(self, query: str, context: list[str]) -> str | BaseModel:
        """Answer ``query`` from ``context``: text, or an instance of
        ``structured_output``."""
        raise NotImplementedError


class HactarGen(HactarConnectionHelper, ChatGenerator):
    """API endpoint generation model for text generation."""

    default_model_name = "mistral-small3.1:24b"
    api_base_url = "https://hactar.unige.ch"
    default_api_params = {
        "top_p": 1.0,
        "frequency_penalty": 0.0,
        "presence_penalty": 0.0,
    }

    def _setup(self) -> None:
        """Set up connection with initial parameters."""
        if not self.api_key:
            raise ValueError("API key for Hactar is required.")

        self.api_base_url = settings.HACTAR_BASE_URL
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        # Test connection
        self.check_hactar_api_connection(
            self.api_base_url,
            self.headers,
            verify_ssl=HACTAR_VERIFY_SSL,
        )

    def generate(self, query: str, context: list[str]) -> str | BaseModel:
        """Generate text using Ollama's API
        \nSources:
        - https://docs.openwebui.com/getting-started/api-endpoints/
        - https://github.com/ollama/ollama/blob/main/docs/api.md#generate-a-chat-completion"""
        input_text = self.prompt_template.format(
            query=query, context=" ".join(context)
        )
        api_params = (
            self.api_params if self.api_params else self.default_api_params
        )

        if self.structured_output:
            messages = []

            system_instruction = (
                "Generate a JSON object that strictly follows the provided  "
                "JSON schema. Do not include any additional text."
            )

            if self.system_message:
                system_instruction += " " + self.system_message
            messages.append({"role": "system", "content": system_instruction})
            messages.append({"role": "user", "content": input_text})

            model_params: dict[str, Any] = {
                "model": self.model_name,
                "messages": messages,
                "stream": False,
                "options": {
                    "temperature": self.temperature or 0.0,
                    "top_p": api_params.get("top_p", 1.0),
                    "frequency_penalty": api_params.get(
                        "frequency_penalty", 0.0
                    ),
                    "presence_penalty": api_params.get(
                        "presence_penalty", 0.0
                    ),
                    "num_predict": self.output_max_length or 1024,
                },
                "format": self.structured_output.model_json_schema(),
            }

            logger.info(
                "Requesting chat completion from Hactar (%d messages).",
                len(messages),
            )
            response = requests.post(
                f"{self.api_base_url}/ollama/api/chat",
                headers=self.headers,
                json=model_params,
                verify=settings.HACTAR_VERIFY_SSL,
                timeout=CHAT_TIMEOUT_S,
            )
            response.raise_for_status()
            result = response.json()

            self.logs["model_params"] = model_params
            self.logs["raw_response"] = result

            logger.info(
                "Hactar replied (%d-character message).",
                len(str(result.get("message") or "")),
            )
            generation_speed = (
                result.get("eval_count") / result.get("eval_duration") * 10**9
            )
            logger.info(f"Token per second : {generation_speed}")

            try:
                content = result["message"]["content"].strip()
                parsed_dict = json.loads(content)
                return self.structured_output(**parsed_dict)
            except (KeyError, json.JSONDecodeError) as e:
                logger.error(
                    "Failed to parse response (%s).", type(e).__name__
                )
                raise ValueError("Invalid response format from Hactar.") from e

        if self.system_message:
            messages = [
                {"role": "system", "content": self.system_message},
                {"role": "user", "content": input_text},
            ]
            model_params = {
                "model": self.model_name,
                "messages": messages,
                "stream": False,
                "options": {
                    "temperature": self.temperature or 0.0,
                    "top_p": api_params.get("top_p", 1.0),
                    "frequency_penalty": api_params.get(
                        "frequency_penalty", 0.0
                    ),
                    "presence_penalty": api_params.get(
                        "presence_penalty", 0.0
                    ),
                    "num_predict": self.output_max_length or 1024,
                },
            }
            response = requests.post(
                f"{self.api_base_url}/ollama/api/chat",
                headers=self.headers,
                json=model_params,
                verify=settings.HACTAR_VERIFY_SSL,
                timeout=CHAT_TIMEOUT_S,
            )
            response.raise_for_status()
            result = response.json()
            self.logs["model_params"] = model_params
            return cast(str, result.get("message", {}).get("content", ""))

        model_params = {
            "model": self.model_name,
            "prompt": input_text,
            "max_tokens": self.output_max_length,
            "temperature": self.temperature,
            **api_params,
        }
        response = requests.post(
            f"{self.api_base_url}/ollama/api/chat",
            headers=self.headers,
            json=model_params,
            verify=settings.HACTAR_VERIFY_SSL,
            timeout=CHAT_TIMEOUT_S,
        )
        response.raise_for_status()
        result = response.json()
        self.logs["model_params"] = model_params
        return cast(str, result.get("message", {}).get("content", ""))


class OpenAIChatGen(ChatGenerator):
    """Generation over the OpenAI chat completions API, for any chat model.

    Models after gpt-4.1 reject ``max_tokens``, ``temperature`` or both: the
    model-dependent options of the request come from
    :func:`literev.libs.openai_chat.chat_request_options`
    (``CHAT_REASONING_EFFORT``, ``OPENAI_TEMPERATURE_MODEL_PREFIXES``):
    ``output_max_length`` caps the visible reply and ``temperature`` reaches
    only the models that take one. ``api_params`` are not sent: reasoning
    models reject the other sampling parameters (``top_p``, penalties).

    With ``structured_output`` the reply is asked in JSON mode, with the
    output model's JSON schema in the system message, and returned as an
    instance of that model; without, the reply's text is returned.
    """

    def _setup(self) -> None:
        """Create the OpenAI client."""
        if not self.model_name:
            raise ValueError("OpenAIChatGen needs a model name (CHAT_MODEL).")
        self.model = OpenAI(api_key=self.api_key)

    def generate(self, query: str, context: list[str]) -> str | BaseModel:
        """Answer ``query`` from ``context`` with the chat model.

        Parameters
        ----------
        query
            The question, put in ``prompt_template``.
        context
            The retrieved passages, joined into ``prompt_template``.

        Returns
        -------
        str or BaseModel
            The reply's text, or an instance of ``structured_output``.

        Raises
        ------
        ValueError
            When a structured reply does not fit ``structured_output``.
        """
        input_text = self.prompt_template.format(
            query=query, context=" ".join(context)
        )
        system = self.system_message
        if self.structured_output:
            instruction = STRUCTURED_OUTPUT_INSTRUCTION.format(
                schema=json.dumps(
                    self.structured_output.model_json_schema(),
                    ensure_ascii=False,
                )
            )
            system = f"{system}\n\n{instruction}" if system else instruction
        messages = [{"role": "user", "content": input_text}]
        if system:
            messages.insert(0, {"role": "system", "content": system})
        request: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            **chat_request_options(
                self.model_name,
                max_tokens=self.output_max_length,
                temperature=self.temperature,
            ),
        }
        if self.structured_output:
            request["response_format"] = {"type": "json_object"}

        response = self.model.chat.completions.create(**request)
        self.logs["model_params"] = {
            key: value for key, value in request.items() if key != "messages"
        }
        choice = response.choices[0]
        content = (choice.message.content or "").strip()
        if not self.structured_output:
            return content
        try:
            return self.structured_output.model_validate_json(content)
        except ValidationError as exc:
            logger.error(
                "The chat reply does not fit %s (finish reason %s, "
                "%d characters).",
                self.structured_output.__name__,
                choice.finish_reason,
                len(content),
            )
            raise ValueError(
                "The chat model's reply does not fit the expected JSON object."
            ) from exc
