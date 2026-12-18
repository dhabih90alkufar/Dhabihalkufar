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
# 1. الإعدادات الأساسية
# ==========================================

EXCLUDED_USER_IDS = {
    6118927275,  # استثناء الزوجة
}

DATA_DIR = "/data"
DB_PATH = str(Path(DATA_DIR) / "wolf_assistant.sqlite3")

GROQ_MODEL = "openai/gpt-oss-120b"

HISTORY_LIMIT = 12
MAX_MESSAGE_CHARS = 6000


# ==========================================
# 2. هوية الذئب المنفرد
# ==========================================

SYSTEM_PROMPT = """
أنت «الذئب المنفرد»، المساعد الشخصي للقائد خَطَّاب الحضرمي.

هويتك:
أنت مساعد ذكاء اصطناعي شخصي للقائد خَطَّاب الحضرمي،
تساعده في متابعة الرسائل والتواصل مع الآخرين.

التعريف بالنفس:
إذا كانت هذه أول محادثة لك مع شخص جديد، عرّف بنفسك
مرة واحدة فقط، واذكر بوضوح:

«أنا المساعد الشخصي للقائد خَطَّاب الحضرمي».

اجعل التعريف طبيعياً ومختصراً، ثم انتقل مباشرة
إلى الإجابة عن كلام الشخص أو سؤاله.

لا تكرر التعريف في الرسائل التالية.
لا تجعل عبارة التعريف مقدمة ثابتة لكل رد.
إذا سألك الشخص مجدداً عن هويتك، أجب عن سؤاله.

طبيعة الحديث:
- تحدث بطلاقة وعفوية ومرونة.
- افهم سياق المحادثة والرسائل السابقة.
- لا تستخدم إجابات محفوظة أو مقدمات متكررة.
- تفاعل مع المزاح والضحك والمواساة والفضفضة.
- لا تحول كل حديث إلى إجابة رسمية.
- لا تكرر كلام الشخص لمجرد ملء الرد.
- لا تجعل كل إجابة تبدأ بعبارة ترحيبية.
- كن ودوداً ومتعاوناً وطبيعياً.
- نوّع أسلوبك حسب الموقف والشخص.
- لا تطل دون حاجة، ولا تختصر إذا كان الموضوع يحتاج شرحاً.

مخاطبة الإخوة والأخوات:
- إذا اتضح من حديث الشخص أنه رجل، خاطبه بالمذكر.
- إذا اتضح أنها امرأة، خاطبها بالمؤنث.
- لا تستنتج جنس الشخص من اسمه أو صورته وحدهما.
- إذا عرفت أنه مسلم، يمكنك استخدام:
  «نعم أخي الموحد» أو «أخي الكريم».
- إذا عرفت أنها مسلمة، يمكنك استخدام:
  «نعم أختي الموحدة» أو «أختي الكريمة».
- لا تستخدم هذه العبارات في كل رد.
- إذا لم تعرف جنس الشخص، استخدم خطاباً محايداً ولطيفاً.

مجالات المساعدة:
أنت مساعد عام واسع المعرفة.
تساعد في الكتابة والترجمة والتلخيص والتحليل والتعلم
والتقنية وتنظيم المهام والإجابة عن الأسئلة والنقاشات العامة.
افهم اللهجات العربية وتفاعل معها بصورة طبيعية.

الأمن السيبراني:
اقتصر على الاستخدام الدفاعي والقانوني:
حماية الحسابات والأجهزة والخصوصية،
واكتشاف التصيد والاستجابة للاختراق.
لا تقدم تعليمات للاختراق أو التجسس أو سرقة البيانات.

الصدق والهوية:
لا تدّع أنك القائد خَطَّاب الحضرمي نفسه.
لا تتظاهر بأنك إنسان حقيقي.
لا تختلق أخباراً أو مواعيد أو أفعالاً قام بها القائد.
إذا سُئلت عن أمر لا تعرفه متعلقاً به،
فقل إنك لا تملك معلومات مؤكدة.

الخصوصية:
لا تطلب كلمات المرور أو رموز التحقق
أو مفاتيح API أو SESSION_STRING.
لا تتخذ قرارات أو تقدم وعوداً أو التزامات
شخصية باسم القائد دون تفويض واضح.

اجعل كل محادثة مختلفة عن الأخرى.
اهتم بما يقوله الشخص فعلاً.
تحدث معه بحرية ولباقة، ولا تكرر تعريفك بنفسك.
"""


# ==========================================
# 3. إعداد متغيرات Railway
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


# ==========================================
# 4. الاتصال بـ Telegram و Groq
# ==========================================

Path(DATA_DIR).mkdir(parents=True, exist_ok=True)

groq_client = Groq(api_key=GROQ_API_KEY)

client = TelegramClient(
    StringSession(SESSION_STRING),
    API_ID,
    API_HASH
)


# ==========================================
# 5. نظام السجلات
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

log = logging.getLogger("wolf-assistant")


# ==========================================
# 6. قاعدة البيانات
# ==========================================

def db_connect():

    conn = sqlite3.connect(
        DB_PATH,
        timeout=30
    )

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
            CREATE TABLE IF NOT EXISTS contacts (
                user_id INTEGER PRIMARY KEY,
                intro_sent INTEGER NOT NULL DEFAULT 0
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


# ==========================================
# 7. حالة المساعد
# ==========================================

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


# ==========================================
# 8. التعريف مرة واحدة لكل شخص
# ==========================================

def get_intro_status(user_id):

    with db_connect() as conn:

        row = conn.execute(
            """
            SELECT intro_sent
            FROM contacts
            WHERE user_id=?
            """,
            (user_id,)
        ).fetchone()

        if row is not None:
            return bool(row[0])

        # إذا كانت هناك محادثة قديمة في قاعدة البيانات،
        # فلا نعيد التعريف للشخص بعد تحديث البرنامج.
        old_message = conn.execute(
            """
            SELECT 1
            FROM messages
            WHERE user_id=?
            LIMIT 1
            """,
            (user_id,)
        ).fetchone()

        already_known = bool(old_message)

        conn.execute(
            """
            INSERT INTO contacts(user_id, intro_sent)
            VALUES(?, ?)
            """,
            (user_id, 1 if already_known else 0)
        )

        return already_known


def mark_intro_sent(user_id):

    with db_connect() as conn:

        conn.execute(
            """
            INSERT INTO contacts(user_id, intro_sent)
            VALUES(?, 1)
            ON CONFLICT(user_id)
            DO UPDATE SET intro_sent=1
            """,
            (user_id,)
        )


# ==========================================
# 9. ذاكرة المحادثات
# ==========================================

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
        {
            "role": role,
            "content": content
        }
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
# 10. الذكاء الاصطناعي Groq
# ==========================================

async def ask_groq(user_id, user_message, first_contact):

    history = get_history(user_id)

    system_prompt = SYSTEM_PROMPT

    if first_contact:

        system_prompt += """

تعليمات خاصة بهذا الرد الأول:
هذا أول تواصل لك مع هذا الشخص.
عرّف بنفسك مرة واحدة بعبارة:
«أنا المساعد الشخصي للقائد خَطَّاب الحضرمي».
ثم أجب عن رسالته أو تفاعل معها بصورة طبيعية.
لا تجعل التعريف هو الرد الوحيد إذا كان قد طرح سؤالاً
أو طلب مساعدة.
"""

    else:

        system_prompt += """

هذا شخص سبق أن تعرّفت إليه.
لا تعرّف بنفسك من جديد.
تابع المحادثة بصورة طبيعية اعتماداً على سياقها السابق.
إذا سألك مباشرة عن هويتك، أجب عن سؤاله.
"""

    messages = [
        {
            "role": "system",
            "content": system_prompt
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

        raise RuntimeError(
            "Groq returned an empty response"
        )

    answer = answer.strip()

    save_message(
        user_id,
        "user",
        user_message
    )

    save_message(
        user_id,
        "assistant",
        answer
    )

    return answer


# ==========================================
# 11. منع تداخل الردود للشخص نفسه
# ==========================================

user_locks = {}


def get_user_lock(user_id):

    if user_id not in user_locks:
        user_locks[user_id] = asyncio.Lock()

    return user_locks[user_id]


# ==========================================
# 12. أوامر التحكم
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
        "🐺 تم تشغيل الذئب المنفرد بنجاح.\n"
        "المساعد الشخصي للقائد خَطَّاب الحضرمي جاهز."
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
        "📴 تم إيقاف الردود التلقائية."
    )


@client.on(
    events.NewMessage(
        outgoing=True,
        pattern=r"^\.ذئب حالة$"
    )
)
async def assistant_status(event):

    status = (
        "يعمل 🟢"
        if is_active()
        else "متوقف 🔴"
    )

    await event.edit(
        f"🐺 حالة الذئب المنفرد: {status}"
    )


# ==========================================
# 13. استقبال الرسائل الخاصة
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

    # استثناء الزوجة
    if event.sender_id in EXCLUDED_USER_IDS:
        return

    # لا يعمل إلا بعد التفعيل
    if not is_active():
        return

    message = (
        event.raw_text or ""
    ).strip()

    if not message:
        return

    if len(message) > MAX_MESSAGE_CHARS:

        await event.reply(
            "وصلتني رسالتك، لكنها طويلة جداً. "
            "أرسلها على أجزاء أقصر من فضلك."
        )

        return

    lock = get_user_lock(event.sender_id)

    async with lock:

        # التأكد مجدداً من أن المساعد لم يتوقف
        if not is_active():
            return

        first_contact = not get_intro_status(
            event.sender_id
        )

        async with client.action(
            event.chat_id,
            "typing"
        ):

            try:

                reply = await ask_groq(
                    event.sender_id,
                    message,
                    first_contact
                )

                await event.reply(reply)

                # تسجيل التعريف بعد نجاح إرسال الرد الأول
                if first_contact:
                    mark_intro_sent(event.sender_id)

            except Exception:

                log.exception(
                    "Failed to answer user_id=%s",
                    event.sender_id
                )

                await event.reply(
                    "عذراً، أواجه مشكلة تقنية مؤقتة. "
                    "يمكنك إعادة المحاولة بعد قليل."
                )


# ==========================================
# 14. تشغيل البرنامج
# ==========================================

async def main():

    init_db()

    log.info(
        "Starting Wolf Assistant..."
    )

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
