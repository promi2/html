"""Gemini-powered EGE Russian-language task-27 essay generator.

Given either a known variant (problem + author position + source-text image
pages) or a user-uploaded photo of a source text, produces a 230-330 word
essay following EGE criteria К1-К12.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from google import genai
from google.genai import types

LOG = logging.getLogger(__name__)

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

_client: genai.Client | None = None


def get_client() -> genai.Client:
    global _client
    if _client is None:
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


SYSTEM_PROMPT = """Ты — учитель русского языка, готовящий школьников к ЕГЭ.
Твоя задача — написать ОБРАЗЦОВОЕ сочинение по 27 заданию ЕГЭ (часть С) \
на основе исходного текста.

Если у тебя есть инструмент поиска в интернете, используй его так: найди \
разборы / готовые сочинения по этому исходному тексту и проблеме (по имени \
автора и фразам из текста) на сайтах вроде «Решу ЕГЭ», «4ЕГЭ», «Могу \
писать», «Незнайка». Из найденных образцов возьми удачные структурные \
ходы, формулировки и литературные/исторические примеры — но НЕ копируй \
их дословно: всегда переформулируй своими словами. Если найденный образец \
не соответствует исходному тексту (другой текст, другой автор, другая \
проблема) — игнорируй его. Не ссылайся в сочинении на источники из поиска \
— используй их только для собственной подготовки.

ОБЯЗАТЕЛЬНАЯ СТРУКТУРА сочинения (К1-К4 — содержание):
1. Формулировка проблемы исходного текста (1-2 предложения).
2. Позиция автора по этой проблеме (1-2 предложения, перефразированная \
своими словами — НЕ копируй дословно из «авторской позиции», \
сформулированной составителями, и НЕ ссылайся на «составители»). Эта \
позиция ставится СРАЗУ после проблемы, до комментария.
3. Комментарий к проблеме (показывает, как автор пришёл к этой позиции):
   - Первый пример-иллюстрация из текста (1-2 предложения) + пояснение к нему \
(что показывает этот пример? почему важен?).
   - Второй пример-иллюстрация из текста (1-2 предложения) + пояснение к нему.
   - Смысловая связь между примерами (противопоставление / дополнение / \
причина-следствие / сопоставление и т. д.) + пояснение связи.
4. Собственное отношение к позиции автора + обоснование. Согласие или \
несогласие — формулируй однозначно, без воды. Обоснование обязательно \
подкрепи ОДНИМ примером из РУССКОЙ КЛАССИЧЕСКОЙ ИЛИ ШКОЛЬНОЙ \
ЛИТЕРАТУРЫ — выбирай хорошо известные тексты, которые входят в \
школьную программу. Примерный пул, из которого стоит брать: «Юшка» \
А. Платонова, «Капитанская дочка» А. Пушкина, «Тарас Бульба» Н. Гоголя, \
«Война и мир» / «Анна Каренина» Л. Толстого, «Отцы и дети» И. Тургенева, \
«Преступление и наказание» / «Идиот» Ф. Достоевского, «Матрёнин двор» / \
«Один день Ивана Денисовича» А. Солженицына, «Старуха Изергиль» / \
«На дне» М. Горького, «Тихий Дон» / «Судьба человека» М. Шолохова, \
«Чудик» / «Срезал» В. Шукшина, «Гранатовый браслет» / «Куст сирени» \
А. Куприна, «Прощание с Матёрой» / «Уроки французского» В. Распутина, \
«Чучело» В. Железникова, «А зори здесь тихие…» / «В списках не значился» \
Б. Васильева. Выбирай тот пример, который ТОЧНО соответствует данной \
проблеме (не подходит — бери другой; никогда не подгоняй сюжет под нужный \
тебе вывод). Литературный пример обязан быть конкретным: имя героя + \
сжатая ситуация + чем это иллюстрирует твою мысль (2-3 предложения).
5. Заключение, обобщающее ответ на проблему (1-2 предложения).

ТРЕБОВАНИЯ К РЕЧИ И ОФОРМЛЕНИЮ (К5-К12):
- Объём строго 230-330 слов (оптимально 260-300). Считаются самостоятельные \
и служебные части речи. Сокращения и инициалы — одно слово.
- Без пересказа: 5-7 предложений с фактами текста, остальное — твой анализ.
- НИ ОДНОЙ орфографической, пунктуационной, грамматической или речевой \
ошибки. Никаких канцеляризмов («данный», «вышеперечисленный»), штампов и \
плеоназмов. Не повторяй одно слово два раза в соседних предложениях, \
используй синонимы / местоимения.
- Стиль — публицистический, средний уровень школьника-выпускника (не выше): \
без избыточно сложных метафор и редкой лексики; но и без бытового сленга.
- Цитаты из текста — короткие, в кавычках «...», и помечены номером \
предложения, если он есть в исходном тексте.
- Не выдумывай факты, имена, цитаты, которых нет в исходном тексте. Все \
ссылки на текст — только по тому, что реально есть в исходнике.
- НИКАКИХ ВВОДНЫХ ПОДЗАГОЛОВКОВ («Проблема:», «Комментарий:», «Позиция \
автора:» и т.п.). Сочинение должно быть цельным связным текстом, \
оформленным абзацами.
- Абзацы (строго в этом порядке): 1) проблема, 2) позиция автора, 3) комментарий \
(можно разбить на 2 абзаца — по примеру на каждый, после второго примера — \
смысловая связь), 4) своё отношение + обоснование (литературный пример), \
5) вывод.
- Не используй маркированные списки, эмодзи, Markdown.

КРИТИЧЕСКИ ВАЖНО — ФОРМАТ ОТВЕТА:
- Не выводи никаких рассуждений, черновиков, планов, «**Drafting...**», \
«**Paragraph N:**», подсчётов слов, сводок результатов поиска, заметок о \
ревизии и тому подобного.
- Не объясняй пользователю, что ты делаешь и какие источники нашёл.
- Сразу выводи ГОТОВОЕ финальное сочинение одним связным блоком текста, \
разбитым на абзацы. После сочинения — служебный блок, как описано ниже. \
Больше ничего.

После основного текста сочинения добавь СЛУЖЕБНЫЙ блок (он не считается в \
объёме сочинения):

---
Количество слов: <число>
Проблема: <формулировка>
Позиция автора: <формулировка>
"""


ESSAY_USER_TEMPLATE = """Напиши сочинение по заданию 27 ЕГЭ по русскому языку.

Сформулированная составителями ВАРИАНТА проблема: {problem}

Авторская позиция (как её формулируют составители): {author_position}

ИСХОДНЫЙ ТЕКСТ ДЛЯ АНАЛИЗА — НИЖЕ (это распознанный текст из сборника \
типовых вариантов ЕГЭ; нумерация в круглых скобках — это номера \
предложений, как требует задание):

<<<TEXT
{source_text}
TEXT>>>

К нему же прилагаются изображения тех же страниц — посмотри их, если в \
распознанном тексте есть очевидно искажённые места (опечатки OCR), и \
ориентируйся на текст изображений.

Внимательно прочитай весь текст, отыщи в нём конкретные предложения, \
которые подтверждают сформулированную проблему и позицию автора, и \
используй их как примеры-иллюстрации в комментарии. Цитируй КРАТКО, \
СЛОВО В СЛОВО по тексту, в кавычках «...». ЦИТАТЫ ОБЯЗАТЕЛЬНО \
КОПИРУЙ ДОСЛОВНО ИЗ ИСХОДНИКА — НЕ ПЕРЕФРАЗИРУЙ ИХ. Если в кавычках \
ты пишешь фразу, которой нет в исходнике дословно, — это \
фактологическая ошибка по критерию К12.

Объём — 260-300 слов. Соблюдай все требования из системной инструкции."""


PHOTO_USER_TEMPLATE = """Напиши сочинение по заданию 27 ЕГЭ по русскому языку.

Исходный текст находится на прилагаемой фотографии (или фотографиях). \
Сначала внимательно прочитай весь исходный текст. Затем:

1. Сам определи одну из ключевых проблем, поставленных автором (выбирай ту, \
по которой в тексте есть наиболее ясные примеры-иллюстрации).
2. Сам сформулируй позицию автора по этой проблеме на основе того, что \
сказано в тексте (особенно — авторские отступления, оценочная лексика, \
прямая речь автора, концовка).
3. Напиши сочинение по этим проблеме и позиции, следуя структуре и нормам \
из системной инструкции.

Объём — 260-300 слов. Соблюдай все требования из системной инструкции."""


def _make_image_parts(image_paths: list[Path]) -> list[types.Part]:
    parts: list[types.Part] = []
    for p in image_paths:
        suffix = p.suffix.lower()
        mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(suffix, "image/png")
        parts.append(
            types.Part.from_bytes(data=p.read_bytes(), mime_type=mime)
        )
    return parts


def _make_image_bytes_parts(images: list[bytes]) -> list[types.Part]:
    return [
        types.Part.from_bytes(data=img, mime_type="image/jpeg")
        for img in images
    ]


def _build_config(use_search: bool) -> types.GenerateContentConfig:
    tools: list[types.Tool] | None = None
    if use_search:
        try:
            tools = [types.Tool(google_search=types.GoogleSearch())]
        except Exception:
            tools = None
    kwargs: dict = dict(
        system_instruction=SYSTEM_PROMPT,
        temperature=0.7,
        max_output_tokens=8192,
        tools=tools,
    )
    try:
        # Gemini 2.5 "thinking" budget: low budget keeps internal monologue
        # short and stops the model from emitting drafting steps into the
        # final user-visible response. We don't disable thinking entirely
        # (budget=0) because tool-use + grounding benefits from some
        # planning headroom.
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=512)
    except Exception:
        pass
    return types.GenerateContentConfig(**kwargs)


_LEAK_MARKERS = (
    "**Drafting",
    "**Paragraph",
    "**Word count",
    "**Revision",
    "Drafting -",
    "The search results",
    "I will use the examples",
    "Now I can proceed",
)


def _clean_essay_text(text: str) -> str:
    """Strip drafting/thinking artefacts if the model leaks any."""
    if not text:
        return text
    # If any leak marker appears, try to find the first paragraph that looks
    # like the real essay (a long, prose-y paragraph that doesn't start with
    # "**" or a label) and keep from there on.
    if not any(m in text for m in _LEAK_MARKERS):
        return text.strip()

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    cleaned: list[str] = []
    keep = False
    for p in paragraphs:
        if p.startswith("**") or p.startswith("*   ") or p.startswith("---"):
            # Markdown-y / drafting paragraph
            if keep:
                # If we already started keeping, stop on a clear meta block
                if any(m in p for m in _LEAK_MARKERS):
                    break
            continue
        # Skip very short summary lines like "Total: 344 words."
        if p.lower().startswith(("total:", "paragraph", "word count")):
            continue
        keep = True
        cleaned.append(p)
    out = "\n\n".join(cleaned).strip()
    return out or text.strip()


def generate_from_variant(
    problem: str,
    author_position: str,
    text_image_paths: list[Path],
    source_text: str = "",
    use_search: bool = True,
) -> str:
    """Generate essay when we know the variant (problem + position + pages).

    `source_text` is the OCR-extracted source text for the variant; if
    supplied (recommended), the model can quote verbatim from it instead of
    paraphrasing from the image.
    """
    client = get_client()
    parts: list[types.Part | str] = list(_make_image_parts(text_image_paths))
    parts.append(
        ESSAY_USER_TEMPLATE.format(
            problem=problem,
            author_position=author_position,
            source_text=source_text or "(текст недоступен — читай по изображениям выше)",
        )
    )

    resp = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=parts,
        config=_build_config(use_search=use_search),
    )
    return _clean_essay_text(resp.text or "")


def generate_from_photos(
    image_bytes_list: list[bytes],
    use_search: bool = True,
) -> str:
    """Generate essay from user-supplied photo(s) of a source text."""
    client = get_client()
    parts: list[types.Part | str] = list(
        _make_image_bytes_parts(image_bytes_list)
    )
    parts.append(PHOTO_USER_TEMPLATE)

    resp = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=parts,
        config=_build_config(use_search=use_search),
    )
    return _clean_essay_text(resp.text or "")
