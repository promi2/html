"""LLM backend providers for egebot.

We support two backends:
- Gemini (Google, multimodal — can read source-text images directly)
- NVIDIA NIM (OpenAI-compatible, several text-only models — used to add
  stylistic variety alongside Gemini)

The bot picks one provider per request, either by explicit env-var setting
or by round-robin / random rotation across an allow-list of providers.

Each provider implements `generate(messages, images=None) -> str`, where
`messages` is a list of OpenAI-style `{"role": ..., "content": ...}` dicts.
"""

from __future__ import annotations

import logging
import os
import random
import time
from pathlib import Path
from typing import Iterable

from openai import OpenAI

LOG = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Model registry
# ---------------------------------------------------------------------------

# Key → (backend, model id, friendly label).
# Only providers whose endpoint and key are configured will be selectable.
REGISTRY: dict[str, tuple[str, str, str]] = {
    # Gemini (Google)
    "gemini-flash": ("gemini", "gemini-2.5-flash", "Gemini 2.5 Flash"),
    "gemini-flash-lite": (
        "gemini", "gemini-2.5-flash-lite", "Gemini 2.5 Flash Lite",
    ),
    "gemini-pro": ("gemini", "gemini-2.5-pro", "Gemini 2.5 Pro"),
    # NVIDIA-hosted (OpenAI-compatible) — verified-working on user's key.
    "llama-3.3": (
        "nvidia", "meta/llama-3.3-70b-instruct", "Llama 3.3 70B",
    ),
    "llama-4": (
        "nvidia",
        "meta/llama-4-maverick-17b-128e-instruct",
        "Llama 4 Maverick",
    ),
    "nemotron": (
        "nvidia",
        "nvidia/llama-3.3-nemotron-super-49b-v1",
        "NVIDIA Nemotron Super 49B",
    ),
    "deepseek": (
        "nvidia", "deepseek-ai/deepseek-v4-pro", "DeepSeek V4 Pro",
    ),
    "mistral": (
        "nvidia",
        "mistralai/mistral-medium-3.5-128b",
        "Mistral Medium 3.5",
    ),
    "qwen": (
        "nvidia", "qwen/qwen3-next-80b-a3b-instruct", "Qwen3-Next 80B",
    ),
    "kimi": (
        "nvidia", "moonshotai/kimi-k2.6", "Kimi K2.6",
    ),
}


# ---------------------------------------------------------------------------
# Default rotation pool — used when LLM_PROVIDERS env var is unset.
# All of these are text-only on NVIDIA + multimodal Gemini.
# ---------------------------------------------------------------------------

# NB: nemotron is registered but excluded from default rotation — in
# testing it ignored the "no markdown / no headers / Russian only" rules
# and mixed English words into the essay. Still selectable via
# `/variant N nemotron` if the user wants to try.
DEFAULT_POOL = [
    "gemini-flash",
    "llama-3.3",
    "llama-4",
    "deepseek",
    "mistral",
    "qwen",
    "kimi",
]


# ---------------------------------------------------------------------------
# Cleaning artefacts that some models leak
# ---------------------------------------------------------------------------

_LEAK_MARKERS = (
    "**Drafting",
    "**Paragraph",
    "**Word count",
    "**Revision",
    "Drafting -",
    "The search results",
    "I will use the examples",
    "Now I can proceed",
    "<think>",
    "</think>",
)


def clean_essay_text(text: str) -> str:
    """Strip drafting/thinking artefacts if the model leaks any."""
    if not text:
        return text

    # Strip <think>...</think> blocks (reasoning models).
    while "<think>" in text and "</think>" in text:
        before, _, rest = text.partition("<think>")
        _, _, after = rest.partition("</think>")
        text = (before + after).strip()

    # Some models echo extra lines from the system prompt after the standard
    # "Позиция автора:" tail line of the service block. Truncate everything
    # after that tail line.
    lines = text.splitlines()
    cut_at: int | None = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        low = stripped.lower().lstrip("*").lstrip(":").lstrip("-").lstrip()
        if low.startswith("позиция автора:") or low.startswith(
            "**позиция автора:"
        ):
            cut_at = i
    if cut_at is not None:
        # Keep up to and including the "Позиция автора:" line.
        text = "\n".join(lines[: cut_at + 1]).rstrip()

    if not any(m in text for m in _LEAK_MARKERS):
        return text.strip()

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    cleaned: list[str] = []
    keep = False
    for p in paragraphs:
        if p.startswith("**") or p.startswith("*   "):
            if keep and any(m in p for m in _LEAK_MARKERS):
                break
            continue
        if p.lower().startswith(("total:", "paragraph", "word count")):
            continue
        keep = True
        cleaned.append(p)
    out = "\n\n".join(cleaned).strip()
    return out or text.strip()


# ---------------------------------------------------------------------------
# Provider implementations
# ---------------------------------------------------------------------------

class GeminiProvider:
    """Multimodal Gemini provider via google-genai SDK."""

    def __init__(self, model_id: str):
        from google import genai
        self.model_id = model_id
        self._client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    def generate(
        self,
        system_prompt: str,
        user_text: str,
        image_paths: list[Path] | None = None,
        image_bytes_list: list[bytes] | None = None,
        use_search: bool = True,
    ) -> str:
        from google.genai import types

        parts: list = []
        # Add images first (Gemini convention).
        if image_paths:
            for p in image_paths:
                suffix = p.suffix.lower()
                mime = {
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                }.get(suffix, "image/png")
                parts.append(
                    types.Part.from_bytes(
                        data=p.read_bytes(), mime_type=mime,
                    )
                )
        if image_bytes_list:
            for img in image_bytes_list:
                parts.append(
                    types.Part.from_bytes(data=img, mime_type="image/jpeg")
                )
        parts.append(user_text)

        tools = None
        if use_search:
            try:
                tools = [types.Tool(google_search=types.GoogleSearch())]
            except Exception:
                tools = None

        kwargs = dict(
            system_instruction=system_prompt,
            temperature=0.85,
            max_output_tokens=8192,
            tools=tools,
        )
        try:
            kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_budget=512,
            )
        except Exception:
            pass

        config = types.GenerateContentConfig(**kwargs)
        resp = self._client.models.generate_content(
            model=self.model_id, contents=parts, config=config,
        )
        return clean_essay_text(resp.text or "")


class NvidiaProvider:
    """Text-only NVIDIA NIM provider (OpenAI-compatible)."""

    _client_singleton: OpenAI | None = None

    def __init__(self, model_id: str):
        self.model_id = model_id
        cls = type(self)
        if cls._client_singleton is None:
            cls._client_singleton = OpenAI(
                base_url="https://integrate.api.nvidia.com/v1",
                api_key=os.environ["NVIDIA_API_KEY"],
            )
        self._client = cls._client_singleton

    def generate(
        self,
        system_prompt: str,
        user_text: str,
        image_paths: list[Path] | None = None,
        image_bytes_list: list[bytes] | None = None,
        use_search: bool = True,
    ) -> str:
        # NVIDIA-hosted models in our pool are text-only. We ignore images
        # but require source_text in the user prompt (already injected).
        _ = image_paths, image_bytes_list, use_search
        resp = self._client.chat.completions.create(
            model=self.model_id,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
            temperature=0.85,
            top_p=0.95,
            max_tokens=4096,
        )
        text = (resp.choices[0].message.content or "").strip()
        return clean_essay_text(text)


# ---------------------------------------------------------------------------
# Provider selection
# ---------------------------------------------------------------------------

def _provider_available(key: str) -> bool:
    backend, _model, _label = REGISTRY[key]
    if backend == "gemini":
        return bool(os.environ.get("GEMINI_API_KEY"))
    if backend == "nvidia":
        return bool(os.environ.get("NVIDIA_API_KEY"))
    return False


def configured_pool() -> list[str]:
    """Return the pool of provider keys this bot may rotate through."""
    raw = os.environ.get("LLM_PROVIDERS", "").strip()
    if raw:
        items = [x.strip() for x in raw.split(",") if x.strip()]
    else:
        items = list(DEFAULT_POOL)
    # Filter to ones we have credentials for and that exist in registry.
    items = [k for k in items if k in REGISTRY and _provider_available(k)]
    if not items:
        # last-ditch fallback: any available gemini, else any registered.
        for k in ["gemini-flash", "gemini-flash-lite", "gemini-pro"]:
            if k in REGISTRY and _provider_available(k):
                return [k]
    return items


_AVAILABLE_CACHE: list[str] | None = None


def list_available() -> list[str]:
    global _AVAILABLE_CACHE
    if _AVAILABLE_CACHE is None:
        _AVAILABLE_CACHE = configured_pool()
    return list(_AVAILABLE_CACHE)


def pick_provider(
    requested: str | None = None, supports_images: bool = False,
) -> str:
    """Pick a provider key.

    If `requested` is given (and valid + available), use it.
    If `supports_images=True`, restrict to multimodal (gemini) providers.
    Otherwise, draw from the configured rotation pool randomly.
    """
    pool = list_available()
    if supports_images:
        pool = [k for k in pool if REGISTRY[k][0] == "gemini"]
        if not pool:
            raise RuntimeError(
                "No multimodal provider configured; need GEMINI_API_KEY for "
                "photo input."
            )
    if requested:
        if requested not in REGISTRY:
            raise ValueError(f"Unknown provider key: {requested!r}")
        if not _provider_available(requested):
            raise RuntimeError(
                f"Provider {requested!r} not configured (missing API key)."
            )
        if supports_images and REGISTRY[requested][0] != "gemini":
            raise RuntimeError(
                f"Provider {requested!r} does not support image input."
            )
        return requested
    if not pool:
        raise RuntimeError(
            "No LLM providers available — set GEMINI_API_KEY and/or "
            "NVIDIA_API_KEY in .env."
        )
    return random.choice(pool)


def make_provider(key: str):
    backend, model_id, _label = REGISTRY[key]
    if backend == "gemini":
        return GeminiProvider(model_id)
    if backend == "nvidia":
        return NvidiaProvider(model_id)
    raise ValueError(f"Unknown backend: {backend!r}")


def provider_label(key: str) -> str:
    return REGISTRY[key][2]
