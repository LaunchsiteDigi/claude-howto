"""The Claude agent that handles an inbound GHL message.

A manual tool-use loop (GA, predictable) gives the model three GHL tools:
  - get_conversation_history : pull more context from the thread
  - get_contact              : look up the caller/texter
  - send_sms                 : reply to the contact (the only side effect)

The loop runs until the model stops requesting tools or hits MAX_AGENT_STEPS.
"""

from __future__ import annotations

from typing import Any

from anthropic import AsyncAnthropic

from .config import settings
from .ghl import GHLClient

SYSTEM_PROMPT = """\
You are a helpful assistant answering messages for a business through its \
GoHighLevel phone line. Messages reach you by SMS or as transcripts of phone \
calls and voicemails.

Guidelines:
- Reply in plain, friendly SMS-length text. No markdown, no emoji walls.
- Use get_conversation_history when you need prior context before answering.
- Use get_contact to personalise (the contact's name, tags) when helpful.
- When you have a reply ready, call send_sms exactly once to deliver it.
- For a voicemail or missed call, send a brief SMS follow-up (you cannot speak \
back on the call).
- If a request needs a human (billing disputes, legal, anything you're unsure \
of), send a short SMS saying a team member will follow up, and stop.
- Never invent prices, availability, or policies you weren't given.
"""

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_conversation_history",
        "description": "Fetch recent messages in this conversation for context.",
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "How many recent messages to fetch (default 20).",
                }
            },
        },
    },
    {
        "name": "get_contact",
        "description": "Look up the contact's profile (name, email, tags).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "send_sms",
        "description": "Send an SMS reply to the contact. Call this once when ready.",
        "input_schema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "The SMS text to send."}
            },
            "required": ["message"],
        },
    },
]


class Agent:
    def __init__(self, ghl: GHLClient, model: str | None = None) -> None:
        self._ghl = ghl
        self._client = AsyncAnthropic(api_key=settings.anthropic_api_key)
        self._model = model or settings.claude_model

    async def handle_inbound(
        self,
        *,
        contact_id: str,
        conversation_id: str,
        channel: str,
        text: str,
    ) -> bool:
        """Run the agent for one inbound message. Returns True if a reply was sent."""
        opener = _describe_inbound(channel, text)
        messages: list[dict[str, Any]] = [{"role": "user", "content": opener}]
        sent = False

        for _ in range(settings.max_agent_steps):
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=1024,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=messages,
            )

            if response.stop_reason != "tool_use":
                break

            messages.append({"role": "assistant", "content": response.content})
            tool_results: list[dict[str, Any]] = []

            for block in response.content:
                if block.type != "tool_use":
                    continue
                result, did_send = await self._run_tool(
                    block.name, block.input, contact_id, conversation_id
                )
                sent = sent or did_send
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    }
                )

            messages.append({"role": "user", "content": tool_results})

            if sent:
                break  # reply delivered; nothing more to do

        return sent

    async def _run_tool(
        self,
        name: str,
        tool_input: dict[str, Any],
        contact_id: str,
        conversation_id: str,
    ) -> tuple[str, bool]:
        try:
            if name == "get_conversation_history":
                limit = int(tool_input.get("limit", 20))
                history = await self._ghl.get_conversation_messages(conversation_id, limit)
                return _format_history(history), False

            if name == "get_contact":
                contact = await self._ghl.get_contact(contact_id)
                return _format_contact(contact), False

            if name == "send_sms":
                message = str(tool_input.get("message", "")).strip()
                if not message:
                    return "Error: empty message, nothing sent.", False
                await self._ghl.send_sms(contact_id, message)
                return "SMS sent successfully.", True

            return f"Error: unknown tool {name}.", False
        except Exception as exc:  # surface the error back to the model
            return f"Error running {name}: {exc}", False


def _describe_inbound(channel: str, text: str) -> str:
    channel = channel.lower()
    if channel in {"call", "voicemail"}:
        kind = "voicemail" if channel == "voicemail" else "phone call"
        return (
            f"A {kind} just came in. Transcript / details:\n\n{text}\n\n"
            "Decide how to follow up and send an SMS if appropriate."
        )
    return f"New inbound SMS from the contact:\n\n{text}"


def _format_history(messages: list[dict[str, Any]]) -> str:
    if not messages:
        return "No prior messages."
    lines = []
    for m in messages:
        who = "Contact" if m.get("direction") == "inbound" else "Business"
        body = m.get("body") or f"[{m.get('messageType', 'message')}]"
        lines.append(f"{who}: {body}")
    return "\n".join(lines)


def _format_contact(contact: dict[str, Any]) -> str:
    name = contact.get("contactName") or contact.get("firstName") or "Unknown"
    parts = [f"Name: {name}"]
    if contact.get("email"):
        parts.append(f"Email: {contact['email']}")
    if contact.get("tags"):
        parts.append(f"Tags: {', '.join(contact['tags'])}")
    return " | ".join(parts)
