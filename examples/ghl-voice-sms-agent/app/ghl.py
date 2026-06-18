"""Thin async client for the GoHighLevel / LeadConnector v2 API.

Only the endpoints this agent needs are implemented:
  - send an SMS into a conversation
  - read recent conversation history (for context)
  - look up a contact

Docs: https://marketplace.gohighlevel.com/docs/  (Conversations, Contacts)
The conversations API expects Version 2021-04-15; contacts expects 2021-07-28.
"""

from __future__ import annotations

from typing import Any

import httpx

BASE_URL = "https://services.leadconnectorhq.com"
CONVERSATIONS_VERSION = "2021-04-15"
CONTACTS_VERSION = "2021-07-28"


class GHLClient:
    def __init__(self, token: str, location_id: str, from_number: str = "") -> None:
        self._token = token
        self._location_id = location_id
        self._from_number = from_number
        self._http = httpx.AsyncClient(base_url=BASE_URL, timeout=20.0)

    async def aclose(self) -> None:
        await self._http.aclose()

    def _headers(self, version: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Version": version,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def send_sms(self, contact_id: str, message: str) -> dict[str, Any]:
        """Send an SMS reply into the contact's conversation."""
        body: dict[str, Any] = {
            "type": "SMS",
            "contactId": contact_id,
            "message": message,
        }
        if self._from_number:
            body["fromNumber"] = self._from_number

        resp = await self._http.post(
            "/conversations/messages",
            headers=self._headers(CONVERSATIONS_VERSION),
            json=body,
        )
        resp.raise_for_status()
        return resp.json()

    async def get_conversation_messages(
        self, conversation_id: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Return recent messages in a conversation, oldest first."""
        resp = await self._http.get(
            f"/conversations/{conversation_id}/messages",
            headers=self._headers(CONVERSATIONS_VERSION),
            params={"limit": limit},
        )
        resp.raise_for_status()
        data = resp.json()
        # GHL nests the list under messages.messages; tolerate either shape.
        messages = data.get("messages", data)
        if isinstance(messages, dict):
            messages = messages.get("messages", [])
        messages = list(messages)
        messages.reverse()  # API returns newest first
        return messages

    async def get_contact(self, contact_id: str) -> dict[str, Any]:
        resp = await self._http.get(
            f"/contacts/{contact_id}",
            headers=self._headers(CONTACTS_VERSION),
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("contact", data)
