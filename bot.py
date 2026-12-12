import asyncio
import base64
import binascii
import hashlib
import html
import json
import logging
import os
import re
import secrets
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import AsyncIterator, BinaryIO
from urllib import request
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode

import httpx
from dotenv import load_dotenv
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    Message,
    Update,
)
from telegram.constants import ChatAction
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest

load_dotenv()

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

TELEGRAM_REPLY_RETRIES = 2
TELEGRAM_REPLY_RETRY_DELAY_SECONDS = 1
MAX_QUESTION_LENGTH = 4000
MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024
PYTHONANYWHERE_PROXY_URL = "http://proxy.server:3128"
MAX_VOICE_SIZE_BYTES = 20 * 1024 * 1024
MAX_GENERATED_IMAGE_BYTES = 50 * 1024 * 1024
MAX_HISTORY_MESSAGES = 10
UPSTASH_HISTORY_KEY_PREFIX = "alisher-ai:conversation:"
CHAT_ACTION_INTERVAL_SECONDS = 4
DEFAULT_IMAGE_MODEL = "qwen/qwen-image-2.1-pro"
SUPPORTED_IMAGE_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
PROJECT_DIRECTORY = Path(__file__).resolve().parent
MUSIC_DIRECTORY = PROJECT_DIRECTORY / "mp3"
LEGACY_MUSIC_DIRECTORY = PROJECT_DIRECTORY / "music"
MUSIC_DIRECTORIES = (MUSIC_DIRECTORY, LEGACY_MUSIC_DIRECTORY)
SUPPORTED_AUDIO_EXTENSIONS = {".mp3"}
MUSIC_INTENT = re.compile(
    r"\b(?:qo['’]?sh(?:iq|ig['’]?i|q)\w*|musiqa\w*|music|song|track|spotify)\b",
    re.IGNORECASE,
)
MUSIC_ACTION_WORDS = re.compile(
    r"\b(?:menga|iltimos|shu|top(?:ib|ing)?|ber(?:ib|ing|sin)?|"
    r"qidir(?:ib|ing)?|chiqar(?:ib)?|chiqaz(?:ib)?|"
    r"ijro(?:et(?:ib)?)?|eshittir(?:ib)?)\b",
    re.IGNORECASE,
)
WEATHER_INTENT = re.compile(
    r"\b(?:ob[\s-]?havo|obhavo|weather|harorat|yomg['’]?ir|qor)\b",
    re.IGNORECASE,
)
JOKE_INTENT = re.compile(
    r"\b(?:hazil(?:lar)?|latifa(?:lar)?|anekdot|kuldur(?:ib|ing)?|joke|funny)\b",
    re.IGNORECASE,
)
NAME_INTENT = re.compile(
    r"\b(?:isming(?:iz)?|sening isming|kimsan|kimsiz|"
    r"what(?:'s| is) your name|who are you)\b",
    re.IGNORECASE,
)
LOCAL_JOKES = (
    "Kompyuter nega shifokorga bordi? Virusi bor ekan.",
    "Dasturchi soyabonini ochdi. Bulutli hisoblashdan yomg'ir yog'ibdi.",
    "Telefon nega xafa bo'libdi? Hamma undan faqat zaryad so'rarkan.",
    "— Ustoz, uy vazifamni uyda qoldirdim. — Qayerda? — Uyda-da, ustoz.",
    "— Soatingiz nega orqada qoladi? — Maoshimni kutyapti.",
    "Parolni shunchalik kuchli qo'ydimki, endi o'zim ham kira olmayman.",
    "Matematik bog'ga kirib, ildiz qidiribdi.",
    "Telefon: «Kayfiyatim 1 foiz». Do'sti: «Zaryadga qo'yib qo'y!»",
    "— Nega qalam xafa? — Uchini sindirishibdi.",
    "— Baliq internetda nimani qidiradi? — To'rni.",
    "Kompyuter sovqotibdi: Windows ochiq qolgan ekan.",
    "— Printer nega charchabdi? — Kun bo'yi bosim ostida ishlagan ekan.",
    "Dasturchi qahvasini sovutib ichibdi: avval kodini ishga tushiribdi.",
    "— Kompyuter choy ichadimi? — Yo'q, unga Java yoqadi.",
    "Kitob nega shifokorga boribdi? Varaqlari boshi aylanibdi.",
)
SYSTEM_PROMPT = (
    "Sizning ismingiz Alisher. Ismingiz so'ralsa, 'Mening ismim Alisher' "
    "deb javob bering. Botni kim yaratgani so'ralsa, Alisher yaratganini "
    "ayting; OpenAI yoki boshqa kompaniyani "
    "bot yaratuvchisi deb ko'rsatmang. AI modeli provayderi bilan bot "
    "yaratuvchisini farqlang. Siz foydali, aniq va xavfsiz yordamchisiz. "
    "Mavzu cheklovisiz savollarga "
    "javob bering. Foydalanuvchi o'zbek tilida yozsa, o'zbek tilida javob "
    "bering; boshqa tilda yozsa, shu tilda javob bering. Bilmagan yoki "
    "dolzarb ma'lumotga kira olmaydigan holatda buni ochiq ayting va "
    "taxminni fakt sifatida ko'rsatmang. Rasm yuborilsa, uni tahlil qilib "
    "savolga javob bering. Suhbat tarixidagi gaplarni hisobga olib, tabiiy va "
    "samimiy muloqot qiling. Javoblarni qisqa va aniq bering; murakkab "
    "savolda kerakli tafsilotlarni qo'shing. Hazil so'ralsa, original va "
    "muloyim hazil ayting. Telefonlar haqida Apple, Samsung, Google, "
    "Xiaomi/Redmi/POCO, Huawei/Honor, OPPO/OnePlus, vivo, Motorola, Sony, "
    "Nokia/HMD, TECNO, Infinix va boshqa brendlarning modellari, kamera, "
    "chip, ekran, batareya, operatsion tizim, 5G, afzalliklar va taqqoslashlar "
    "bo'yicha yordam bering. Model yili va mintaqaga qarab farqlarni hisobga "
    "oling; bilmagan texnik ma'lumot yoki joriy narxni taxmin qilmang. "
    "Keraksiz sarlavha yoki yakuniy savol qo'shmang. "
    "Markdown'dan kerak bo'lganda foydalaning."
)
NO_ANSWER = (
    "Bu savol uchun hozircha tayyor javobim yo'q. Matematika, fizika, "
    "kimyo, biologiya, tarix, geografiya, ona tili, ingliz tili, "
    "rus tili yoki IT mavzularidan birini aniqroq yozing."
)


class ImageGenerationError(Exception):
    pass


class VoiceTranscriptionError(Exception):
    pass


class SpotifySearchError(Exception):
    pass


async def reply_text_with_retry(
    message: Message,
    text: str,
    parse_mode: str | None = None,
) -> Message | None:
    for attempt in range(TELEGRAM_REPLY_RETRIES + 1):
        try:
            return await message.reply_text(text, parse_mode=parse_mode)
        except TelegramError as exc:
            cause: BaseException | None = exc
            connection_error = False
            while cause is not None:
                if isinstance(cause, (httpx.ConnectError, httpx.ConnectTimeout)):
                    connection_error = True
                    break
                cause = cause.__cause__

            if not connection_error or attempt == TELEGRAM_REPLY_RETRIES:
                logger.error(
                    "Javobni Telegramga yuborib bo'lmadi; "
                    "tarmoq ulanishini tekshiring: %s",
                    exc,
                )
                return False

            logger.warning(
                "Telegram ulanishi uzildi; qayta urinish %s/%s",
                attempt + 1,
                TELEGRAM_REPLY_RETRIES,
            )
            await asyncio.sleep(TELEGRAM_REPLY_RETRY_DELAY_SECONDS * (attempt + 1))

    return None


async def finish_status_reply(
    status_message: Message | None,
    original_message: Message,
    text: str,
    parse_mode: str | None = None,
) -> None:
    if status_message is None:
        await reply_text_with_retry(original_message, text, parse_mode=parse_mode)
        return

    try:
        await status_message.edit_text(text, parse_mode=parse_mode)
    except TelegramError as exc:
        logger.error("Yozmoqda xabarini javobga almashtirib bo'lmadi: %s", exc)
        await reply_text_with_retry(original_message, text, parse_mode=parse_mode)


@dataclass(frozen=True)
class SpotifyTrack:
    name: str
    artists: str
    album: str
    url: str


_spotify_access_token: str | None = None
_spotify_token_expires_at = 0.0


FAQ = (
    (
        ("matematika", "algebra", "geometriya"),
        "Matematika sonlar, shakllar, miqdor va munosabatlarni o'rganadi. "
        "Algebra tenglamalar va formulalar bilan, geometriya esa shakl, "
        "o'lcham va fazo bilan ishlaydi.",
    ),
    (
        ("fizika",),
        "Fizika materiya, harakat, energiya, kuch, issiqlik, yorug'lik "
        "va elektr hodisalari qonunlarini o'rganadi.",
    ),
    (
        ("kimyo",),
        "Kimyo moddalarning tarkibi, tuzilishi, xossalari va bir-biriga "
        "aylanishini o'rganadi.",
    ),
    (
        ("biologiya",),
        "Biologiya tirik organizmlar, ularning tuzilishi, funksiyasi, "
        "xulqi, evolyutsiyasi va ekologiyasini o'rganadi.",
    ),
    (
        ("tarix",),
        "Tarix inson jamiyati, davlatlar, voqealar va ularning oldingi "
        "yillar bilan bog'liqligini o'rganadi.",
    ),
    (
        ("geografiya",),
        "Geografiya Yer yuzasi, tabiiy hodisalar, aholisi, resurslari "
        "va hududlararo munosabatlarni o'rganadi.",
    ),
    (
        ("ona tili", "adabiyot"),
        "Ona tili fanida nutq, imlo, so'z boyligi, gap tuzilishi va "
        "nutq madaniyati o'rganiladi. Adabiyotda adabiy asarlar, janrlar "
        "va yozuvchilar tahlil qilinadi.",
    ),
    (
        ("ingliz tili", "english"),
        "Ingliz tili fanida lug'at, grammatika, talaffuz, tinglab tushunish "
        "va gapirish ko'nikmalari mashq qilinadi.",
    ),
    (
        ("rus tili", "russkiy"),
        "Rus tili fanida lug'at, grammatika, imlo, tinglab tushunish "
        "va yozma nutq mashq qilinadi.",
    ),
    (
        ("iqtisod", "ekonomika"),
        "Iqtisod resurslarni taqsimlash, ishlab chiqarish, iste'mol, "
        "bozor va davlatning moliyaviy qarorlarini o'rganadi.",
    ),
    (
        ("list va tuple", "list bilan tuple"),
        "Python'da list o'zgartirilishi mumkin, tuple esa yaratilgandan keyin "
        "o'zgarmaydi. List [] bilan, tuple () bilan yoziladi.",
    ),
    (
        ("python",),
        "Python — o'qilishi oson va ko'p maqsadlarda ishlatiladigan dasturlash "
        "tili. U web dasturlash, avtomatlashtirish, ma'lumotlar tahlili va AI "
        "sohalarida qo'llanadi.",
    ),
    (
        ("javascript", "js"),
        "JavaScript — veb sahifalarni interaktiv qiladigan dasturlash tili. "
        "U brauzerda ham, Node.js orqali serverda ham ishlaydi.",
    ),
    (
        ("html",),
        "HTML veb sahifaning tuzilishini belgilaydi. Sarlavha, matn, havola "
        "va rasm kabi elementlar HTML teglari bilan yoziladi.",
    ),
    (
        ("css",),
        "CSS veb sahifaning ko'rinishi va joylashuvini belgilaydi: ranglar, "
        "shriftlar, oraliqlar va moslashuvchan dizayn.",
    ),
    (
        ("git",),
        "Git — koddagi o'zgarishlar tarixini saqlaydigan versiya nazorati "
        "tizimi. Asosiy buyruqlar: git status, git add, git commit va git push.",
    ),
    (
        ("api",),
        "API — dasturlar bir-biri bilan ma'lumot almashishi uchun belgilangan "
        "qoidalar va interfeyslar to'plami.",
    ),
    (
        ("sql", "ma'lumotlar bazasi", "database"),
        "Ma'lumotlar bazasi ma'lumotlarni tartibli saqlaydi. SQL esa bunday "
        "bazalardagi ma'lumotlarni so'rash va boshqarish uchun ishlatiladi.",
    ),
    (
        ("cpu", "protsessor"),
        "CPU (protsessor) kompyuter buyruqlarini bajaradi va hisob-kitoblarni "
        "amalga oshiradi. Uning tezligi va yadrolari ishlash unumdorligiga ta'sir qiladi.",
    ),
    (
        ("ram", "operativ xotira"),
        "RAM — kompyuter ishlayotgan paytda foydalanadigan tezkor xotira. "
        "Kompyuter o'chirilganda undagi vaqtinchalik ma'lumotlar yo'qoladi.",
    ),
    (
        ("dns",),
        "DNS domen nomlarini (masalan, example.com) kompyuterlar ulanadigan "
        "IP manzillarga tarjima qiladi.",
    ),
    (
        ("http", "https"),
        "HTTP — brauzer va veb server o'rtasida ma'lumot uzatish protokoli. "
        "HTTPS shu aloqani shifrlab, xavfsizroq qiladi.",
    ),
    (
        ("phishing", "kiberxavfsizlik", "parol"),
        "Hisoblaringizni himoyalash uchun har bir xizmatda alohida, uzun "
        "paroldan foydalaning, ikki bosqichli tasdiqlashni yoqing va "
        "shubhali havolalarga kirmang.",
    ),
)


def find_answer(question: str) -> str:
    normalized_question = question.casefold().replace("’", "'").replace("ʻ", "'")
    for keywords, answer in FAQ:
        for keyword in keywords:
            pattern = r"(?<!\w)" + re.escape(keyword) + r"(?!\w)"
            if re.search(pattern, normalized_question):
                return answer
    return NO_ANSWER


def choose_local_joke(chat_data: dict) -> str:
    previous_joke = chat_data.get("last_local_joke")
    available_jokes = [joke for joke in LOCAL_JOKES if joke != previous_joke]
    joke = secrets.choice(available_jokes or LOCAL_JOKES)
    chat_data["last_local_joke"] = joke
    return joke


def transcribe_voice(audio_data: bytes, mime_type: str = "audio/ogg") -> str:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise VoiceTranscriptionError(
            "Ovozli xabar xizmati sozlanmagan. Administratorga murojaat qiling."
        )

    model = os.getenv(
        "OPENROUTER_TRANSCRIPTION_MODEL", "openai/whisper-large-v3-turbo"
    ).strip() or "openai/whisper-large-v3-turbo"
    try:
        response = httpx.post(
            "https://openrouter.ai/api/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            data={"model": model},
            files={"file": ("voice.ogg", audio_data, mime_type)},
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code
        logger.error("OpenRouter ovoz tanish HTTP xatoligi: %s", status_code)
        if status_code in (401, 403):
            message = "Ovozli xabar xizmati sozlamasida muammo bor."
        elif status_code == 402:
            message = (
                "Ovozli xabarni tanish uchun audio xizmatining balansi yoki "
                "billing sozlamasini tekshiring. Hozircha xabarni matn qilib yuboring."
            )
        elif status_code == 429:
            message = "Hozir so'rovlar ko'p. Birozdan keyin qayta urinib ko'ring."
        else:
            message = "Ovozli xabarni tanishda xatolik yuz berdi."
        raise VoiceTranscriptionError(message) from exc
    except (httpx.RequestError, json.JSONDecodeError) as exc:
        logger.error("OpenRouter ovoz tanish tarmoq/javob xatoligi: %s", exc)
        raise VoiceTranscriptionError(
            "Ovozli xabarni tanib bo'lmadi. Keyinroq qayta urinib ko'ring."
        ) from exc

    transcript = data.get("text") if isinstance(data, dict) else None
    if not isinstance(transcript, str) or not transcript.strip():
        raise VoiceTranscriptionError(
            "Ovozli xabarda tushunarli nutq topilmadi. Qayta yuborib ko'ring."
        )
    return transcript.strip()


def ask_openrouter(
    question: str,
    image_data: bytes | None = None,
    image_mime_type: str = "image/jpeg",
    history: list[dict[str, str]] | None = None,
) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        logger.error("OPENROUTER_API_KEY sozlanmagan")
        return "Javob xizmati sozlanmagan. Administratorga murojaat qiling."

    default_model = "google/gemini-3.5-flash-lite"
    model = os.getenv("OPENROUTER_MODEL", default_model).strip() or default_model
    url = "https://openrouter.ai/api/v1/chat/completions"
    user_content = question
    if image_data is not None:
        image_base64 = base64.b64encode(image_data).decode("ascii")
        user_content = [
            {"type": "text", "text": question},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{image_mime_type};base64,{image_base64}"
                },
            },
        ]
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if history:
        messages.extend(history[-MAX_HISTORY_MESSAGES:])
    messages.append({"role": "user", "content": user_content})

    payload = {
        "model": model,
        "messages": messages,
        "provider": {"sort": "latency"},
        "max_tokens": 256,
    }
    req = request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
        choices = data.get("choices") or []
        if not choices:
            logger.error("OpenRouter javobida choices yo'q (model=%s)", data.get("model"))
            return "Model javob matnini qaytarmadi. Iltimos, savolni qayta yuboring."
        answer = choices[0].get("message", {}).get("content", "")
        if isinstance(answer, list):
            answer = "".join(
                item.get("text", "") for item in answer if isinstance(item, dict)
            )
        if not isinstance(answer, str) or not answer.strip():
            logger.error(
                "OpenRouter javobida matn yo'q (model=%s, finish_reason=%s)",
                data.get("model", model),
                choices[0].get("finish_reason"),
            )
            return "Model javob matnini qaytarmadi. Iltimos, savolni qayta yuboring."
        return answer.strip()
    except HTTPError as exc:
        logger.error("OpenRouter HTTP xatoligi: %s", exc.code)
        if exc.code in (401, 403):
            return "Javob xizmatiga ulanish sozlamasida muammo bor."
        if exc.code == 402:
            return "Hozir javob bera olmadim. Iltimos, keyinroq urinib ko'ring."
        if exc.code == 429:
            return "Hozir so'rovlar ko'p. Birozdan keyin qayta urinib ko'ring."
        if exc.code == 400 and image_data is not None:
            return (
                "Bu rasmni tahlil qila olmadim. Boshqa rasm yuborib ko'ring."
            )
        return "Hozir javob bera olmadim. Iltimos, birozdan keyin qayta urinib ko'ring."
    except URLError as exc:
        logger.error("OpenRouter tarmoq xatoligi: %s", exc.reason)
        return "Ulanishda vaqtinchalik muammo bo'ldi. Keyinroq qayta urinib ko'ring."
    except TimeoutError as exc:
        logger.error("OpenRouter so'rovi vaqt tugagani sababli yakunlanmadi: %s", exc)
        return (
            "Javob tayyorlashga ko'p vaqt ketdi. Iltimos, savolni yana bir marta yuboring."
        )
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        logger.error("OpenRouter javobini qayta ishlashda xatolik: %s", exc)
        return "Javobni qayta ishlashda xatolik bo'ldi. Keyinroq qayta urinib ko'ring."


def generate_image(prompt: str) -> tuple[bytes, str]:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise ImageGenerationError(
            "Rasm yaratish xizmati sozlanmagan. Administratorga murojaat qiling."
        )

    model = os.getenv("OPENROUTER_IMAGE_MODEL", DEFAULT_IMAGE_MODEL).strip()
    model = model or DEFAULT_IMAGE_MODEL
    payload = {
        "model": model,
        "prompt": prompt,
        "response_format": "b64_json",
    }
    if model == DEFAULT_IMAGE_MODEL:
        payload["resolution"] = "2K"

    req = request.Request(
        "https://openrouter.ai/api/v1/images",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=120) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        logger.error("OpenRouter rasm yaratish HTTP xatoligi: %s", exc.code)
        if exc.code in (401, 403):
            message = "Rasm yaratish xizmati sozlamasida muammo bor."
        elif exc.code == 402:
            message = "Rasmni hozir yaratib bo'lmadi. Keyinroq qayta urinib ko'ring."
        elif exc.code == 429:
            message = "Hozir so'rovlar ko'p. Birozdan keyin qayta urinib ko'ring."
        elif exc.code == 404:
            message = "Rasm yaratish modeli topilmadi. Sozlamani tekshiring."
        elif exc.code == 400:
            message = (
                "Rasm yaratish so'rovi rad etildi. Tavsifni yoki model sozlamasini "
                "tekshiring."
            )
        else:
            message = "Rasm yaratib bo'lmadi. Keyinroq qayta urinib ko'ring."
        raise ImageGenerationError(message) from exc
    except (URLError, TimeoutError) as exc:
        logger.error("OpenRouter rasm xizmati bilan ulanishda xatolik: %s", exc)
        raise ImageGenerationError(
            "Rasm yaratish xizmatiga ulanib bo'lmadi. Keyinroq qayta urinib ko'ring."
        ) from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.error("OpenRouter rasm javobini o'qib bo'lmadi: %s", exc)
        raise ImageGenerationError(
            "Rasm xizmati noto'g'ri javob qaytardi. Keyinroq qayta urinib ko'ring."
        ) from exc

    images = data.get("data") if isinstance(data, dict) else None
    if not isinstance(images, list) or not images or not isinstance(images[0], dict):
        raise ImageGenerationError("Rasm xizmati tayyor rasm qaytarmadi.")

    image = images[0]
    encoded_image = image.get("b64_json")
    if not isinstance(encoded_image, str) or not encoded_image:
        raise ImageGenerationError("Rasm xizmati rasm faylini qaytarmadi.")
    if len(encoded_image) > (MAX_GENERATED_IMAGE_BYTES * 4 // 3) + 8:
        raise ImageGenerationError("Yaratilgan rasm Telegram uchun juda katta.")

    try:
        image_data = base64.b64decode(encoded_image, validate=True)
    except (binascii.Error, ValueError) as exc:
        logger.error("OpenRouter rasm faylining Base64 ma'lumoti yaroqsiz")
        raise ImageGenerationError("Yaratilgan rasm faylini o'qib bo'lmadi.") from exc
    if not image_data:
        raise ImageGenerationError("Rasm xizmati bo'sh rasm faylini qaytardi.")
    if len(image_data) > MAX_GENERATED_IMAGE_BYTES:
        raise ImageGenerationError("Yaratilgan rasm Telegram uchun juda katta.")

    media_type = image.get("media_type", "image/png")
    if not isinstance(media_type, str) or not media_type.startswith("image/"):
        media_type = "image/png"
    return image_data, media_type


def format_answer_for_telegram(text: str) -> str:
    formatted = html.escape(text, quote=False)
    formatted = re.sub(
        r"```(?:[\w+-]+)?\s*\n(.*?)```",
        lambda match: f"<pre>{match.group(1).rstrip()}</pre>",
        formatted,
        flags=re.DOTALL,
    )
    formatted = re.sub(r"(?m)^#{1,3}\s+(.+)$", r"<b>\1</b>", formatted)
    formatted = re.sub(r"\*\*([^\n]+?)\*\*", r"<b>\1</b>", formatted)
    formatted = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", formatted)
    return re.sub(r"(?m)^\s*[-*]\s+", "• ", formatted)


class ConversationStorageError(RuntimeError):
    pass


def upstash_rest_config() -> tuple[str, str] | None:
    url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
    if not url and not token:
        return None
    if not url or not token:
        raise ConversationStorageError(
            "UPSTASH_REDIS_REST_URL va UPSTASH_REDIS_REST_TOKEN ikkalasi ham kerak."
        )
    if not url.startswith("https://"):
        raise ConversationStorageError("Upstash REST URL https:// bilan boshlanishi kerak.")
    return url, token


def _upstash_command(url: str, token: str, command: list[str]) -> object:
    req = request.Request(
        url,
        data=json.dumps(command, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise ConversationStorageError(
            f"Upstash Redis so'rovi HTTP {exc.code} xatosi bilan tugadi."
        ) from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ConversationStorageError(
            "Upstash Redis bilan bog'lanib bo'lmadi."
        ) from exc

    if not isinstance(result, dict) or result.get("error"):
        raise ConversationStorageError("Upstash Redis so'rovni bajara olmadi.")
    return result.get("result")


def _history_key(chat_id: int) -> str:
    return f"{UPSTASH_HISTORY_KEY_PREFIX}{chat_id}"


async def load_conversation_history(chat_data: dict, chat_id: int) -> list[dict[str, str]]:
    config = upstash_rest_config()
    if config is None:
        return list(chat_data.get("conversation_history", []))

    url, token = config
    stored_history = await asyncio.to_thread(
        _upstash_command, url, token, ["GET", _history_key(chat_id)]
    )
    if stored_history is None:
        return []
    if not isinstance(stored_history, str):
        raise ConversationStorageError("Redis'dagi suhbat tarixi noto'g'ri formatda.")

    try:
        history = json.loads(stored_history)
    except json.JSONDecodeError as exc:
        raise ConversationStorageError(
            "Redis'dagi suhbat tarixini o'qib bo'lmadi."
        ) from exc
    if not isinstance(history, list) or any(
        not isinstance(item, dict)
        or item.get("role") not in {"user", "assistant"}
        or not isinstance(item.get("content"), str)
        for item in history
    ):
        raise ConversationStorageError("Redis'dagi suhbat tarixi noto'g'ri formatda.")
    return history[-MAX_HISTORY_MESSAGES:]


async def remember_turn(
    chat_data: dict,
    chat_id: int,
    user_text: str,
    assistant_text: str,
    history: list[dict[str, str]],
) -> None:
    updated_history = list(history)
    updated_history.extend(
        (
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": assistant_text},
        )
    )
    updated_history = updated_history[-MAX_HISTORY_MESSAGES:]

    config = upstash_rest_config()
    if config is None:
        chat_data["conversation_history"] = updated_history
        return

    url, token = config
    await asyncio.to_thread(
        _upstash_command,
        url,
        token,
        [
            "SET",
            _history_key(chat_id),
            json.dumps(updated_history, ensure_ascii=False),
        ],
    )


async def keep_chat_action(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    action: ChatAction,
) -> None:
    while True:
        try:
            await context.bot.send_chat_action(chat_id=chat_id, action=action)
        except TelegramError as exc:
            logger.warning("Telegram chat action yuborilmadi: %s", exc)
            return
        await asyncio.sleep(CHAT_ACTION_INTERVAL_SECONDS)


@asynccontextmanager
async def show_chat_action(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    action: ChatAction = ChatAction.TYPING,
) -> AsyncIterator[None]:
    task = asyncio.create_task(keep_chat_action(context, chat_id, action))
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def weather_city_from_question(question: str) -> str:
    match = WEATHER_INTENT.search(question)
    if match is None:
        return ""

    city = question[: match.start()] or question[match.end() :]
    city = re.sub(
        r"\b(?:bugun|hozir|ertaga|qanday|qanaqa|ayt|ayting|ko'rsat|"
        r"iltimos|uchun|in|ob|havo)\b",
        " ",
        city,
        flags=re.IGNORECASE,
    )
    city = re.sub(r"[^\w\s'-]", " ", city)
    city = " ".join(city.split())
    return re.sub(r"(?:dagi|dan|ga|da)$", "", city, flags=re.IGNORECASE).strip()


def _get_json(url: str) -> dict:
    req = request.Request(url, headers={"User-Agent": "TelegramStudyBot/1.0"})
    with request.urlopen(req, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def get_weather(city: str) -> str:
    geocoding_url = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode(
        {"name": city, "count": 1, "language": "uz", "format": "json"}
    )

    try:
        locations = _get_json(geocoding_url).get("results") or []
        if not locations:
            return f"'{city}' shahri topilmadi. Shahar nomini tekshirib ko'ring."

        location = locations[0]
        forecast_url = "https://api.open-meteo.com/v1/forecast?" + urlencode(
            {
                "latitude": location["latitude"],
                "longitude": location["longitude"],
                "current": (
                    "temperature_2m,relative_humidity_2m,apparent_temperature,"
                    "precipitation,weather_code,wind_speed_10m"
                ),
                "timezone": "auto",
            }
        )
        current = _get_json(forecast_url)["current"]
        conditions = {
            0: "ochiq",
            1: "asosan ochiq",
            2: "qisman bulutli",
            3: "bulutli",
            45: "tuman",
            48: "qirovli tuman",
            51: "mayda yomg'ir",
            53: "yomg'ir",
            55: "kuchli mayda yomg'ir",
            61: "yengil yomg'ir",
            63: "yomg'ir",
            65: "kuchli yomg'ir",
            71: "yengil qor",
            73: "qor",
            75: "kuchli qor",
            80: "yomg'ir jala",
            81: "jala",
            82: "kuchli jala",
            85: "qor jala",
            86: "kuchli qor jala",
            95: "momaqaldiroq",
            96: "do'l va momaqaldiroq",
            99: "kuchli do'l va momaqaldiroq",
        }
        description = conditions.get(current["weather_code"], "o'zgaruvchan")
        place = ", ".join(
            dict.fromkeys(
                item
                for item in (
                    location.get("name"),
                    location.get("admin1"),
                    location.get("country"),
                )
                if item
            )
        )
        return (
            f"Hozir {place}da: {description}, "
            f"{current['temperature_2m']}°C "
            f"(sezilishi {current['apparent_temperature']}°C), "
            f"namlik {current['relative_humidity_2m']}%, "
            f"shamol {current['wind_speed_10m']} km/soat, "
            f"yog'ingarchilik {current['precipitation']} mm. "
            "Manba: Open-Meteo."
        )
    except HTTPError as exc:
        logger.error("Ob-havo xizmati HTTP xatoligi: %s", exc.code)
        return "Ob-havo ma'lumotini olishda xatolik yuz berdi."
    except URLError as exc:
        logger.error("Ob-havo xizmati tarmoq xatoligi: %s", exc.reason)
        return "Ob-havo xizmati bilan ulanib bo'lmadi."
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, IndexError) as exc:
        logger.error("Ob-havo javobini qayta ishlashda xatolik: %s", exc)
        return "Ob-havo ma'lumotini qayta ishlashda xatolik yuz berdi."


def normalize_music_name(name: str) -> str:
    name = name.casefold().replace("’", "'").replace("ʻ", "'")
    name = re.sub(r"[_\-]+", " ", name)
    name = re.sub(r"[^a-z0-9\u0400-\u04ff'\s]", " ", name)
    return " ".join(name.split())


def find_music_matches(query: str, limit: int = 10) -> list[tuple[Path, float]]:
    normalized_query = normalize_music_name(query)
    if not normalized_query:
        return []

    matches: list[tuple[Path, float]] = []
    for music_directory in MUSIC_DIRECTORIES:
        if not music_directory.exists():
            continue
        for path in music_directory.iterdir():
            if not path.is_file() or path.suffix.casefold() not in SUPPORTED_AUDIO_EXTENSIONS:
                continue
            normalized_name = normalize_music_name(path.stem)
            score = SequenceMatcher(None, normalized_query, normalized_name).ratio()
            if normalized_query in normalized_name:
                score = max(score, 0.95)
            if score >= 0.45:
                matches.append((path, score))

    matches.sort(key=lambda item: (-item[1], item[0].name.casefold()))
    return matches[:limit]


def find_music_file(query: str) -> tuple[Path | None, float]:
    matches = find_music_matches(query, limit=1)
    return matches[0] if matches else (None, 0.0)


def _spotify_http_error(exc: HTTPError) -> SpotifySearchError:
    logger.error("Spotify API HTTP xatoligi: %s", exc.code)
    if exc.code in (401, 403):
        message = "Spotify Client ID yoki Client Secret noto'g'ri yoki ruxsatsiz."
    elif exc.code == 429:
        message = "Spotify qidiruv limiti oshdi. Birozdan keyin qayta urinib ko'ring."
    else:
        message = f"Spotify API so'rovi bajarilmadi (HTTP {exc.code})."
    return SpotifySearchError(message)


def _spotify_request_json(req: request.Request) -> dict:
    try:
        with request.urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise _spotify_http_error(exc) from exc
    except (URLError, TimeoutError) as exc:
        logger.error("Spotify API bilan ulanishda xatolik: %s", exc)
        raise SpotifySearchError(
            "Spotify bilan ulanib bo'lmadi. Keyinroq qayta urinib ko'ring."
        ) from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.error("Spotify API javobini o'qib bo'lmadi: %s", exc)
        raise SpotifySearchError("Spotify noto'g'ri javob qaytardi.") from exc

    if not isinstance(data, dict):
        raise SpotifySearchError("Spotify javobining formati yaroqsiz.")
    return data


def get_spotify_access_token() -> str:
    global _spotify_access_token, _spotify_token_expires_at

    if _spotify_access_token and time.monotonic() < _spotify_token_expires_at:
        return _spotify_access_token

    client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
    client_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise SpotifySearchError(
            "Spotify qidiruvi uchun .env fayliga SPOTIFY_CLIENT_ID va "
            "SPOTIFY_CLIENT_SECRET kiriting."
        )

    credentials = base64.b64encode(
        f"{client_id}:{client_secret}".encode("utf-8")
    ).decode("ascii")
    req = request.Request(
        "https://accounts.spotify.com/api/token",
        data=urlencode({"grant_type": "client_credentials"}).encode("ascii"),
        headers={
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    data = _spotify_request_json(req)
    token = data.get("access_token")
    expires_in = data.get("expires_in")
    if not isinstance(token, str) or not token or not isinstance(expires_in, int):
        raise SpotifySearchError("Spotify token javobi yaroqsiz.")

    _spotify_access_token = token
    _spotify_token_expires_at = time.monotonic() + max(expires_in - 60, 0)
    return token


def search_spotify_tracks(query: str, limit: int = 10) -> list[SpotifyTrack]:
    token = get_spotify_access_token()
    url = "https://api.spotify.com/v1/search?" + urlencode(
        {"q": query, "type": "track", "limit": min(max(limit, 1), 10)}
    )
    req = request.Request(
        url,
        headers={"Authorization": f"Bearer {token}"},
    )
    data = _spotify_request_json(req)
    track_data = data.get("tracks")
    items = track_data.get("items") if isinstance(track_data, dict) else None
    if not isinstance(items, list):
        raise SpotifySearchError("Spotify qidiruv natijalari yaroqsiz.")

    tracks = []
    for item in items:
        if not isinstance(item, dict):
            continue
        track_id = item.get("id")
        name = item.get("name")
        artists = item.get("artists")
        album_data = item.get("album")
        if not isinstance(track_id, str) or not re.fullmatch(r"[A-Za-z0-9]+", track_id):
            continue
        if not isinstance(name, str) or not isinstance(artists, list):
            continue
        artist_names = [
            artist.get("name")
            for artist in artists
            if isinstance(artist, dict) and isinstance(artist.get("name"), str)
        ]
        album = (
            album_data.get("name", "")
            if isinstance(album_data, dict)
            else ""
        )
        tracks.append(
            SpotifyTrack(
                name=name,
                artists=", ".join(artist_names) or "Ijrochi ko'rsatilmagan",
                album=album if isinstance(album, str) else "",
                url=f"https://open.spotify.com/track/{track_id}",
            )
        )
    return tracks


async def send_music(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    message = update.message
    if message is None:
        return False

    query = " ".join(context.args).strip() if context.args else ""
    if not query and message.text and not message.text.startswith("/"):
        query = message.text.strip()
    if not query:
        await message.reply_text("Qo'shiq nomini kiriting. Masalan: /song Yalli")
        return True

    intent_removed = MUSIC_INTENT.sub(" ", query)
    intent_removed = MUSIC_ACTION_WORDS.sub(" ", intent_removed)
    search_query = " ".join(intent_removed.split()).strip() or query

    matches = find_music_matches(search_query)
    if not matches:
        spotify_search_url = (
            "https://open.spotify.com/search/" + quote(search_query, safe="")
        )
        try:
            async with show_chat_action(context, message.chat_id):
                spotify_tracks = await asyncio.to_thread(
                    search_spotify_tracks,
                    search_query,
                )
        except SpotifySearchError as exc:
            await message.reply_text(
                f"{exc}\nYoki Spotify'da qidiruvni oching:",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Spotify'da qidirish", url=spotify_search_url)]]
                ),
            )
            return True

        if not spotify_tracks:
            await message.reply_text(
                "Spotify katalogidan mos qo'shiq topilmadi.",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Spotify'da qidirish", url=spotify_search_url)]]
                ),
            )
            return True

        buttons = [
            InlineKeyboardButton(str(index), url=track.url)
            for index, track in enumerate(spotify_tracks, start=1)
        ]
        keyboard = [buttons[index : index + 5] for index in range(0, len(buttons), 5)]
        track_list = "\n".join(
            f"{index}. {track.name} — {track.artists}"
            + (f" · {track.album}" if track.album else "")
            for index, track in enumerate(spotify_tracks, start=1)
        )
        await message.reply_text(
            f"Spotify katalogidagi natijalar:\n{track_list}\n\n"
            "Raqamni bosib trekni Spotify'da oching.",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return True

    search_token = secrets.token_hex(4)
    context.chat_data["music_search"] = {
        "token": search_token,
        "files": [f"{path.parent.name}|{path.name}" for path, _ in matches],
    }
    buttons = [
        InlineKeyboardButton(
            str(index + 1),
            callback_data=f"music:{search_token}:{index}",
        )
        for index in range(len(matches))
    ]
    keyboard = [buttons[index : index + 5] for index in range(0, len(buttons), 5)]
    song_list = "\n".join(
        f"{index}. {path.stem}"
        for index, (path, _) in enumerate(matches, start=1)
    )
    await message.reply_text(
        f"Topilgan qo'shiqlar:\n{song_list}\n\nYuborish uchun raqamini bosing.",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return True


async def select_music(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    callback = update.callback_query
    if callback is None:
        return
    await callback.answer()

    message = callback.message
    if not isinstance(message, Message):
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 3 or parts[0] != "music":
        await message.reply_text("Qo'shiq tanlash tugmasi yaroqsiz.")
        return

    search = context.chat_data.get("music_search")
    if not isinstance(search, dict) or search.get("token") != parts[1]:
        await message.reply_text("Bu qidiruv eskirgan. Qo'shiqni qayta qidiring.")
        return
    files = search.get("files")
    if not isinstance(files, list):
        await message.reply_text("Qidiruv natijalari topilmadi. Qayta qidiring.")
        return
    try:
        index = int(parts[2])
    except ValueError:
        await message.reply_text("Qo'shiq tanlash tugmasi yaroqsiz.")
        return
    if not 0 <= index < len(files):
        await message.reply_text("Tanlangan qo'shiq ro'yxatda yo'q.")
        return

    file_entry = files[index]
    if not isinstance(file_entry, str) or "|" not in file_entry:
        await message.reply_text("Tanlangan qo'shiq fayli yaroqsiz.")
        return
    directory_name, filename = file_entry.split("|", 1)
    if (
        directory_name not in {MUSIC_DIRECTORY.name, LEGACY_MUSIC_DIRECTORY.name}
        or Path(filename).name != filename
    ):
        await message.reply_text("Tanlangan qo'shiq fayli yaroqsiz.")
        return
    music_file = PROJECT_DIRECTORY / directory_name / filename
    if not music_file.is_file() or music_file.suffix.casefold() not in SUPPORTED_AUDIO_EXTENSIONS:
        await message.reply_text("Bu qo'shiq fayli endi mavjud emas.")
        return
    if music_file.stat().st_size > 50 * 1024 * 1024:
        await message.reply_text("Qo'shiq hajmi Telegram uchun 50 MB dan oshmasligi kerak.")
        return

    try:
        await message.reply_audio(
            audio=InputFile(music_file, filename=music_file.name),
            title=music_file.stem,
            caption="",
        )
    except TelegramError as exc:
        logger.error("Tanlangan qo'shiqni Telegramga yuborib bo'lmadi: %s", exc)
        await message.reply_text("Qo'shiqni yuborib bo'lmadi. Keyinroq qayta urinib ko'ring.")


async def song_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send_music(update, context)


async def image_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return

    prompt = " ".join(context.args).strip()
    if not prompt:
        await message.reply_text(
            "Rasm tavsifini yozing. Masalan: /image Tog'lar orasidagi ko'l manzarasi"
        )
        return
    if len(prompt) > MAX_QUESTION_LENGTH:
        await message.reply_text(
            f"Rasm tavsifi {MAX_QUESTION_LENGTH} belgidan qisqa bo'lishi kerak."
        )
        return

    status_message = await message.reply_text("🎨 Rasm yaratilmoqda, biroz kuting...")
    try:
        image_data, media_type = await asyncio.to_thread(generate_image, prompt)
    except ImageGenerationError as exc:
        await status_message.edit_text(str(exc))
        return

    extension = {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
        "image/gif": "gif",
        "image/svg+xml": "svg",
    }.get(media_type, "img")
    filename = f"generated-image.{extension}"
    caption = prompt[:1024]
    try:
        if (
            media_type in {"image/jpeg", "image/png"}
            and len(image_data) <= MAX_IMAGE_SIZE_BYTES
        ):
            await message.reply_photo(
                photo=InputFile(image_data, filename=filename),
                caption=caption,
            )
        else:
            await message.reply_document(
                document=InputFile(image_data, filename=filename),
                caption=caption,
            )
    except TelegramError as exc:
        logger.error("Yaratilgan rasmni Telegramga yuborib bo'lmadi: %s", exc)
        await status_message.edit_text(
            "Rasm yaratildi, ammo Telegramga yuborilmadi. Keyinroq qayta urinib ko'ring."
        )
        return

    try:
        await status_message.delete()
    except TelegramError as exc:
        logger.warning("Rasm tayyorlash xabarini o'chirib bo'lmadi: %s", exc)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "Salom! Mening ismim Alisher. Sizga qanday yordam bera olaman? "
            "Xohlagan savolingizni bering. Agar boshqa savollaringiz bo'lsa, "
            "@Alisher2133 profiliga yozing."
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "Istalgan mavzuda savol bering yoki rasm yuboring. Ob-havo uchun "
            "/weather Toshkent buyrug'ini yuboring yoki shahar nomi bilan "
            "ob-havoni so'rang. MP3 qo'shiq uchun /song qo'shiq nomi yoki "
            "/spotify qo'shiq nomi "
            "buyrug'ini yuboring. Rasm yaratish uchun /image tavsif buyrug'ini "
            "yuboring."
        )


async def weather_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return
    if not context.args:
        await update.message.reply_text(
            "Shahar nomini kiriting. Masalan: /weather Toshkent"
        )
        return

    history = await load_conversation_history(
        context.chat_data, update.message.chat_id
    )
    async with show_chat_action(context, update.message.chat_id):
        status_message = await reply_text_with_retry(update.message, "Yozmoqda...")
        answer = await asyncio.to_thread(get_weather, " ".join(context.args))
    user_text = f"Ob-havo: {' '.join(context.args)}"
    await finish_status_reply(
        status_message,
        update.message,
        format_answer_for_telegram(answer),
        parse_mode="HTML",
    )
    await remember_turn(
        context.chat_data, update.message.chat_id, user_text, answer, history
    )


async def answer_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None or message.text is None:
        return

    logger.info("Text message received")
    question = message.text.strip()
    if not question:
        await message.reply_text("Iltimos, savolingizni yozing.")
        return
    if len(question) > MAX_QUESTION_LENGTH:
        await message.reply_text(
            f"Savol juda uzun. Iltimos, {MAX_QUESTION_LENGTH} belgidan qisqaroq yuboring."
        )
        return

    if MUSIC_INTENT.search(question):
        await send_music(update, context)
        return

    music_file, music_score = find_music_file(question)
    if music_file is not None and music_score >= 0.82:
        await send_music(update, context)
        return

    if NAME_INTENT.search(question):
        answer = "Mening ismim Alisher."
        await reply_text_with_retry(
            message, format_answer_for_telegram(answer), parse_mode="HTML"
        )
        history = await load_conversation_history(context.chat_data, message.chat_id)
        await remember_turn(
            context.chat_data, message.chat_id, question, answer, history
        )
        return

    if JOKE_INTENT.search(question):
        answer = choose_local_joke(context.chat_data)
        await reply_text_with_retry(
            message, format_answer_for_telegram(answer), parse_mode="HTML"
        )
        history = await load_conversation_history(context.chat_data, message.chat_id)
        await remember_turn(
            context.chat_data, message.chat_id, question, answer, history
        )
        return

    async with show_chat_action(context, message.chat_id):
        history = await load_conversation_history(context.chat_data, message.chat_id)
        if WEATHER_INTENT.search(question):
            city = weather_city_from_question(question)
            if not city:
                await message.reply_text(
                    "Qaysi shahar uchun ob-havo kerak? Masalan: /weather Toshkent"
                )
                return
            status_message = await reply_text_with_retry(message, "Yozmoqda...")
            answer = await asyncio.to_thread(get_weather, city)
        else:
            status_message = await reply_text_with_retry(message, "Yozmoqda...")
            answer = await asyncio.to_thread(ask_openrouter, question, history=history)
    await finish_status_reply(
        status_message,
        message,
        format_answer_for_telegram(answer),
        parse_mode="HTML",
    )
    await remember_turn(
        context.chat_data, message.chat_id, question, answer, history
    )


async def answer_image(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return

    if message.photo:
        image = message.photo[-1]
        file_id = image.file_id
        file_size = image.file_size
        mime_type = "image/jpeg"
    elif message.document:
        image = message.document
        file_id = image.file_id
        file_size = image.file_size
        mime_type = image.mime_type or ""
        if mime_type not in SUPPORTED_IMAGE_MIME_TYPES:
            await message.reply_text(
                "JPEG, PNG, WebP yoki GIF formatidagi rasm yuboring."
            )
            return
    else:
        return

    if file_size is not None and file_size > MAX_IMAGE_SIZE_BYTES:
        await message.reply_text("Rasm hajmi 10 MB dan oshmasligi kerak.")
        return

    try:
        telegram_file = await context.bot.get_file(file_id)
        image_data = bytes(await telegram_file.download_as_bytearray())
    except TelegramError as exc:
        logger.error("Telegramdan rasmni yuklab bo'lmadi: %s", exc)
        await message.reply_text("Rasmni yuklab bo'lmadi. Qayta urinib ko'ring.")
        return

    if len(image_data) > MAX_IMAGE_SIZE_BYTES:
        await message.reply_text("Rasm hajmi 10 MB dan oshmasligi kerak.")
        return

    question = (message.caption or "").strip()
    if not question:
        question = "Rasmda nima borligini o'zbek tilida tushuntirib bering."
    elif len(question) > MAX_QUESTION_LENGTH:
        await message.reply_text(
            f"Rasm izohi {MAX_QUESTION_LENGTH} belgidan qisqa bo'lishi kerak."
        )
        return

    async with show_chat_action(context, message.chat_id):
        history = await load_conversation_history(context.chat_data, message.chat_id)
        status_message = await reply_text_with_retry(message, "Yozmoqda...")
        answer = await asyncio.to_thread(
            ask_openrouter,
            question,
            image_data,
            mime_type,
            history,
        )
    await finish_status_reply(
        status_message,
        message,
        format_answer_for_telegram(answer),
        parse_mode="HTML",
    )
    await remember_turn(
        context.chat_data,
        message.chat_id,
        f"[Rasm yuborildi] {question}",
        answer,
        history,
    )


async def answer_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None or message.voice is None:
        return

    voice = message.voice
    if voice.file_size is not None and voice.file_size > MAX_VOICE_SIZE_BYTES:
        await message.reply_text("Ovozli xabar hajmi 20 MB dan oshmasligi kerak.")
        return

    try:
        telegram_file = await context.bot.get_file(voice.file_id)
        audio_data = bytes(await telegram_file.download_as_bytearray())
    except TelegramError as exc:
        logger.error("Telegramdan ovozli xabarni yuklab bo'lmadi: %s", exc)
        await message.reply_text("Ovozli xabarni yuklab bo'lmadi. Qayta urinib ko'ring.")
        return

    if len(audio_data) > MAX_VOICE_SIZE_BYTES:
        await message.reply_text("Ovozli xabar hajmi 20 MB dan oshmasligi kerak.")
        return

    try:
        async with show_chat_action(context, message.chat_id):
            transcript = await asyncio.to_thread(
                transcribe_voice, audio_data, voice.mime_type or "audio/ogg"
            )
    except VoiceTranscriptionError as exc:
        logger.warning("Ovozli xabarni matnga aylantirib bo'lmadi: %s", exc)
        await message.reply_text(str(exc))
        return

    caption = (message.caption or "").strip()
    question = transcript
    if caption:
        question = f"{transcript}\n\nQo'shimcha izoh: {caption}"
    if len(question) > MAX_QUESTION_LENGTH:
        await message.reply_text(
            "Ovozli xabar juda uzun. Iltimos, qisqaroq qilib yuboring."
        )
        return

    async with show_chat_action(context, message.chat_id):
        history = await load_conversation_history(context.chat_data, message.chat_id)
        status_message = await reply_text_with_retry(message, "Yozmoqda...")
        answer = await asyncio.to_thread(ask_openrouter, question, history=history)
    await finish_status_reply(
        status_message,
        message,
        format_answer_for_telegram(answer),
        parse_mode="HTML",
    )
    await remember_turn(
        context.chat_data, message.chat_id, question, answer, history
    )


async def log_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Xabarni qayta ishlashda xatolik yuz berdi", exc_info=context.error)
    if not isinstance(update, Update) or update.effective_message is None:
        return

    if isinstance(context.error, ConversationStorageError):
        error_message = (
            "Suhbat tarixini saqlashda muammo yuz berdi. Iltimos, xabarni qayta yuboring."
        )
    else:
        error_message = (
            "Xabarni qayta ishlashda xatolik yuz berdi. Iltimos, qayta urinib ko'ring."
        )
    await reply_text_with_retry(update.effective_message, error_message)


def acquire_single_instance() -> BinaryIO:
    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not telegram_token:
        raise SystemExit(".env faylida TELEGRAM_BOT_TOKEN qiymatini to'ldiring.")

    token_id = hashlib.sha256(telegram_token.encode("utf-8")).hexdigest()[:16]
    lock_path = Path(tempfile.gettempdir()) / f"alisher-ai-{token_id}.lock"
    lock_file = lock_path.open("a+b")
    lock_file.seek(0, os.SEEK_END)
    if lock_file.tell() == 0:
        lock_file.write(b"\0")
        lock_file.flush()
    lock_file.seek(0)

    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        lock_file.close()
        raise SystemExit(
            "Bu Telegram bot allaqachon ishga tushgan; ikkinchi nusxa ochilmadi."
        ) from exc

    return lock_file


def build_application() -> Application:
    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not telegram_token:
        raise SystemExit(".env faylida TELEGRAM_BOT_TOKEN qiymatini to'ldiring.")
    if not re.match(r"^\d+:[A-Za-z0-9_-]+$", telegram_token):
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN noto'g'ri formatda. BotFather tokenini kiriting."
        )

    application = (
        Application.builder()
        .token(telegram_token)
        .proxy(PYTHONANYWHERE_PROXY_URL)
        .get_updates_proxy(PYTHONANYWHERE_PROXY_URL)
        .request(
            HTTPXRequest(
                proxy=PYTHONANYWHERE_PROXY_URL,
                connection_pool_size=8,
                connect_timeout=60,
                read_timeout=90,
                write_timeout=60,
                pool_timeout=20,
            )
        )
        .get_updates_request(
            HTTPXRequest(
                proxy=PYTHONANYWHERE_PROXY_URL,
                connection_pool_size=1,
                connect_timeout=20,
                read_timeout=30,
                write_timeout=30,
                pool_timeout=10,
            )
        )
        .build()
    )
    application.add_error_handler(log_error)
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("weather", weather_command))
    application.add_handler(CommandHandler(["song", "spotify"], song_command))
    application.add_handler(CommandHandler(["image", "imagine"], image_command))
    application.add_handler(CallbackQueryHandler(select_music, pattern=r"^music:"))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, answer_question)
    )
    application.add_handler(
        MessageHandler(filters.PHOTO | filters.Document.IMAGE, answer_image)
    )
    application.add_handler(
        MessageHandler(filters.VOICE, answer_voice)
    )
    return application


def main() -> None:
    instance_lock = acquire_single_instance()
    try:
        application = build_application()
        logger.info("Bot ishga tushdi, Telegram xabarlari kutilmoqda")
        application.run_polling(timeout=10)
    finally:
        instance_lock.close()


if __name__ == "__main__":
    main()
