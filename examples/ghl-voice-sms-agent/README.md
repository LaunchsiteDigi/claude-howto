# GoHighLevel Voice + SMS → Claude Agent

Connect a GoHighLevel (LeadConnector) phone number to a Claude-powered agent.
When someone texts or calls the number, GHL fires a webhook; this service hands
the message to Claude, which reads the conversation context and replies back
through GHL — all unattended.

## How it works

```mermaid
flowchart LR
    A[Contact texts/calls<br/>GHL phone number] --> B[GHL Workflow<br/>inbound trigger]
    B -->|POST webhook| C[FastAPI<br/>/webhooks/ghl]
    C --> D[Claude agent loop]
    D -->|tool: get_conversation_history| E[GHL Conversations API]
    D -->|tool: get_contact| E
    D -->|tool: send_sms| E
    E -->|SMS reply| A
```

1. A contact sends an SMS to (or leaves a voicemail / call on) your GHL number.
2. A GHL **workflow** with an inbound-message trigger POSTs the message to this
   service.
3. The service verifies the shared secret, dedupes the `messageId`, and acks
   immediately (so GHL never times out), then runs the agent in the background.
4. The agent (Claude with three GHL tools) decides what to say and calls
   `send_sms` to reply into the same conversation.

Voice is handled as **text**: GHL delivers calls/voicemails to the webhook as
messages (with a transcript in `body` where available). The agent can't speak
back on the call, so for a call/voicemail it sends an SMS follow-up. Real-time
spoken conversation would need a telephony media-stream provider (Twilio Media
Streams, Vapi, Retell) in front of this service — out of scope here.

## Prerequisites

- Python 3.11+
- An Anthropic API key
- A GoHighLevel sub-account with a phone number, and either a **Private
  Integration token** (Settings → Private Integrations) or an OAuth access
  token with these scopes: `conversations/message.write`,
  `conversations.write`, `conversations.readonly`, `contacts.readonly`.

## Setup

```bash
cd examples/ghl-voice-sms-agent
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # then fill in your keys
```

Run the service:

```bash
uvicorn app.main:app --reload --port 8000
```

Expose it to GHL during development (any tunnel works):

```bash
# example with cloudflared / ngrok — gives you a public https URL
ngrok http 8000
```

## Wire up GoHighLevel

1. In your sub-account: **Automation → Workflows → Create Workflow**.
2. **Trigger:** "Customer Replied" (or "Inbound Message"). Optionally filter to
   the channels you want (SMS, Call).
3. **Action:** "Webhook". Method `POST`, URL
   `https://<your-public-url>/webhooks/ghl`.
4. Add a custom header `X-Webhook-Secret` whose value matches `WEBHOOK_SECRET`
   in your `.env` (or append `?secret=...` to the URL).
5. Publish the workflow and text your GHL number to test.

The webhook payload GHL sends includes `contactId`, `conversationId`,
`messageType`, `body`, and `direction` — the fields this service reads. See the
`InboundMessage` schema in the HighLevel docs:
`https://marketplace.gohighlevel.com/docs/`

## Test

```bash
pytest            # runs the stubbed agent-loop tests (no network)
```

Smoke-test the webhook locally without GHL:

```bash
curl -X POST http://localhost:8000/webhooks/ghl \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Secret: change-me" \
  -d '{
        "messageType": "SMS",
        "direction": "inbound",
        "contactId": "ct_123",
        "conversationId": "cv_123",
        "messageId": "m_1",
        "body": "Hi, are you open this weekend?"
      }'
```

## Files

| File | Purpose |
| --- | --- |
| `app/main.py` | FastAPI app, webhook route, dedupe, background dispatch |
| `app/agent.py` | Claude tool-use loop + GHL tool definitions |
| `app/ghl.py` | LeadConnector v2 API client (send/read/lookup) |
| `app/security.py` | Webhook shared-secret verification |
| `app/config.py` | Environment-driven settings |
| `tests/test_agent.py` | Agent-loop tests with Claude + GHL stubbed |

## Production notes

- **Dedupe store:** the in-memory `messageId` set in `main.py` should be Redis
  or a DB so it survives restarts and works across multiple instances.
- **Webhook auth:** the shared-secret check fits GHL *workflow* webhooks. If you
  register a GHL *Marketplace app* instead, verify the RSA `x-wh-signature`
  header against HighLevel's public key (see `app/security.py`).
- **Loop safety:** only `inbound` messages are processed, so the agent never
  replies to its own outbound SMS. `MAX_AGENT_STEPS` caps tool-use iterations.
- **Model choice:** defaults to `claude-opus-4-8`. For lower SMS latency, set
  `CLAUDE_MODEL=claude-haiku-4-5`.
- **Human handoff:** the system prompt tells the agent to defer to a human for
  anything sensitive. Tighten that prompt to your business rules.
