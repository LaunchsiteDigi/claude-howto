"""Agent loop test with the Claude API and GHL client both stubbed."""

from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

os.environ.setdefault("ANTHROPIC_API_KEY", "test")
os.environ.setdefault("GHL_API_TOKEN", "test")
os.environ.setdefault("GHL_LOCATION_ID", "loc_1")

from app.agent import Agent  # noqa: E402


def _text_block(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def _tool_block(name: str, tool_input: dict, block_id: str = "t1") -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", name=name, input=tool_input, id=block_id)


def _response(stop_reason: str, content: list) -> SimpleNamespace:
    return SimpleNamespace(stop_reason=stop_reason, content=content)


@pytest.fixture
def ghl():
    client = SimpleNamespace()
    client.send_sms = AsyncMock(return_value={"messageId": "m1", "conversationId": "c1"})
    client.get_conversation_messages = AsyncMock(
        return_value=[{"direction": "inbound", "body": "hi", "messageType": "SMS"}]
    )
    client.get_contact = AsyncMock(return_value={"firstName": "Sam", "tags": ["lead"]})
    return client


async def test_agent_sends_reply(ghl):
    agent = Agent(ghl)
    # Turn 1: model decides to send an SMS. Turn 2 would be a wrap-up (unused).
    agent._client = SimpleNamespace(
        messages=SimpleNamespace(
            create=AsyncMock(
                return_value=_response(
                    "tool_use",
                    [_tool_block("send_sms", {"message": "Hi Sam, thanks for reaching out!"})],
                )
            )
        )
    )

    sent = await agent.handle_inbound(
        contact_id="ct_1",
        conversation_id="cv_1",
        channel="SMS",
        text="Hey, are you open today?",
    )

    assert sent is True
    ghl.send_sms.assert_awaited_once()
    args = ghl.send_sms.await_args
    assert args.args[0] == "ct_1"
    assert "Sam" in args.args[1]


async def test_agent_no_reply_when_model_stops(ghl):
    agent = Agent(ghl)
    agent._client = SimpleNamespace(
        messages=SimpleNamespace(
            create=AsyncMock(return_value=_response("end_turn", [_text_block("no action")]))
        )
    )

    sent = await agent.handle_inbound(
        contact_id="ct_1", conversation_id="cv_1", channel="SMS", text="ok thanks"
    )

    assert sent is False
    ghl.send_sms.assert_not_awaited()
