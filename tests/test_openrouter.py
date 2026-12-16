"""OpenRouter reply parsing: a cut-off reply with no text is a cut-off, not a broken reply."""

import asyncio

import pytest

from tai.inference import ChatRequest, InferenceResponseError, Message
from tai.inference.openrouter import OpenRouterChatModel


class _Provider:
    def __init__(self, data):
        self.data = data

    async def supported_parameters(self, model_id):
        return None

    async def post(self, path, payload):
        return self.data


def _complete(finish_reason):
    data = {"choices": [{"message": {"content": None, "reasoning": "Thinking..."}, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 12000, "cost": 0.01}}
    model = OpenRouterChatModel(_Provider(data), "x/model")
    return asyncio.run(model.complete(ChatRequest(messages=[Message.user("hi")], max_tokens=12000)))


def test_no_text_cut_off_at_max_tokens_is_returned_as_a_cut_off():
    resp = _complete("length")
    assert resp.content == "" and resp.finish_reason == "length"
    assert resp.usage.completion_tokens == 12000 and resp.usage.cost_usd == 0.01
    assert resp.reasoning == "Thinking..."


def test_no_text_for_another_reason_is_still_an_error():
    with pytest.raises(InferenceResponseError, match="empty completion"):
        _complete("stop")


def test_a_reasoning_cap_is_sent_instead_of_the_effort():
    model = OpenRouterChatModel(_Provider({}), "x/model")
    capped = model._payload(ChatRequest(messages=[Message.user("hi")], reasoning_effort="low", reasoning_max_tokens=8000))
    assert capped["reasoning"] == {"max_tokens": 8000}
    plain = model._payload(ChatRequest(messages=[Message.user("hi")], reasoning_effort="medium"))
    assert plain["reasoning"] == {"effort": "medium"}
