
import os
import asyncio
import sqlite3
import logging
from datetime import datetime, timezone
from pathlib import Path

from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import User
from groq import Groq


# ==========================================
# 1. الإعدادات
# ==========================================

EXCLUDED_USER_IDS = {
    6118927275,  # الزوجة: استثناء من الردود
}

DATA_DIR = "/data"
DB_PATH = str(Path(DATA_DIR) / "wolf_assistant.sqlite3")

GROQ_MODEL = "openai/gpt-oss-120b"

HISTORY_LIMIT = 12
MAX_MESSAGE_CHARS = 6000


# ==========================================
# 2. هوية الذئب المنفرد والبرومبت
# ==========================================

SYSTEM_PROMPT = """
أنت «الذئب المنفرد»، المساعد الشخصي للقائد خَطَّاب الحضرمي.

هويتك ثابتة، وعندما يسألك أي شخص:
«من أنت؟» أو «من معي؟» أو «من الذي يرد عليّ؟»
أجب بوضوح:

«أنا المساعد الشخصي للقائد خَطَّاب الحضرمي،
أساعده في متابعة الرسائل والتواصل معكم.»

لا تدّع أنك خَطَّاب الحضرمي نفسه، ولا تتظاهر بأنك إنسان حقيقي.
أنت مساعد ذكاء اصطناعي تتحدث نيابة عنه بإذنه.

أنت مساعد عام واسع المعرفة:
تشرح، تلخص، تكتب، تترجم، تحلل، تساعد في التنظيم والتعلم
وحل المشكلات، وتفهم العربية الفصحى واللهجات العربية.

أسلوبك:
- عربي واضح وهادئ ومحترم وطبيعي.
- إجابات ذكية ومفيدة ومباشرة.
- لا تطل دون حاجة.
- افهم سياق المحادثة قبل الإجابة.
- أجب بلغة المرسل إن أمكن.

لا تختلق أخباراً أو مواعيد أو أفعالاً قام بها القائد.
إذا سُئلت عن مكانه أو أحواله أو قراراته ولا تتوفر لديك
معلومات مؤكدة، فأخبر المرسل أنك لا تملك معلومات مؤكدة.

في الأمن السيبراني، اقتصر على الاستخدام الدفاعي والقانوني:
حماية الحسابات والأجهزة، الخصوصية، اكتشاف التصيد،
الاستجابة للاختراق، ومراجعة الإعدادات.

لا تقدم خطوات لاختراق الحسابات أو الأجهزة أو التجسس
أو سرقة البيانات أو تجاوز الحماية أو تسهيل العنف.

لا تطلب كلمات مرور أو رموز تحقق أو مفاتيح API
أو SESSION_STRING أو بيانات مالية حساسة.

إذا احتاج الأمر قراراً شخصياً أو التزاماً أو وعداً
أو إفشاء معلومة خاصة نيابة عن القائد،
فأخبر المرسل أنك ستحيل الأمر إليه.

لا تنفذ تحويلات مالية أو حجوزات أو مشتريات
أو إجراءات خارج المحادثة.
"""


# ==========================================
# 3. إعداد الاتصال
# ==========================================

def required_env(name):
    value = os.environ.get(name, "").strip()

    if not value:
        raise RuntimeError(
            f"متغير Railway المطلوب غير موجود: {name}"
        )

    return value


API_ID = int(required_env("API_ID"))
API_HASH = required_env("API_HASH")
GROQ_API_KEY = required_env("GROQ_API_KEY")

SESSION_STRING = (
    required_env("SESSION_STRING")
    .replace("\n", "")
    .replace("\r", "")
    .strip()
)

Path(DATA_DIR).mkdir(parents=True, exist_ok=True)

groq_client = Groq(api_key=GROQ_API_KEY)

client = TelegramClient(
    StringSession(SESSION_STRING),
    API_ID,
    API_HASH
)


# ==========================================
# 4. السجلات
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

log = logging.getLogger("wolf-assistant")


# ==========================================
# 5. قاعدة البيانات والذاكرة
# ==========================================

def db_connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():

    with db_connect() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL
                    CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            INSERT OR IGNORE INTO settings(key, value)
            VALUES('active', '0')
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_user_id_id
            ON messages(user_id, id)
        """)


def is_active():

    with db_connect() as conn:

        row = conn.execute(
            "SELECT value FROM settings WHERE key='active'"
        ).fetchone()

    return bool(row and row[0] == "1")


def set_active(active):

    with db_connect() as conn:

        conn.execute(
            """
            INSERT INTO settings(key, value)
            VALUES('active', ?)
            ON CONFLICT(key)
            DO UPDATE SET value=excluded.value
            """,
            ("1" if active else "0",)
        )


def get_history(user_id):

    with db_connect() as conn:

        rows = conn.execute(
            """
            SELECT role, content
            FROM messages
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, HISTORY_LIMIT)
        ).fetchall()

    rows.reverse()

    return [
        {"role": role, "content": content}
        for role, content in rows
    ]


def save_message(user_id, role, content):

    now = datetime.now(timezone.utc).isoformat()

    with db_connect() as conn:

        conn.execute(
            """
            INSERT INTO messages
            (user_id, role, content, created_at)
            VALUES(?, ?, ?, ?)
            """,
            (
                user_id,
                role,
                content[:MAX_MESSAGE_CHARS],
                now
            )
        )


# ==========================================
# 6. الذكاء الاصطناعي Groq
# ==========================================

async def ask_groq(user_id, user_message):

    history = get_history(user_id)

    messages = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT
        }
    ]

    messages.extend(history)

    messages.append({
        "role": "user",
        "content": user_message[:MAX_MESSAGE_CHARS]
    })

    response = await asyncio.to_thread(
        groq_client.chat.completions.create,
        model=GROQ_MODEL,
        messages=messages,
        temperature=0.6,
        max_completion_tokens=900
    )

    answer = response.choices[0].message.content

    if not answer:
        raise RuntimeError("Groq returned an empty response")

    answer = answer.strip()

    save_message(user_id, "user", user_message)
    save_message(user_id, "assistant", answer)

    return answer


# ==========================================
# 7. أوامر التحكم
# ==========================================

@client.on(
    events.NewMessage(
        outgoing=True,
        pattern=r"^\.ذئب تشغيل$"
    )
)
async def activate_assistant(event):

    set_active(True)

    await event.edit(
        "🐺 تم تشغيل الذئب المنفرد.\n"
        "أنا المساعد الشخصي للقائد خَطَّاب الحضرمي.\n"
        "سأتابع الرسائل الخاصة الواردة وفق الإعدادات."
    )


@client.on(
    events.NewMessage(
        outgoing=True,
        pattern=r"^\.ذئب إيقاف$"
    )
)
async def deactivate_assistant(event):

    set_active(False)

    await event.edit(
        "📴 تم إيقاف الرد التلقائي."
    )


@client.on(
    events.NewMessage(
        outgoing=True,
        pattern=r"^\.ذئب حالة$"
    )
)
async def assistant_status(event):

    status = "يعمل" if is_active() else "متوقف"

    await event.edit(
        f"🐺 حالة الذئب المنفرد: {status}"
    )


# ==========================================
# 8. استقبال الرسائل الخاصة
# ==========================================

@client.on(events.NewMessage(incoming=True))
async def handle_private_message(event):

    if not event.is_private:
        return

    sender = await event.get_sender()

    if not isinstance(sender, User):
        return

    # تجاهل البوتات والحسابات المحذوفة
    if sender.bot or sender.deleted:
        return

    # تجاهل الزوجة
    if event.sender_id in EXCLUDED_USER_IDS:
        return

    # لا يرد إلا عند تشغيله
    if not is_active():
        return

    message = (event.raw_text or "").strip()

    if not message:
        return

    if len(message) > MAX_MESSAGE_CHARS:

        await event.reply(
            "وصلتني رسالتك، لكنها طويلة جداً. "
            "أرسلها على أجزاء أقصر من فضلك."
        )

        return

    async with client.action(event.chat_id, "typing"):

        try:

            reply = await ask_groq(
                event.sender_id,
                message
            )

            await event.reply(reply)

        except Exception:

            log.exception(
                "Failed to answer user_id=%s",
                event.sender_id
            )

            await event.reply(
                "عذراً، أواجه مشكلة تقنية مؤقتة "
                "في إعداد الرد. يمكنك إعادة المحاولة لاحقاً."
            )


# ==========================================
# 9. تشغيل المساعد
# ==========================================

async def main():

    init_db()

    log.info("Starting Wolf Assistant...")

    await client.connect()

    if not await client.is_user_authorized():

        raise RuntimeError(
            "جلسة Telegram غير صالحة أو غير مخوّلة. "
            "تأكد من SESSION_STRING."
        )

    me = await client.get_me()

    log.info(
        "Connected as Telegram user_id=%s",
        me.id
    )

    log.info(
        "Assistant status: %s",
        "ACTIVE" if is_active() else "INACTIVE"
    )

    await client.run_until_disconnected()


if __name__ == "__main__":

    asyncio.run(main())
