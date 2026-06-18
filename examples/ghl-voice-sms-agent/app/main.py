"""FastAPI service: GHL inbound webhook -> Claude agent -> SMS reply.

Wire a GoHighLevel workflow (trigger: "Customer Replied" / inbound message)
to POST here at /webhooks/ghl. We ack immediately and run the agent in the
background so GHL doesn't time out or retry.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import Any

from fastapi import BackgroundTasks, FastAPI, Request, Response

from .agent import Agent
from .config import settings
from .ghl import GHLClient
from .security import verify_secret

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("ghl-agent")

# Tiny in-memory dedupe of messageId. Use Redis (or a DB) in production so it
# survives restarts and works across multiple instances.
_seen: "OrderedDict[str, None]" = OrderedDict()
_SEEN_MAX = 5000


def _already_handled(message_id: str) -> bool:
    if not message_id:
        return False
    if message_id in _seen:
        return True
    _seen[message_id] = None
    if len(_seen) > _SEEN_MAX:
        _seen.popitem(last=False)
    return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.require()
    app.state.ghl = GHLClient(
        token=settings.ghl_api_token,
        location_id=settings.ghl_location_id,
        from_number=settings.ghl_from_number,
    )
    app.state.agent = Agent(app.state.ghl)
    try:
        yield
    finally:
        await app.state.ghl.aclose()


app = FastAPI(title="GHL Voice/SMS Agent", lifespan=lifespan)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhooks/ghl")
async def ghl_webhook(request: Request, background: BackgroundTasks) -> Response:
    if not verify_secret(request):
        return Response(status_code=401, content="invalid webhook secret")

    payload: dict[str, Any] = await request.json()

    # Only react to *inbound* messages (a contact reaching us). Outbound
    # messages include our own replies -> ignoring them prevents loops.
    if payload.get("direction") not in (None, "inbound"):
        return Response(status_code=200, content="ignored: not inbound")

    channel = str(payload.get("messageType", "SMS"))
    if channel not in settings.allowed_channels:
        return Response(status_code=200, content=f"ignored: channel {channel}")

    message_id = str(payload.get("messageId", ""))
    if _already_handled(message_id):
        return Response(status_code=200, content="ignored: duplicate")

    contact_id = payload.get("contactId")
    conversation_id = payload.get("conversationId")
    text = payload.get("body") or ""

    if not contact_id or not conversation_id:
        log.warning("webhook missing contactId/conversationId: %s", payload)
        return Response(status_code=200, content="ignored: incomplete payload")

    background.add_task(
        _handle,
        agent=request.app.state.agent,
        contact_id=str(contact_id),
        conversation_id=str(conversation_id),
        channel=channel,
        text=str(text),
    )
    return Response(status_code=200, content="accepted")


async def _handle(
    *, agent: Agent, contact_id: str, conversation_id: str, channel: str, text: str
) -> None:
    try:
        sent = await agent.handle_inbound(
            contact_id=contact_id,
            conversation_id=conversation_id,
            channel=channel,
            text=text,
        )
        log.info("handled %s for contact %s (replied=%s)", channel, contact_id, sent)
    except Exception:
        log.exception("agent failed for contact %s", contact_id)
