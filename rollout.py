"""Runtime rollout switches shared by backend routes and page configuration."""

from __future__ import annotations

import os


TRUE_VALUES = {"1", "true", "yes", "on"}


def paid_detection_enabled() -> bool:
    return os.getenv("GEO_PAID_DETECTION_ENABLED", "false").strip().lower() in TRUE_VALUES


def registration_credits() -> int:
    try:
        value = int(os.getenv("GEO_REGISTRATION_CREDITS", "0").strip())
    except (TypeError, ValueError):
        value = 0
    return min(10, max(0, value))
