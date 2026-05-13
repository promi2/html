"""Quick CLI to generate an essay locally (no Telegram needed).

Usage:
    python3 cli.py --variant 13                  # pick random provider
    python3 cli.py --variant 13 --model llama-3.3
    python3 cli.py --variant 13 --model deepseek
    python3 cli.py --variant 13 --models all     # try every available provider
    python3 cli.py --models list                 # show available providers
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(THIS_DIR))


def _load_dotenv() -> None:
    env_path = THIS_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv()

import providers as _providers  # noqa: E402
from essay import generate_from_variant  # noqa: E402

VARIANTS_FILE = THIS_DIR / "data" / "variants.json"
PAGES_DIR = THIS_DIR / "data" / "pages"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--variant", "-v", type=int)
    ap.add_argument("--model", "-m", help="provider key (e.g. llama-3.3)")
    ap.add_argument(
        "--models",
        help=(
            "'list' to print available providers; 'all' to run every "
            "available provider on the same variant"
        ),
    )
    args = ap.parse_args()

    if args.models == "list":
        for key in _providers.list_available():
            print(f"  {key:<18} {_providers.provider_label(key)}")
        return

    if args.variant is None:
        ap.error("specify --variant N or --models list")

    variants = json.loads(VARIANTS_FILE.read_text())
    info = variants[str(args.variant)]
    pages = [PAGES_DIR / fn for fn in info["text_pages"]]

    if args.models == "all":
        for key in _providers.list_available():
            print(f"\n{'='*70}\n{key} ({_providers.provider_label(key)})\n{'='*70}")
            t0 = time.time()
            try:
                essay, label = generate_from_variant(
                    problem=info["problem"],
                    author_position=info["author_position"],
                    text_image_paths=pages,
                    source_text=info.get("source_text_ocr", ""),
                    use_search=False,
                    requested_provider=key,
                )
                print(essay)
                print(f"\n[took {time.time() - t0:.1f}s]")
            except Exception as e:
                print(f"FAIL: {e}")
        return

    t0 = time.time()
    essay, label = generate_from_variant(
        problem=info["problem"],
        author_position=info["author_position"],
        text_image_paths=pages,
        source_text=info.get("source_text_ocr", ""),
        use_search=False,
        requested_provider=args.model,
    )
    print(essay)
    print(
        f"\n[model: {label}; elapsed {time.time()-t0:.1f}s]",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
