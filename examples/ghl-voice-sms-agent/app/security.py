"""Webhook authentication.

GHL *workflow* webhooks let you add a static header / query param — verify a
shared secret (constant-time). GHL *Marketplace app* webhooks are instead
RSA-signed with HighLevel's public key in the `x-wh-signature` header; if you
register the integration as a marketplace app, replace `verify_secret` with a
signature check against that public key.
"""

from __future__ import annotations

import hmac

from fastapi import Request

from .config import settings


def verify_secret(request: Request) -> bool:
    if not settings.webhook_secret:
        # No secret configured -> allow (dev only). Set WEBHOOK_SECRET in prod.
        return True
    provided = request.headers.get("X-Webhook-Secret") or request.query_params.get("secret", "")
    return hmac.compare_digest(provided, settings.webhook_secret)
