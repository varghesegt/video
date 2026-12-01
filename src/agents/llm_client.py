"""Free-tier LLM & Vision router (Google AI Studio Gemini primary, Groq/OpenRouter fallback)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from src.core.config import AppSettings

T = TypeVar("T", bound=BaseModel)

JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def _extract_json(raw: str) -> str:
    m = JSON_BLOCK_RE.search(raw)
    if m:
        return m.group(1).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        return raw[start : end + 1]
    return raw.strip()


class FreeLLMRouter:
    """Routes structured JSON and Vision requests across free-tier LLM providers."""

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.gemini_key = settings.api_keys.get("GEMINI_API_KEY", "")
        self.groq_key = settings.api_keys.get("GROQ_API_KEY", "")
        self.openrouter_key = settings.api_keys.get("OPENROUTER_API_KEY", "")
        self.ollama_base_url = (
            settings.api_keys.get("OLLAMA_BASE_URL")
            or os.getenv("OLLAMA_BASE_URL", "")
            or "http://127.0.0.1:11434"
        ).rstrip("/")
        self.ollama_model = (
            settings.api_keys.get("OLLAMA_MODEL")
            or os.getenv("OLLAMA_MODEL", "")
        ).strip()
        self._ollama_probed = False
        self._ollama_models_cache: list[str] = []

    def probe_ollama_models(self, force: bool = False) -> list[str]:
        """Discover locally running Ollama models from `/api/tags` without failing."""
        if self._ollama_probed and not force:
            return list(self._ollama_models_cache)
        self._ollama_probed = True
        try:
            with httpx.Client(timeout=1.5) as client:
                resp = client.get(f"{self.ollama_base_url}/api/tags")
                resp.raise_for_status()
                models = [m.get("name", "") for m in resp.json().get("models", []) if m.get("name")]
                self._ollama_models_cache = models
                return list(models)
        except Exception:
            self._ollama_models_cache = []
            return []

    def resolve_ollama_model(self) -> str:
        """Resolve explicit or auto-discovered Ollama chat model name."""
        if self.ollama_model.lower() in ("none", "off", "disabled", "false"):
            return ""
        if self.ollama_model and self.ollama_model.lower() != "auto":
            return self.ollama_model
        models = self.probe_ollama_models()
        if not models:
            return ""
        preferred = ("llama3.1:8b", "qwen2.5:7b", "llama3.2", "mistral", "gemma2")
        for pref in preferred:
            for m in models:
                if pref in m.lower():
                    return m
        # Skip pure vision tag if a general chat model exists, otherwise use first available
        non_vision = [m for m in models if "llava" not in m.lower()]
        return non_vision[0] if non_vision else models[0]

    def resolve_ollama_vision_model(self) -> str:
        """Resolve an Ollama vision-capable model (e.g., llava) if running locally."""
        models = self.probe_ollama_models()
        for m in models:
            if any(tok in m.lower() for tok in ("llava", "llama3.2-vision", "moondream", "qwen2-vl")):
                return m
        return ""

    def active_provider_summary(self) -> dict[str, Any]:
        """Return diagnostic info about all configured and live LLM backends."""
        ollama_live = self.probe_ollama_models()
        return {
            "gemini": bool(self.gemini_key),
            "groq": bool(self.groq_key),
            "openrouter": bool(self.openrouter_key),
            "ollama_live": bool(ollama_live),
            "ollama_models": ollama_live,
            "ollama_selected": self.resolve_ollama_model(),
            "ollama_vision": self.resolve_ollama_vision_model(),
        }

    def has_any_key(self) -> bool:
        return bool(
            self.gemini_key
            or self.groq_key
            or self.openrouter_key
            or bool(self.resolve_ollama_model())
        )

    def _gemini_model_candidates(self, primary: str) -> list[str]:
        return list(
            dict.fromkeys(
                m
                for m in (
                    primary,
                    "gemini-3.8-flash",
                    "gemini-3.7-flash",
                    "gemini-3.5-flash-lite",
                    "gemini-3.1-flash-lite",
                    "gemini-3.6-flash",
                )
                if m
            )
        )

    def _build_gemini_client(self, timeout_ms: int = 18000):
        from google import genai
        from google.genai import types

        if hasattr(types, "HttpRetryOptions"):
            opts = types.HttpOptions(timeout=timeout_ms, retry_options=types.HttpRetryOptions(attempts=1))
        else:
            opts = types.HttpOptions(timeout=timeout_ms)
        return genai.Client(api_key=self.gemini_key, http_options=opts)

    def generate_text(
        self,
        prompt: str,
        system_instruction: str = "",
        image_paths: list[Path] | None = None,
        skip_gemini: bool = False,
        json_mode: bool = False,
        prior_errors: list[str] | None = None,
    ) -> str:
        errors: list[str] = list(prior_errors or [])

        if self.gemini_key and not skip_gemini:
            try:
                from google.genai import types
                from PIL import Image

                client = self._build_gemini_client(timeout_ms=35000 if image_paths else 18000)
                contents: list[Any] = [prompt]
                for img_p in image_paths or []:
                    if img_p.exists():
                        contents.append(Image.open(img_p))
                cfg_kwargs: dict[str, Any] = {
                    "system_instruction": system_instruction or None,
                    "temperature": self.settings.pipeline.llm.temperature,
                }
                if json_mode:
                    cfg_kwargs["response_mime_type"] = "application/json"
                cfg = types.GenerateContentConfig(**cfg_kwargs)
                base_model = (
                    self.settings.pipeline.llm.vision_qa_model
                    if image_paths
                    else self.settings.pipeline.llm.primary_model
                )
                for model_name in self._gemini_model_candidates(base_model):
                    try:
                        resp = client.models.generate_content(model=model_name, contents=contents, config=cfg)
                        if resp.text:
                            return resp.text
                    except Exception as exc:
                        errors.append(f"Gemini ({model_name}) error: {exc}")
                        continue
            except Exception as exc:
                errors.append(f"Gemini error: {exc}")

        if self.groq_key and not image_paths:
            try:
                with httpx.Client(timeout=60.0) as client:
                    resp = client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {self.groq_key}"},
                        json={
                            "model": self.settings.pipeline.llm.fallback_model,
                            "temperature": self.settings.pipeline.llm.temperature,
                            "messages": [
                                {"role": "system", "content": system_instruction or "Return accurate JSON."},
                                {"role": "user", "content": prompt},
                            ],
                        },
                    )
                    resp.raise_for_status()
                    return resp.json()["choices"][0]["message"]["content"]
            except Exception as exc:
                errors.append(f"Groq error: {exc}")

        if self.openrouter_key and not image_paths:
            try:
                with httpx.Client(timeout=60.0) as client:
                    resp = client.post(
                        "https://openrouter.ai/api/v1/chat/completions",
                        headers={"Authorization": f"Bearer {self.openrouter_key}"},
                        json={
                            "model": "meta-llama/llama-3.3-70b-instruct:free",
                            "temperature": self.settings.pipeline.llm.temperature,
                            "messages": [
                                {"role": "system", "content": system_instruction or "Return accurate JSON."},
                                {"role": "user", "content": prompt},
                            ],
                        },
                    )
                    resp.raise_for_status()
                    return resp.json()["choices"][0]["message"]["content"]
            except Exception as exc:
                errors.append(f"OpenRouter error: {exc}")

        resolved_ollama = self.resolve_ollama_model()
        if resolved_ollama and not image_paths:
            try:
                payload: dict[str, Any] = {
                    "model": resolved_ollama,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": system_instruction or "Return accurate JSON."},
                        {"role": "user", "content": prompt},
                    ],
                }
                if "json" in (system_instruction or "").lower() or "json" in prompt.lower():
                    payload["format"] = "json"
                with httpx.Client(timeout=120.0) as client:
                    resp = client.post(f"{self.ollama_base_url}/api/chat", json=payload)
                    resp.raise_for_status()
                    return resp.json()["message"]["content"]
            except Exception as exc:
                errors.append(f"Ollama ({resolved_ollama}) error: {exc}")

        vision_ollama = self.resolve_ollama_vision_model() if image_paths else ""
        if vision_ollama and image_paths:
            try:
                import base64
                encoded = [base64.b64encode(p.read_bytes()).decode("ascii") for p in image_paths[:4] if p.exists()]
                with httpx.Client(timeout=120.0) as client:
                    resp = client.post(
                        f"{self.ollama_base_url}/api/chat",
                        json={
                            "model": vision_ollama,
                            "stream": False,
                            "messages": [
                                {"role": "system", "content": system_instruction or "Return accurate JSON."},
                                {"role": "user", "content": prompt, "images": encoded},
                            ],
                        },
                    )
                    resp.raise_for_status()
                    return resp.json()["message"]["content"]
            except Exception as exc:
                errors.append(f"Ollama Vision ({vision_ollama}) error: {exc}")

        raise RuntimeError(
            "No free LLM API succeeded. Set GEMINI_API_KEY (or GROQ_API_KEY / OPENROUTER_API_KEY) in .env. "
            + " | ".join(errors)
        )

    def generate_structured(
        self,
        prompt: str,
        schema_cls: type[T],
        system_instruction: str = "",
        image_paths: list[Path] | None = None,
    ) -> T:
        gemini_failed_all = False
        prior_errors: list[str] = []
        if self.gemini_key:
            try:
                from google.genai import types
                from PIL import Image

                client = self._build_gemini_client(timeout_ms=35000 if image_paths else 18000)
                contents: list[Any] = [prompt]
                for img_p in image_paths or []:
                    if img_p.exists():
                        contents.append(Image.open(img_p))
                cfg = types.GenerateContentConfig(
                    system_instruction=system_instruction or None,
                    temperature=self.settings.pipeline.llm.temperature,
                    response_mime_type="application/json",
                    response_schema=schema_cls,
                )
                base_model = (
                    self.settings.pipeline.llm.vision_qa_model
                    if image_paths
                    else self.settings.pipeline.llm.primary_model
                )
                schema_rejected = False
                for model_name in self._gemini_model_candidates(base_model):
                    try:
                        resp = client.models.generate_content(model=model_name, contents=contents, config=cfg)
                        if resp.text:
                            return schema_cls.model_validate_json(resp.text)
                    except Exception as exc:
                        err_s = str(exc)
                        prior_errors.append(f"Gemini schema ({model_name}): {err_s[:180]}")
                        # Gemini rejects open dict schemas with 400 INVALID_ARGUMENT; retry immediately in JSON-text mode
                        if any(tok in err_s for tok in ("INVALID_ARGUMENT", "response_schema", "400", "additionalProperties")):
                            schema_rejected = True
                            break
                        continue
                gemini_failed_all = not schema_rejected
            except Exception as exc:
                prior_errors.append(f"Gemini schema error: {str(exc)[:180]}")

        schema_json = json.dumps(schema_cls.model_json_schema(), indent=2)
        full_prompt = (
            f"{prompt}\n\nRespond ONLY with valid JSON matching this JSON Schema:\n{schema_json}"
        )
        raw = self.generate_text(
            full_prompt,
            system_instruction=system_instruction,
            image_paths=image_paths,
            skip_gemini=gemini_failed_all,
            json_mode=True,
            prior_errors=prior_errors,
        )
        return schema_cls.model_validate_json(_extract_json(raw))
