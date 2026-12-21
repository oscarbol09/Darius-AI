"""Local banter is opt-in and must not intercept provider requests."""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest

from src.darius_ai.core.ai_client import get_ai_response
from src.darius_ai.core.config_loader import cfg


@pytest.fixture
def provider() -> Iterator[MagicMock]:
    cfg.set("openai", "llm", "active_provider")
    with patch("src.darius_ai.core.ai_client.ask_openai", return_value=("OK", "OpenAI")) as ask:
        yield ask


@pytest.mark.parametrize(
    "prompt",
    [
        "What is the best Python framework?",
        "Explica la recoleccion de basura en Java",
        "Translate 'thanks' into Spanish",
        "Please explain the joke",
        "Gracias, ahora explica cómo funciona",
        "thanks" + " " * 114,
    ],
)
def test_interactive_questions_reach_provider(prompt: str, provider: MagicMock) -> None:
    _, source = get_ai_response(prompt, allow_witty_fastpath=True)
    assert source == "OpenAI"
    provider.assert_called_once_with(prompt, None, image_b64=None)


@pytest.mark.parametrize("prompt", ["thanks", 'Return JSON for {"title": "the best"}', "Resumen:\nExcelente trabajo"])
def test_internal_calls_skip_banter_by_default(prompt: str, provider: MagicMock) -> None:
    _, source = get_ai_response(prompt)
    assert source == "OpenAI"
    provider.assert_called_once_with(prompt, None, image_b64=None)


@pytest.mark.parametrize("prompt", ["Thanks!", "¡Gracias!", "Tell me a joke.", "Cuéntame un chiste, por favor."])
def test_standalone_chat_stays_local(prompt: str, provider: MagicMock) -> None:
    text, source = get_ai_response(prompt, allow_witty_fastpath=True)
    assert text
    assert source == "Darius Wit Engine"
    provider.assert_not_called()


def test_image_is_not_discarded_for_short_caption(provider: MagicMock) -> None:
    _, source = get_ai_response("Thanks!", image_b64="image", allow_witty_fastpath=True)
    assert source == "OpenAI"
    provider.assert_called_once_with("Thanks!", None, image_b64="image")
