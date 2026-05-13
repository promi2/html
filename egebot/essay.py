"""Top-level orchestrator: pick an LLM provider, send the prompt, return the
finished essay along with the model label that produced it.

Two entry points used by the bot:

- `generate_from_variant(...)` — when we already know the variant
  (problem + author position + OCR source text + page images).
- `generate_from_photos(...)` — when the user uploaded a photo of a source
  text and we need the model to also identify problem and author position.

Both return `(essay_text, provider_label)`.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import providers as _providers  # type: ignore
import prompts as _prompts  # type: ignore

LOG = logging.getLogger(__name__)


def _retry_other_providers(
    func,
    pool: list[str],
    *args,
    max_attempts: int = 3,
    **kwargs,
):
    """Try up to `max_attempts` providers from the pool until one returns.

    On every error we log + fall back to another provider that isn't the
    one we just failed on. The first successful result wins.
    """
    last_exc: Exception | None = None
    tried: list[str] = []
    pool_copy = list(pool)
    for attempt in range(max_attempts):
        if not pool_copy:
            break
        # Prefer providers we haven't tried yet.
        choices = [k for k in pool_copy if k not in tried] or pool_copy
        key = _providers.pick_provider() if not tried else None
        if key is None or key in tried:
            import random
            key = random.choice(choices)
        tried.append(key)
        try:
            t0 = time.time()
            essay = func(key, *args, **kwargs)
            LOG.info(
                "essay produced by %s in %.1fs (%d chars)",
                key, time.time() - t0, len(essay),
            )
            return essay, _providers.provider_label(key)
        except Exception as e:  # noqa: BLE001
            LOG.warning("provider %s failed: %s", key, e)
            last_exc = e
            continue
    if last_exc:
        raise last_exc
    raise RuntimeError("No providers tried — empty pool")


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def generate_from_variant(
    problem: str,
    author_position: str,
    text_image_paths: list[Path],
    source_text: str = "",
    use_search: bool = True,
    requested_provider: str | None = None,
) -> tuple[str, str]:
    """Generate an essay from a known variant.

    Returns (essay_text, provider_label).
    """
    system_prompt, _meta = _prompts.build_system_prompt()
    user_text = _prompts.ESSAY_USER_TEMPLATE.format(
        problem=problem,
        author_position=author_position,
        source_text=source_text
            or "(текст недоступен — читай по изображениям выше)",
    )

    if requested_provider:
        key = _providers.pick_provider(
            requested=requested_provider, supports_images=False,
        )
        provider = _providers.make_provider(key)
        essay = provider.generate(
            system_prompt=system_prompt,
            user_text=user_text,
            image_paths=text_image_paths,
            use_search=use_search,
        )
        return essay, _providers.provider_label(key)

    pool = _providers.list_available()

    def _attempt(key: str) -> str:
        provider = _providers.make_provider(key)
        return provider.generate(
            system_prompt=system_prompt,
            user_text=user_text,
            image_paths=text_image_paths,
            use_search=use_search,
        )

    return _retry_other_providers(_attempt, pool, max_attempts=3)


def generate_from_photos(
    image_bytes_list: list[bytes],
    use_search: bool = True,
    requested_provider: str | None = None,
) -> tuple[str, str]:
    """Generate an essay from user-supplied photo(s) of a source text.

    Forces a multimodal (Gemini) provider, since NVIDIA-hosted models in
    our pool are text-only.
    """
    system_prompt, _meta = _prompts.build_system_prompt()
    user_text = _prompts.PHOTO_USER_TEMPLATE

    key = _providers.pick_provider(
        requested=requested_provider, supports_images=True,
    )
    provider = _providers.make_provider(key)
    essay = provider.generate(
        system_prompt=system_prompt,
        user_text=user_text,
        image_bytes_list=image_bytes_list,
        use_search=use_search,
    )
    return essay, _providers.provider_label(key)
