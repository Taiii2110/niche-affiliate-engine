"""Curated local JSON deal loader for Day-1 operation & manual deal drops."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from niche_engine.models import DealItem

logger = logging.getLogger(__name__)


def load_local_deals(path: Path) -> list[DealItem]:
    if not path.exists():
        logger.info("Local deals file not found at %s", path)
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return []
        return [DealItem.model_validate(item) for item in raw]
    except Exception as exc:
        logger.warning("Failed to parse local deals file %s: %s", path, exc)
        return []
