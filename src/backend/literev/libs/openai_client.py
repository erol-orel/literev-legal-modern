"""The OpenAI client shared by the project workflow (chat and embeddings)."""

from __future__ import annotations

from typing import Any, cast

from django.conf import settings
from openai import OpenAI


class _LazyOpenAIClient:
    """Construct the OpenAI client on first use rather than at import.

    The openai SDK raises when instantiated without an API key, so building
    the client at module load broke imports — and therefore test collection —
    in environments without ``OPENAI_API_KEY`` (e.g. CI). Deferring the
    construction keeps imports side-effect free while behaving identically
    once an attribute (``chat``, ``embeddings``, …) is actually used.
    """

    __slots__ = ("_client",)

    def __init__(self) -> None:
        self._client: OpenAI | None = None

    def __getattr__(self, name: str) -> Any:
        """Delegate a public attribute to the client, built on first use.

        Parameters
        ----------
        name
            Attribute name.

        Returns
        -------
        Any
            The client's attribute.

        Raises
        ------
        AttributeError
            For a private or dunder name, without building the client.
        """
        if name.startswith("_"):
            # Only the client's public names are delegated. Probes such as
            # mock.patch's « __func__ » and « _is_coroutine » must not build
            # the client: without a key, the SDK raises.
            raise AttributeError(name)
        if self._client is None:
            self._client = OpenAI(api_key=settings.OPENAI_API_KEY)
        return getattr(self._client, name)


# Typed as OpenAI so call sites keep their exact typing; at runtime it is the
# lazy proxy above, which builds the real client on first attribute use.
openai_client: OpenAI = cast(OpenAI, _LazyOpenAIClient())
