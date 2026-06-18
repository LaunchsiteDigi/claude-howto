"""Runtime configuration, loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    claude_model: str = os.getenv("CLAUDE_MODEL", "claude-opus-4-8")

    ghl_api_token: str = os.getenv("GHL_API_TOKEN", "")
    ghl_location_id: str = os.getenv("GHL_LOCATION_ID", "")
    ghl_from_number: str = os.getenv("GHL_FROM_NUMBER", "")

    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "")

    allowed_channels: list[str] = field(
        default_factory=lambda: _csv(os.getenv("ALLOWED_CHANNELS", "SMS,Call,Voicemail"))
    )
    max_agent_steps: int = int(os.getenv("MAX_AGENT_STEPS", "6"))

    def require(self) -> None:
        """Fail fast on missing critical config."""
        missing = [
            name
            for name, value in {
                "ANTHROPIC_API_KEY": self.anthropic_api_key,
                "GHL_API_TOKEN": self.ghl_api_token,
                "GHL_LOCATION_ID": self.ghl_location_id,
            }.items()
            if not value
        ]
        if missing:
            raise RuntimeError(f"Missing required environment variables: {', '.join(missing)}")


settings = Settings()
