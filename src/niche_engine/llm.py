"""Gemini API client with Light/Smart model routing (Free Tier friendly)."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Literal, TypeVar

from pydantic import BaseModel

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class GeminiRouter:
    """Routes filtering (light tier) and writing (smart tier) with configurable thinking levels & fallback."""

    def __init__(
        self,
        api_key: str,
        light_model: str = "gemini-4-helium",
        smart_model: str = "gemini-4-helium",
        light_thinking_level: str = "HIGH",
        smart_thinking_level: str = "MEDIUM",
        fallback_models: tuple[str, ...] = ("gemini-3.5-flash", "gemini-3.5-flash-lite"),
    ) -> None:
        self.api_key = api_key.strip()
        self.light_model = light_model
        self.smart_model = smart_model
        self.light_thinking_level = light_thinking_level.strip().upper()
        self.smart_thinking_level = smart_thinking_level.strip().upper()
        self.fallback_models = fallback_models
        self.usage_stats = {"light_calls": 0, "smart_calls": 0}
        self._client = None

        if self.api_key:
            from google import genai

            self._client = genai.Client(api_key=self.api_key)

    @property
    def is_enabled(self) -> bool:
        return self._client is not None

    def _candidate_models(self, tier: Literal["light", "smart"]) -> list[tuple[str, str]]:
        primary_model = self.light_model if tier == "light" else self.smart_model
        primary_level = self.light_thinking_level if tier == "light" else self.smart_thinking_level
        entries: list[tuple[str, str]] = [(primary_model, primary_level)]
        seen = {primary_model}
        for fb in self.fallback_models:
            if fb and fb not in seen:
                seen.add(fb)
                entries.append((fb, ""))
        return entries

    def generate_structured(
        self,
        *,
        tier: Literal["light", "smart"],
        system_instruction: str,
        prompt: str,
        response_model: type[T],
        temperature: float = 0.3,
        thinking_level_override: str | None = None,
    ) -> T:
        if not self._client:
            raise RuntimeError("GEMINI_API_KEY is not configured.")

        from google.genai import types

        last_exc: Exception | None = None
        candidates = self._candidate_models(tier)
        if thinking_level_override is not None and candidates:
            candidates[0] = (candidates[0][0], thinking_level_override.strip().upper())

        for model_name, thinking_level in candidates:
            for attempt in range(2):
                try:
                    lvl_tag = f", thinking={thinking_level}" if thinking_level else ""
                    logger.info(
                        "Gemini call [%s] -> %s (attempt %d%s)",
                        tier,
                        model_name,
                        attempt + 1,
                        lvl_tag,
                    )
                    cfg_kwargs: dict = {
                        "system_instruction": system_instruction,
                        "temperature": temperature,
                        "response_mime_type": "application/json",
                        "response_schema": response_model,
                    }
                    if thinking_level:
                        cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                            thinking_level=thinking_level
                        )
                    response = self._client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    )
                    self.usage_stats[f"{tier}_calls"] += 1

                    if getattr(response, "parsed", None) is not None and isinstance(
                        response.parsed, response_model
                    ):
                        return response.parsed

                    raw_text = (response.text or "").strip()
                    return response_model.model_validate(_extract_json_object(raw_text))
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc)
                    is_transient = "503" in msg or "UNAVAILABLE" in msg or "429" in msg
                    logger.warning("Model %s failed (attempt %d): %s", model_name, attempt + 1, msg[:160])
                    if is_transient and attempt == 0:
                        time.sleep(2.0)
                        continue
                    break

        assert last_exc is not None
        raise last_exc

    def chat_reply(
        self,
        *,
        system_instruction: str,
        history: list[tuple[str, str]],
        message: str,
        temperature: float = 0.7,
    ) -> str:
        """Free-form conversational reply for the Telegram assistant with short turn history."""
        if not self._client:
            raise RuntimeError("GEMINI_API_KEY is not configured.")

        from google.genai import types

        contents: list[types.Content] = []
        for role, text in history[-16:]:
            api_role = "model" if role == "model" else "user"
            contents.append(types.Content(role=api_role, parts=[types.Part.from_text(text=text)]))
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))

        last_exc: Exception | None = None
        for model_name, _ in self._candidate_models("smart"):
            for attempt in range(2):
                try:
                    logger.info("Gemini chat -> %s (attempt %d)", model_name, attempt + 1)
                    cfg_kwargs: dict = {
                        "system_instruction": system_instruction,
                        "temperature": temperature,
                    }
                    if "helium" in model_name.lower() or "3." in model_name:
                        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                    response = self._client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    )
                    self.usage_stats["smart_calls"] += 1
                    reply = (response.text or "").strip()
                    if reply:
                        return reply
                    raise RuntimeError("Empty response from Gemini.")
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc)
                    is_transient = "503" in msg or "UNAVAILABLE" in msg or "429" in msg
                    logger.warning("Chat model %s failed (attempt %d): %s", model_name, attempt + 1, msg[:160])
                    if is_transient and attempt == 0:
                        time.sleep(2.0)
                        continue
                    break

        assert last_exc is not None
        raise last_exc


def _extract_json_object(text: str) -> dict:
    """Safely extract JSON even if wrapped in markdown fences."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))
