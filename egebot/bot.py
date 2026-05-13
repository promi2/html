"""Telegram bot: writes EGE Russian-language task-27 essays via Gemini.

Commands:
- /start, /help — usage
- /variant <N> — generate essay for variant N (1-36) from the built-in PDF.
- Send a photo of a source text — generate essay from that photo.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from io import BytesIO
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv() -> None:
    """Load KEY=VALUE pairs from .env (next to this file) into os.environ.

    Lets users on Windows just put a .env next to bot.py and run
    `python bot.py` without separately setting environment variables.
    Existing process env vars take priority over .env contents.
    """
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key:
            continue
        os.environ.setdefault(key, value)


_load_dotenv()


from aiogram import Bot, Dispatcher, F  # noqa: E402
from aiogram.client.default import DefaultBotProperties  # noqa: E402
from aiogram.enums import ChatAction, ParseMode  # noqa: E402
from aiogram.filters import Command, CommandStart  # noqa: E402
from aiogram.types import Message  # noqa: E402

from essay import generate_from_photos, generate_from_variant  # noqa: E402
import providers as _providers  # noqa: E402

LOG = logging.getLogger("egebot")

DATA_DIR = BASE_DIR / "data"
PAGES_DIR = DATA_DIR / "pages"
VARIANTS_FILE = DATA_DIR / "variants.json"

try:
    TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
except KeyError:
    raise SystemExit(
        "Не задана переменная окружения TELEGRAM_BOT_TOKEN.\n\n"
        "Положи рядом с bot.py файл .env (смотри .env.example), в нём:\n"
        "  TELEGRAM_BOT_TOKEN=1234567890:AAH...\n"
        "  GEMINI_API_KEY=AIza...     # либо NVIDIA_API_KEY\n"
        "и заново запусти `python bot.py`."
    ) from None


def load_variants() -> dict[str, dict]:
    if not VARIANTS_FILE.exists():
        raise SystemExit(
            f"Missing {VARIANTS_FILE}. Run scripts/build_variants.py first."
        )
    with VARIANTS_FILE.open(encoding="utf-8") as f:
        return json.load(f)


VARIANTS: dict[str, dict] = {}


HELP_TEXT = (
    "Привет! Я пишу сочинения для 27 задания ЕГЭ по русскому языку.\n\n"
    "<b>Что я умею:</b>\n"
    "• <code>/variant N</code> — написать сочинение по варианту N (1-36) "
    "из встроенного сборника. Например: <code>/variant 5</code>.\n"
    "• Просто пришли мне <b>фото</b> страницы с исходным текстом — я "
    "сам прочитаю текст и напишу сочинение по нему.\n\n"
    "Сочинение пишется на 260-300 слов с соблюдением структуры и "
    "критериев К1-К12 (формулировка проблемы, комментарий с двумя "
    "примерами и смысловой связью, позиция автора, своё мнение с "
    "обоснованием, вывод).\n\n"
    "Если присылаешь несколько фото подряд (одна за другой), "
    "я объединю их в один текст. Подожди ~2-3 секунды между ними.\n\n"
    "Для разнообразия стиля под капотом подключено несколько моделей "
    "(Gemini, Llama, DeepSeek, Mistral, Qwen, Nemotron, Kimi) — "
    "для каждого запроса выбирается случайная. Посмотреть список и "
    "выбрать модель вручную: <code>/models</code>."
)


dp = Dispatcher()
bot = Bot(
    token=TELEGRAM_BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)


@dp.message(CommandStart())
async def cmd_start(msg: Message) -> None:
    await msg.answer(HELP_TEXT)


@dp.message(Command("help"))
async def cmd_help(msg: Message) -> None:
    await msg.answer(HELP_TEXT)


@dp.message(Command("variant"))
async def cmd_variant(msg: Message) -> None:
    args = (msg.text or "").split()
    if len(args) < 2:
        await msg.answer(
            "Укажи номер варианта: <code>/variant 5</code> (1-36).\n"
            "Можно явно выбрать модель: <code>/variant 5 llama-3.3</code>.\n"
            "Список моделей: <code>/models</code>."
        )
        return
    raw = args[1].strip()
    try:
        n = int(raw)
    except ValueError:
        await msg.answer(f"«{raw}» — не число. Пример: <code>/variant 5</code>.")
        return
    if not 1 <= n <= 36:
        await msg.answer("Номер варианта должен быть от 1 до 36.")
        return

    requested_provider: str | None = None
    if len(args) >= 3:
        provider_key = args[2].strip()
        if provider_key not in _providers.REGISTRY:
            await msg.answer(
                f"Не знаю модель «{provider_key}». Список: <code>/models</code>."
            )
            return
        if provider_key not in _providers.list_available():
            await msg.answer(
                f"Модель «{provider_key}» сейчас недоступна (нет API-ключа в .env)."
            )
            return
        requested_provider = provider_key

    key = str(n)
    if key not in VARIANTS:
        await msg.answer(f"Вариант {n} не найден в базе. Странно, напиши автору.")
        return

    info = VARIANTS[key]
    problem = info["problem"]
    author_position = info["author_position"]
    source_text = info.get("source_text_ocr", "")
    page_files = [PAGES_DIR / fn for fn in info.get("text_pages", [])]
    page_files = [p for p in page_files if p.exists()]

    if not page_files:
        await msg.answer(
            f"Для варианта {n} нет страниц исходного текста на диске. "
            f"Похоже, бот не был полностью развёрнут. Напиши автору."
        )
        return

    await msg.answer(
        f"<b>Вариант {n}</b>\n"
        f"<b>Проблема:</b> {problem}\n\n"
        f"Пишу сочинение... (15-40 секунд)"
    )
    await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)

    try:
        essay_text, model_label = await asyncio.to_thread(
            generate_from_variant,
            problem,
            author_position,
            page_files,
            source_text,
            True,
            requested_provider,
        )
    except Exception as e:
        LOG.exception("LLM failed for variant %s", n)
        await msg.answer(
            f"Ошибка генерации: <code>{e}</code>. Попробуй ещё раз через "
            f"минуту или укажи другую модель (<code>/models</code>)."
        )
        return

    await _send_long_text(msg, essay_text)
    await msg.answer(f"<i>модель: {model_label}</i>")


_photo_queue: dict[int, list[bytes]] = {}
_photo_tasks: dict[int, asyncio.Task] = {}
_PHOTO_DEBOUNCE_SEC = 2.5


@dp.message(F.photo)
async def on_photo(msg: Message) -> None:
    if not msg.photo:
        return
    biggest = msg.photo[-1]
    buf = BytesIO()
    await bot.download(biggest, destination=buf)
    img = buf.getvalue()
    cid = msg.chat.id
    _photo_queue.setdefault(cid, []).append(img)

    existing = _photo_tasks.get(cid)
    if existing and not existing.done():
        existing.cancel()
    _photo_tasks[cid] = asyncio.create_task(_handle_photos_after_debounce(msg))


async def _handle_photos_after_debounce(msg: Message) -> None:
    try:
        await asyncio.sleep(_PHOTO_DEBOUNCE_SEC)
    except asyncio.CancelledError:
        return
    cid = msg.chat.id
    photos = _photo_queue.pop(cid, [])
    _photo_tasks.pop(cid, None)
    if not photos:
        return

    await msg.answer(
        f"Принял {len(photos)} фото. Распознаю текст и пишу сочинение... "
        f"(20-60 секунд)"
    )
    await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)

    try:
        essay_text, model_label = await asyncio.to_thread(
            generate_from_photos, photos,
        )
    except Exception as e:
        LOG.exception("LLM failed on photos")
        await msg.answer(
            f"Ошибка генерации: <code>{e}</code>. Попробуй ещё раз — "
            f"возможно, текст плохо виден на фото."
        )
        return

    await _send_long_text(msg, essay_text)
    await msg.answer(f"<i>модель: {model_label}</i>")


@dp.message(Command("models"))
async def cmd_models(msg: Message) -> None:
    available = _providers.list_available()
    if not available:
        await msg.answer(
            "Нет настроенных моделей. Добавь GEMINI_API_KEY и/или "
            "NVIDIA_API_KEY в .env."
        )
        return
    lines = [
        "<b>Доступные модели</b> (rotate — выбирается случайная):",
        "",
    ]
    for key in available:
        label = _providers.provider_label(key)
        lines.append(f"• <code>{key}</code> — {label}")
    lines.append("")
    lines.append(
        "Чтобы выбрать модель вручную: <code>/variant 5 llama-3.3</code>."
    )
    await msg.answer("\n".join(lines))


@dp.message(F.text)
async def on_text(msg: Message) -> None:
    text = (msg.text or "").strip()
    if text.isdigit():
        n = int(text)
        if 1 <= n <= 36:
            msg.text = f"/variant {n}"
            await cmd_variant(msg)
            return
    await msg.answer(
        "Я понимаю команду <code>/variant N</code> и фото с исходным текстом. "
        "Напиши <code>/help</code> для подробностей."
    )


async def _send_long_text(msg: Message, text: str) -> None:
    """Telegram allows max 4096 chars per message; split on paragraph breaks."""
    if not text:
        await msg.answer("Пустой ответ от модели, попробуй ещё раз.")
        return
    limit = 3900
    chunks: list[str] = []
    cur = ""
    for para in text.split("\n\n"):
        if len(cur) + len(para) + 2 > limit and cur:
            chunks.append(cur)
            cur = para
        else:
            cur = (cur + "\n\n" + para) if cur else para
    if cur:
        chunks.append(cur)
    for ch in chunks:
        await msg.answer(ch.strip())


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    global VARIANTS
    VARIANTS = load_variants()
    LOG.info("Loaded %d variants", len(VARIANTS))
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
