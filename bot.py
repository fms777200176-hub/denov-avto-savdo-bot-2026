
import os
import re
import sqlite3
import logging
from datetime import datetime

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ChatPermissions,
    InputMediaPhoto,
)
from telegram.constants import ChatMemberStatus
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ChatMemberHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)

# ================== SOZLAMALAR ==================
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "8545646821"))

MAIN_CHANNEL = os.getenv("CHANNEL_ID", "@denov_avto_savdo").strip()
MAIN_CHANNEL_URL = os.getenv(
    "CHANNEL_URL", "https://t.me/denov_avto_savdo"
).strip()

POST_CHANNEL = MAIN_CHANNEL

GROUP_ID = os.getenv("GROUP_ID", "@Denov_avto_savdo_chat").strip()
GROUP_URL = os.getenv(
    "GROUP_URL", "https://t.me/Denov_avto_savdo_chat"
).strip()

INVITE_TARGET = 5
DB_PATH = os.getenv("DATABASE_PATH", "bot_data.sqlite3")
MAX_PHOTOS = 10

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("DenovAvtoSavdo")

# ================== HOLATLAR ==================
(
    MODEL, YEAR, POSITION, ENGINE, TRANSMISSION, MILEAGE,
    FUEL, COLOR, BODY, DRIVE, PAINT, PRICE, CURRENCY,
    EXTRA, LOCATION, PHONE, PHOTOS, REVIEW
) = range(18)

CANCEL_TEXT = "❌ Bekor qilish"
BACK_TEXT = "⬅️ Orqaga qaytish"
RESTART_TEXT = "🔄 Boshidan boshlash"
BOT_RESTART_TEXT = "♻️ Botni qayta ishga tushirish"

MENU_AD = "🚘 E’lon berish"
MENU_MY = "📋 Mening e’lonlarim"
MENU_INVITE = "👥 Taklif havolam"
MENU_RULES = "📜 E’lon berish shartlari"
MENU_ADMIN = "👨‍💻 Admin bilan bog‘lanish"


# ================== MA'LUMOTLAR BAZASI ==================
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                invite_link TEXT,
                invite_count INTEGER NOT NULL DEFAULT 0,
                joined_at TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS counted_joins (
                user_id INTEGER NOT NULL,
                new_member_id INTEGER NOT NULL UNIQUE,
                joined_at TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS ads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                model TEXT,
                year TEXT,
                position TEXT,
                engine TEXT,
                transmission TEXT,
                mileage TEXT,
                fuel TEXT,
                color TEXT,
                body TEXT,
                drive TEXT,
                paint TEXT,
                price TEXT,
                currency TEXT,
                extra TEXT,
                location TEXT,
                phone TEXT,
                photos TEXT,
                status TEXT DEFAULT 'draft',
                channel_message_id INTEGER,
                created_at TEXT
            )
        """)

        existing = {
            row[1]
            for row in con.execute("PRAGMA table_info(ads)").fetchall()
        }

        for column in ("engine", "transmission", "body", "drive"):
            if column not in existing:
                con.execute(
                    f"ALTER TABLE ads ADD COLUMN {column} TEXT"
                )

        con.execute("""
            CREATE TABLE IF NOT EXISTS ad_photos (
                ad_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                PRIMARY KEY (ad_id, file_id)
            )
        """)


def ensure_user(user_id):
    with db() as con:
        con.execute(
            """
            INSERT OR IGNORE INTO users(user_id, joined_at)
            VALUES(?, ?)
            """,
            (user_id, datetime.utcnow().isoformat()),
        )


def get_user(user_id):
    with db() as con:
        return con.execute(
            "SELECT * FROM users WHERE user_id=?",
            (user_id,),
        ).fetchone()


def set_invite(user_id, link):
    with db() as con:
        con.execute(
            "UPDATE users SET invite_link=? WHERE user_id=?",
            (link, user_id),
        )


def add_join(inviter_id, new_member_id):
    if inviter_id == new_member_id:
        return False

    with db() as con:
        try:
            con.execute(
                """
                INSERT INTO counted_joins(user_id, new_member_id, joined_at)
                VALUES(?,?,?)
                """,
                (
                    inviter_id,
                    new_member_id,
                    datetime.utcnow().isoformat(),
                ),
            )

            con.execute(
                """
                UPDATE users
                SET invite_count=invite_count+1
                WHERE user_id=?
                """,
                (inviter_id,),
            )
            return True

        except sqlite3.IntegrityError:
            return False


def create_ad_row(user_id, data):
    with db() as con:
        cur = con.execute("""
            INSERT INTO ads(
                user_id, model, year, position, engine, transmission,
                mileage, fuel, color, body, drive, paint, price,
                currency, extra, location, phone, status, created_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?)
        """, (
            user_id,
            data["model"],
            data["year"],
            data["position"],
            data.get("engine", "Ko‘rsatilmagan"),
            data.get("transmission", "Ko‘rsatilmagan"),
            data["mileage"],
            data["fuel"],
            data.get("color", "Ko‘rsatilmagan"),
            data.get("body", "Ko‘rsatilmagan"),
            data.get("drive", "Ko‘rsatilmagan"),
            data["paint"],
            data["price"],
            data["currency"],
            data["extra"],
            data["location"],
            data["phone"],
            datetime.utcnow().isoformat(),
        ))

        ad_id = cur.lastrowid

        for file_id in data["photos"]:
            con.execute(
                """
                INSERT OR IGNORE INTO ad_photos(ad_id, file_id)
                VALUES(?,?)
                """,
                (ad_id, file_id),
            )

        return ad_id


def get_ad(ad_id):
    with db() as con:
        ad = con.execute(
            "SELECT * FROM ads WHERE id=?",
            (ad_id,),
        ).fetchone()

        photos = con.execute(
            """
            SELECT file_id FROM ad_photos
            WHERE ad_id=?
            ORDER BY rowid
            """,
            (ad_id,),
        ).fetchall()

    return ad, [p["file_id"] for p in photos]


# ================== MENYU VA TUGMALAR ==================
def main_menu():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton(MENU_AD)],
            [KeyboardButton(MENU_MY)],
            [KeyboardButton(MENU_RULES)],
            [KeyboardButton(MENU_ADMIN)],
            [KeyboardButton(BACK_TEXT), KeyboardButton(RESTART_TEXT)],
            [KeyboardButton(BOT_RESTART_TEXT)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


NAV_KEYBOARD = ReplyKeyboardMarkup(
    [
        [KeyboardButton(BACK_TEXT), KeyboardButton(RESTART_TEXT)],
        [KeyboardButton(BOT_RESTART_TEXT)],
    ],
    resize_keyboard=True,
    is_persistent=True,
)


def rules_text():
    return (
        "📜 E’LON BERISH SHARTLARI\n\n"
        "✅ Asosiy kanalga obuna bo‘ling.\n"
        "🚘 E’lon joylashtirish bepul.\n"
        "🛡 E’lon avval administrator tekshiruvidan o‘tadi.\n"
        "📸 Davlat raqamini yashirmoqchi bo‘lsangiz, "
        "rasm yuborishdan oldin uni berkitib qo‘ying.\n"
        "⚠️ Faqat to‘g‘ri ma’lumot yuboring."
    )


def access_buttons():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "📢 Kanalga obuna bo‘lish",
                url=MAIN_CHANNEL_URL,
            )
        ],
        [
            InlineKeyboardButton(
                "💬 Muhokama guruhiga kirish",
                url=GROUP_URL,
            )
        ],
        [
            InlineKeyboardButton(
                "🔄 Qayta tekshirish",
                callback_data="check_access",
            )
        ],
    ])


# ================== OBUNANI TEKSHIRISH ==================
async def is_subscribed(bot, user_id):
    try:
        member = await bot.get_chat_member(MAIN_CHANNEL, user_id)
        return member.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
        )
    except TelegramError as e:
        log.warning("Kanal obunasi tekshirilmadi: %s", e)
        return False


async def has_access(bot, user_id):
    subscribed = await is_subscribed(bot, user_id)
    return subscribed, True


async def show_gate(update, context, greeting=False):
    user_id = update.effective_user.id
    ensure_user(user_id)

    subscribed, _ = await has_access(context.bot, user_id)

    greeting_text = ""
    if greeting:
        greeting_text = (
            f"👋 Assalomu alaykum, "
            f"{update.effective_user.first_name}!\n"
            "Denov Avto Savdo botiga xush kelibsiz! 🚘❤️‍🔥\n\n"
            "🚗 Avtomobilingizni kanalimizda bepul e’lon qiling.\n\n"
        )

    if not subscribed:
        status = (
            "📢 Avval asosiy kanalga obuna bo‘ling.\n\n"
            "Obuna bo‘lgach, “🔄 Qayta tekshirish” tugmasini bosing."
        )

        await update.effective_message.reply_text(
            greeting_text + status,
            reply_markup=access_buttons(),
        )

        await update.effective_message.reply_text(
            "Boshqaruv tugmalari:",
            reply_markup=NAV_KEYBOARD,
        )

    else:
        await update.effective_message.reply_text(
            greeting_text + "Asosiy menyudan kerakli bo‘limni tanlang 👇",
            reply_markup=main_menu(),
        )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Faqat foydalanuvchining botdagi suhbatini qayta boshlaydi.
    # Koyeb serverini qayta ishga tushirmaydi.
    context.user_data.clear()
    await show_gate(update, context, greeting=True)
    return ConversationHandler.END


async def check_access_button(update, context):
    query = update.callback_query
    await query.answer()

    ensure_user(query.from_user.id)
    subscribed, _ = await has_access(
        context.bot,
        query.from_user.id,
    )

    if subscribed:
        await query.message.reply_text(
            "🎉 Kanal obunasi tasdiqlandi! Menyudan foydalanishingiz mumkin.",
            reply_markup=main_menu(),
        )
    else:
        await query.message.reply_text(
            "❌ Kanalga obuna aniqlanmadi. Obuna bo‘ling, so‘ng qayta tekshiring.",
            reply_markup=access_buttons(),
        )
        await query.message.reply_text(
            "Boshqaruv tugmalari:",
            reply_markup=NAV_KEYBOARD,
        )


# ================== TAKLIF HAVOLASI ==================
async def get_personal_invite(update, context):
    user_id = update.effective_user.id
    ensure_user(user_id)

    user = get_user(user_id)

    if user["invite_link"]:
        link = user["invite_link"]
    else:
        try:
            invite = await context.bot.create_chat_invite_link(
                chat_id=GROUP_ID,
                name=f"taklif-{user_id}",
                creates_join_request=False,
            )
            link = invite.invite_link
            set_invite(user_id, link)

        except TelegramError as e:
            log.exception("Taklif havolasi yaratilmadi: %s", e)

            await update.effective_message.reply_text(
                "❌ Shaxsiy havola yaratilmadi. "
                "Botni muhokama guruhiga administrator qilib qo‘ying.",
                reply_markup=main_menu(),
            )
            return

    user = get_user(user_id)

    await update.effective_message.reply_text(
        f"👥 Sizning shaxsiy taklif havolangiz:\n{link}\n\n"
        f"Hisoblangan yangi a’zolar: "
        f"{user['invite_count']}/{INVITE_TARGET}\n"
        "Faqat shu havola orqali guruhga yangi kirgan a’zolar hisoblanadi.",
        reply_markup=main_menu(),
    )


def is_target_group(chat):
    if not chat:
        return False

    configured = str(GROUP_ID).strip()

    if configured.lstrip("-").isdigit():
        return chat.id == int(configured)

    username = (getattr(chat, "username", None) or "").lower()
    return username == configured.lstrip("@").lower()


def is_target_channel(chat):
    if not chat:
        return False

    configured = str(MAIN_CHANNEL).strip()

    if configured.lstrip("-").isdigit():
        return chat.id == int(configured)

    username = (getattr(chat, "username", None) or "").lower()
    return username == configured.lstrip("@").lower()


async def track_group_member(update, context):
    cm = update.chat_member

    if not cm or not is_target_group(cm.chat):
        return

    old_status = cm.old_chat_member.status
    new_status = cm.new_chat_member.status

    joined = (
        old_status in (
            ChatMemberStatus.LEFT,
            ChatMemberStatus.BANNED,
        )
        and new_status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
        )
    )

    if not joined or not cm.invite_link:
        return

    invite_link = cm.invite_link.invite_link

    with db() as con:
        inviter = con.execute(
            "SELECT user_id FROM users WHERE invite_link=?",
            (invite_link,),
        ).fetchone()

        if inviter:
            add_join(
                inviter["user_id"],
                cm.new_chat_member.user.id,
            )


# ================== GURUHDA OBUNA NAZORATI ==================
async def group_message_gate(update, context):
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not user or not chat:
        return

    if chat.type not in ("group", "supergroup"):
        return

    if not is_target_group(chat):
        return

    if user.is_bot:
        return

    try:
        subscribed = await is_subscribed(context.bot, user.id)

        if subscribed:
            return

        try:
            await message.delete()
        except TelegramError:
            pass

        await context.bot.restrict_chat_member(
            chat_id=chat.id,
            user_id=user.id,
            permissions=ChatPermissions(
                can_send_messages=False
            ),
        )

        try:
            await context.bot.send_message(
                chat_id=chat.id,
                text=(
                    f"📢 {user.mention_html()} guruhda yozish uchun avval "
                    f'<a href="{MAIN_CHANNEL_URL}">'
                    "asosiy kanalga obuna bo‘ling</a>.\n"
                    "Obuna bo‘lgach, guruhga qayta yozishingiz mumkin."
                ),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except TelegramError:
            pass

    except TelegramError as e:
        log.warning("Guruh obuna cheklovi bajarilmadi: %s", e)


async def channel_member_update(update, context):
    cm = update.chat_member

    if not cm or not is_target_channel(cm.chat):
        return

    old_status = cm.old_chat_member.status
    new_status = cm.new_chat_member.status

    now_subscribed = new_status in (
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.OWNER,
    )

    was_subscribed = old_status in (
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.OWNER,
    )

    if now_subscribed and not was_subscribed:
        try:
            await context.bot.restrict_chat_member(
                chat_id=GROUP_ID,
                user_id=cm.new_chat_member.user.id,
                permissions=ChatPermissions(
                    can_send_messages=True,
                    can_send_audios=True,
                    can_send_documents=True,
                    can_send_photos=True,
                    can_send_videos=True,
                    can_send_video_notes=True,
                    can_send_voice_notes=True,
                    can_send_polls=True,
                    can_send_other_messages=True,
                    can_add_web_page_previews=True,
                ),
            )
        except TelegramError as e:
            log.warning("Guruh cheklovi yechilmadi: %s", e)


# ================== E'LON ANKETASI ==================
def current_ad(context):
    return context.user_data.setdefault(
        "ad",
        {"photos": []},
    )


PROMPTS = {
    MODEL: "🚘 Avtomobil markasi va modelini yozing. Masalan: Chevrolet Matiz",
    YEAR: "📅 Ishlab chiqarilgan yilini yozing. Masalan: 2011",
    POSITION: "🔢 Pozitsiyasini yozing. Masalan: 1-pozitsiya yoki Standart",
    ENGINE: "⚙️ Dvigatel hajmini yozing. Masalan: 0.8 yoki 1.5",
    TRANSMISSION: "⚙️ Uzatish qutisini yozing. Masalan: Mexanika yoki Avtomat",
    MILEAGE: "🛣 Yurgan masofasini yozing. Masalan: 161 000 km",
    FUEL: "⛽️ Yoqilg‘i turini yozing. Masalan: Benzin, Gaz yoki Metan",
    COLOR: "🎨 Rangini yozing. Bilinmasa: Ko‘rsatilmagan",
    BODY: "🚗 Kuzov turini yozing. Masalan: Xetchbek, Sedan yoki Universal",
    DRIVE: "⚙️ Uzatmasini yozing. Masalan: Oldi yoki To‘liq",
    PAINT: "🎨 Kraska holatini yozing. Masalan: Toza yoki Kraskasi bor",
    PRICE: "💰 Narxini yozing. Masalan: 18 mln",
    EXTRA: "✏️ Qo‘shimcha ma’lumot yozing yoki “Yo‘q” deb yuboring.",
    LOCATION: "📍 Manzilni yozing. Masalan: Surxondaryo, Sariosiyo tumani",
    PHONE: "📞 Telefon raqamingizni yozing. Masalan: +998900722406",
    PHOTOS: (
        "🖼 Avtomobil rasmlarini yuboring. Bir nechta rasm yuborishingiz mumkin.\n"
        "Rasmlar tugagach, “Rasmlar tayyor” deb yozing."
    ),
}


PREVIOUS = {
    YEAR: MODEL,
    POSITION: YEAR,
    ENGINE: POSITION,
    TRANSMISSION: ENGINE,
    MILEAGE: TRANSMISSION,
    FUEL: MILEAGE,
    COLOR: FUEL,
    BODY: COLOR,
    DRIVE: BODY,
    PAINT: DRIVE,
    PRICE: PAINT,
    CURRENCY: PRICE,
    EXTRA: CURRENCY,
    LOCATION: EXTRA,
    PHONE: LOCATION,
    PHOTOS: PHONE,
    REVIEW: PHOTOS,
}


async def ask_step(message, context, state, extra_text=None):
    context.user_data["step"] = state
    await message.reply_text(
        extra_text or PROMPTS[state],
        reply_markup=NAV_KEYBOARD,
    )


async def begin_ad(update, context):
    user_id = update.effective_user.id
    ensure_user(user_id)

    subscribed, _ = await has_access(context.bot, user_id)

    if not subscribed:
        await show_gate(update, context)
        return ConversationHandler.END

    context.user_data["ad"] = {"photos": []}
    context.user_data.pop("pending_ad_id", None)

    await ask_step(
        update.effective_message,
        context,
        MODEL,
    )
    return MODEL


async def restart_ad(update, context):
    pending_id = context.user_data.get("pending_ad_id")

    if pending_id:
        with db() as con:
            con.execute(
                """
                UPDATE ads SET status='cancelled'
                WHERE id=? AND status='pending'
                """,
                (pending_id,),
            )

    context.user_data.pop("pending_ad_id", None)
    context.user_data["ad"] = {"photos": []}

    await ask_step(
        update.effective_message,
        context,
        MODEL,
        "🔄 Yangi e’lon boshlandi.\n\n" + PROMPTS[MODEL],
    )
    return MODEL


async def back_step(update, context):
    current = context.user_data.get("step", MODEL)

    if current == REVIEW and context.user_data.get("pending_ad_id"):
        with db() as con:
            con.execute(
                """
                UPDATE ads SET status='cancelled'
                WHERE id=? AND status='pending'
                """,
                (context.user_data["pending_ad_id"],),
            )

        context.user_data.pop("pending_ad_id", None)

    previous = PREVIOUS.get(current)

    if previous is None:
        await update.effective_message.reply_text(
            "Bu birinchi savol. Boshidan boshlash uchun tugmani bosing.",
            reply_markup=NAV_KEYBOARD,
        )
        return MODEL

    order = [
        MODEL, YEAR, POSITION, ENGINE, TRANSMISSION, MILEAGE,
        FUEL, COLOR, BODY, DRIVE, PAINT, PRICE, CURRENCY,
        EXTRA, LOCATION, PHONE, PHOTOS,
    ]

    keys = {
        MODEL: "model",
        YEAR: "year",
        POSITION: "position",
        ENGINE: "engine",
        TRANSMISSION: "transmission",
        MILEAGE: "mileage",
        FUEL: "fuel",
        COLOR: "color",
        BODY: "body",
        DRIVE: "drive",
        PAINT: "paint",
        PRICE: "price",
        CURRENCY: "currency",
        EXTRA: "extra",
        LOCATION: "location",
        PHONE: "phone",
        PHOTOS: "photos",
    }

    idx = order.index(previous)
    ad = current_ad(context)

    for state in order[idx + 1:]:
        key = keys.get(state)

        if key and key != "photos":
            ad.pop(key, None)
        elif key == "photos":
            ad["photos"] = []

    await ask_step(
        update.effective_message,
        context,
        previous,
    )
    return previous


async def nav_or_menu(update, context):
    text = (update.message.text or "").strip()

    if text == BACK_TEXT:
        if (
            context.user_data.get("step") is not None
            and context.user_data.get("ad") is not None
        ):
            return await back_step(update, context)

        await update.effective_message.reply_text(
            "Siz asosiy menyudasiz. Kerakli bo‘limni tanlang.",
            reply_markup=main_menu(),
        )
        return ConversationHandler.END

    if text == RESTART_TEXT:
        if context.user_data.get("ad") is not None:
            return await restart_ad(update, context)
        return await begin_ad(update, context)

    if text == BOT_RESTART_TEXT:
        return await start(update, context)

    return await menu_handler(update, context)


# ================== ANKETA JAVOBLARI ==================
async def get_model(update, context):
    current_ad(context)["model"] = update.message.text.strip()
    await ask_step(update.message, context, YEAR)
    return YEAR


async def get_year(update, context):
    value = update.message.text.strip()

    if not re.fullmatch(r"\d{4}", value):
        await update.message.reply_text(
            "Yilni 4 ta raqam bilan yozing. Masalan: 2011",
            reply_markup=NAV_KEYBOARD,
        )
        return YEAR

    current_ad(context)["year"] = value
    await ask_step(update.message, context, POSITION)
    return POSITION


async def get_position(update, context):
    current_ad(context)["position"] = update.message.text.strip()
    await ask_step(update.message, context, ENGINE)
    return ENGINE


async def get_engine(update, context):
    current_ad(context)["engine"] = update.message.text.strip()
    await ask_step(update.message, context, TRANSMISSION)
    return TRANSMISSION


async def get_transmission(update, context):
    current_ad(context)["transmission"] = update.message.text.strip()
    await ask_step(update.message, context, MILEAGE)
    return MILEAGE


async def get_mileage(update, context):
    current_ad(context)["mileage"] = update.message.text.strip()
    await ask_step(update.message, context, FUEL)
    return FUEL


async def get_fuel(update, context):
    current_ad(context)["fuel"] = update.message.text.strip()
    await ask_step(update.message, context, COLOR)
    return COLOR


async def get_color(update, context):
    current_ad(context)["color"] = update.message.text.strip()
    await ask_step(update.message, context, BODY)
    return BODY


async def get_body(update, context):
    current_ad(context)["body"] = update.message.text.strip()
    await ask_step(update.message, context, DRIVE)
    return DRIVE


async def get_drive(update, context):
    current_ad(context)["drive"] = update.message.text.strip()
    await ask_step(update.message, context, PAINT)
    return PAINT


async def get_paint(update, context):
    current_ad(context)["paint"] = update.message.text.strip()
    await ask_step(update.message, context, PRICE)
    return PRICE


async def get_price(update, context):
    current_ad(context)["price"] = update.message.text.strip()
    context.user_data["step"] = CURRENCY

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "🇺🇿 So‘m",
            callback_data="currency_UZS",
        ),
        InlineKeyboardButton(
            "🇺🇸 Dollar",
            callback_data="currency_USD",
        ),
    ]])

    await update.message.reply_text(
        "💱 Valyutani tanlang:",
        reply_markup=keyboard,
    )

    await update.message.reply_text(
        "Pastdagi tugmalar orqali orqaga qaytishingiz yoki "
        "boshidan boshlashingiz mumkin.",
        reply_markup=NAV_KEYBOARD,
    )
    return CURRENCY


async def get_currency(update, context):
    query = update.callback_query
    await query.answer()

    current_ad(context)["currency"] = (
        "so‘m"
        if query.data == "currency_UZS"
        else "dollar"
    )

    await ask_step(query.message, context, EXTRA)
    return EXTRA


async def get_extra(update, context):
    value = update.message.text.strip()

    current_ad(context)["extra"] = (
        ""
        if value.lower() in ("yo‘q", "yoq", "yo'q", "-")
        else value
    )

    await ask_step(update.message, context, LOCATION)
    return LOCATION


async def get_location(update, context):
    current_ad(context)["location"] = update.message.text.strip()
    await ask_step(update.message, context, PHONE)
    return PHONE


async def get_phone(update, context):
    phone = update.message.text.strip()

    if len(re.sub(r"\D", "", phone)) < 9:
        await update.message.reply_text(
            "Telefon raqam to‘liq ko‘rinmayapti. Qayta yozing.",
            reply_markup=NAV_KEYBOARD,
        )
        return PHONE

    current_ad(context)["phone"] = phone
    await ask_step(update.message, context, PHOTOS)
    return PHOTOS


# ================== RASMLAR ==================
async def get_photos(update, context):
    ad = current_ad(context)

    if update.message.photo:
        file_id = update.message.photo[-1].file_id

        if file_id not in ad["photos"]:
            if len(ad["photos"]) >= MAX_PHOTOS:
                await update.message.reply_text(
                    f"⚠️ Bir e’lon uchun eng ko‘pi bilan "
                    f"{MAX_PHOTOS} ta rasm yuborish mumkin.",
                    reply_markup=NAV_KEYBOARD,
                )
                return PHOTOS

            ad["photos"].append(file_id)

        await update.message.reply_text(
            f"✅ Rasm qabul qilindi "
            f"({len(ad['photos'])}/{MAX_PHOTOS}). "
            "Yana rasm yuboring yoki “Rasmlar tayyor” deb yozing.",
            reply_markup=NAV_KEYBOARD,
        )
        return PHOTOS

    text = (update.message.text or "").strip().lower()

    if text in ("rasmlar tayyor", "✅ rasmlar tayyor"):
        if not ad["photos"]:
            await update.message.reply_text(
                "Kamida bitta rasm yuboring.",
                reply_markup=NAV_KEYBOARD,
            )
            return PHOTOS

        ad_id = create_ad_row(update.effective_user.id, ad)
        context.user_data["pending_ad_id"] = ad_id

        preview = format_ad(ad)

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "✅ Tasdiqlash va adminga yuborish",
                    callback_data=f"userconfirm_{ad_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    "❌ Bekor qilish",
                    callback_data=f"usercancel_{ad_id}",
                )
            ],
        ])

        await update.message.reply_text(
            "📋 E’loningizni tekshiring:\n\n"
            + preview
            + "\n\nTasdiqlaysizmi?",
            reply_markup=keyboard,
        )

        await update.message.reply_text(
            "Kerak bo‘lsa, pastdagi uchta boshqaruv tugmasidan foydalaning.",
            reply_markup=NAV_KEYBOARD,
        )

        context.user_data["step"] = REVIEW
        return REVIEW

    await update.message.reply_text(
        "Rasm yuboring yoki “Rasmlar tayyor” deb yozing.",
        reply_markup=NAV_KEYBOARD,
    )
    return PHOTOS


# ================== E'LON FORMATI ==================
def format_ad(ad):
    model = ad.get("model", "Avtomobil")
    position = ad.get("position", "Ko‘rsatilmagan")
    currency = ad.get("currency", "so‘m")
    extra = ad.get("extra", "")

    lines = [
        f"🚗❤️‍🔥 {model} SOTILADI!",
        f"📅 Ishlab chiqarilgan yili: "
        f"{ad.get('year', 'Ko‘rsatilmagan')}-yil ({position})",
        f"⚙️ Dvigatel hajmi: "
        f"{ad.get('engine') or 'Ko‘rsatilmagan'}",
        f"⚙️ Uzatish qutisi: "
        f"{ad.get('transmission') or 'Ko‘rsatilmagan'}",
        f"🛣 Yurgan masofasi: "
        f"{ad.get('mileage', 'Ko‘rsatilmagan')}",
        f"⛽️ Yoqilg‘i turi: "
        f"{ad.get('fuel', 'Ko‘rsatilmagan')}",
        f"🎨 Rangi: "
        f"{ad.get('color') or 'Ko‘rsatilmagan'}",
        f"🚗 Kuzov: "
        f"{ad.get('body') or 'Ko‘rsatilmagan'}",
        f"⚙️ Uzatma: "
        f"{ad.get('drive') or 'Ko‘rsatilmagan'}",
        f"🎨 Kraska holati: "
        f"{ad.get('paint', 'Ko‘rsatilmagan')}",
        f"💰 Narxi: "
        f"{ad.get('price', 'Kelishiladi')} {currency}",
    ]

    if extra:
        lines += [
            "",
            "✏️ Qo‘shimcha ma’lumot:",
            extra,
        ]

    lines += [
        "",
        f"📍 Manzil: {ad.get('location', 'Ko‘rsatilmagan')}",
        "",
        f"📞 Aloqa uchun: {ad.get('phone', 'Ko‘rsatilmagan')}",
        "",
        "⤵️⤵️⤵️⤵️⤵️⤵️",
        "",
        "DenovAvtoSavdo",
    ]

    return "\n".join(lines)


# ================== FOYDALANUVCHI TASDIG‘I ==================
async def user_ad_decision(update, context):
    query = update.callback_query
    await query.answer()

    action, ad_id_str = query.data.split("_", 1)
    ad_id = int(ad_id_str)

    ad, photos = get_ad(ad_id)

    if not ad or ad["user_id"] != query.from_user.id:
        await query.message.reply_text(
            "Bu e’lon sizga tegishli emas."
        )
        return ConversationHandler.END

    if action == "userconfirm" and ad["status"] != "pending":
        await query.message.reply_text(
            "Bu e’lon avval yuborilgan yoki bekor qilingan."
        )
        return ConversationHandler.END

    if action == "usercancel":
        with db() as con:
            con.execute(
                "UPDATE ads SET status='cancelled' WHERE id=?",
                (ad_id,),
            )

        await query.message.reply_text(
            "E’lon bekor qilindi.",
            reply_markup=main_menu(),
        )

        context.user_data.pop("ad", None)
        context.user_data.pop("pending_ad_id", None)
        return ConversationHandler.END

    with db() as con:
        cur = con.execute(
            """
            UPDATE ads
            SET status='sending_admin'
            WHERE id=? AND status='pending'
            """,
            (ad_id,),
        )

        if cur.rowcount != 1:
            await query.message.reply_text(
                "Bu e’lon allaqachon yuborilmoqda yoki bekor qilingan."
            )
            return ConversationHandler.END

    caption = (
        f"🆕 Yangi e’lon #{ad_id}\n"
        f"Yuboruvchi ID: {ad['user_id']}\n\n"
        + format_ad(dict(ad))
    )

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "✅ Tasdiqlash",
            callback_data=f"adminapprove_{ad_id}",
        ),
        InlineKeyboardButton(
            "❌ Rad etish",
            callback_data=f"adminreject_{ad_id}",
        ),
    ]])

    try:
        if len(photos) == 1:
            await context.bot.send_photo(
                chat_id=ADMIN_ID,
                photo=photos[0],
                caption=caption[:1024],
                reply_markup=keyboard,
            )

        else:
            media = []

            for i, file_id in enumerate(photos[:MAX_PHOTOS]):
                media.append(
                    InputMediaPhoto(
                        media=file_id,
                        caption=caption[:1024] if i == 0 else None,
                    )
                )

            await context.bot.send_media_group(
                chat_id=ADMIN_ID,
                media=media,
            )

            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"E’lon #{ad_id} uchun qaror:",
                reply_markup=keyboard,
            )

        with db() as con:
            con.execute(
                """
                UPDATE ads
                SET status='waiting_admin'
                WHERE id=? AND status='sending_admin'
                """,
                (ad_id,),
            )

        await query.message.reply_text(
            "✅ E’lon adminga tekshiruv uchun yuborildi. "
            "Tasdiqlansa kanalga joylanadi.",
            reply_markup=main_menu(),
        )

    except TelegramError as e:
        with db() as con:
            con.execute(
                """
                UPDATE ads
                SET status='pending'
                WHERE id=? AND status='sending_admin'
                """,
                (ad_id,),
            )

        log.exception("Adminga yuborishda xato: %s", e)

        await query.message.reply_text(
            "❌ E’lonni adminga yuborib bo‘lmadi. Keyinroq urinib ko‘ring."
        )

    context.user_data.pop("ad", None)
    context.user_data.pop("pending_ad_id", None)
    return ConversationHandler.END


# ================== ADMIN QARORI ==================
async def admin_decision(update, context):
    query = update.callback_query

    if query.from_user.id != ADMIN_ID:
        await query.answer(
            "Bu tugma faqat administrator uchun.",
            show_alert=True,
        )
        return

    await query.answer()

    action, ad_id_str = query.data.split("_", 1)
    ad_id = int(ad_id_str)

    ad, photos = get_ad(ad_id)

    if not ad:
        await query.message.reply_text("E’lon topilmadi.")
        return

    if ad["status"] != "waiting_admin":
        await query.message.reply_text(
            f"⚠️ Bu e’lon hozir '{ad['status']}' holatida. "
            "Qayta qaror qabul qilib bo‘lmaydi."
        )
        return

    if action == "adminreject":
        with db() as con:
            cur = con.execute(
                """
                UPDATE ads
                SET status='rejected'
                WHERE id=? AND status='waiting_admin'
                """,
                (ad_id,),
            )

            if cur.rowcount != 1:
                await query.message.reply_text(
                    "Bu e’lon bo‘yicha qaror allaqachon qabul qilingan."
                )
                return

        await query.message.reply_text(
            f"❌ E’lon #{ad_id} rad etildi."
        )

        try:
            await context.bot.send_message(
                ad["user_id"],
                f"❌ E’loningiz (#{ad_id}) administrator tomonidan rad etildi.",
            )
        except TelegramError:
            pass

        return

    with db() as con:
        cur = con.execute(
            """
            UPDATE ads
            SET status='publishing'
            WHERE id=? AND status='waiting_admin'
            """,
            (ad_id,),
        )

        if cur.rowcount != 1:
            await query.message.reply_text(
                "Bu e’lon boshqa jarayonda ko‘rib chiqilmoqda "
                "yoki allaqachon joylangan."
            )
            return

    caption = format_ad(dict(ad))

    try:
        if len(photos) == 1:
            sent = await context.bot.send_photo(
                chat_id=POST_CHANNEL,
                photo=photos[0],
                caption=caption[:1024],
            )
            msg_id = sent.message_id

        else:
            media = []

            for i, file_id in enumerate(photos[:MAX_PHOTOS]):
                media.append(
                    InputMediaPhoto(
                        media=file_id,
                        caption=caption[:1024] if i == 0 else None,
                    )
                )

            sent_media = await context.bot.send_media_group(
                chat_id=POST_CHANNEL,
                media=media,
            )
            msg_id = sent_media[0].message_id

        with db() as con:
            con.execute(
                """
                UPDATE ads
                SET status='posted', channel_message_id=?
                WHERE id=?
                """,
                (msg_id, ad_id),
            )

        await query.message.reply_text(
            f"✅ E’lon #{ad_id} kanalimizga joylandi."
        )

        try:
            await context.bot.send_message(
                ad["user_id"],
                "🎉 E’loningiz tasdiqlandi va kanalimizga joylandi!\n"
                + MAIN_CHANNEL_URL,
            )
        except TelegramError:
            pass

    except TelegramError as e:
        with db() as con:
            con.execute(
                """
                UPDATE ads
                SET status='waiting_admin'
                WHERE id=? AND status='publishing'
                """,
                (ad_id,),
            )

        log.exception("Kanalga joylashda xato: %s", e)

        await query.message.reply_text(
            "❌ Kanalga joylab bo‘lmadi. Bot asosiy kanalda "
            "administrator ekanini tekshiring."
        )


# ================== BEKOR QILISH ==================
async def cancel(update, context):
    pending_id = context.user_data.get("pending_ad_id")

    if pending_id:
        with db() as con:
            con.execute(
                """
                UPDATE ads
                SET status='cancelled'
                WHERE id=? AND status='pending'
                """,
                (pending_id,),
            )

    context.user_data.pop("ad", None)
    context.user_data.pop("pending_ad_id", None)
    context.user_data.pop("step", None)

    await update.effective_message.reply_text(
        "❌ E’lon kiritish bekor qilindi.",
        reply_markup=main_menu(),
    )
    return ConversationHandler.END


# ================== MENYU HANDLERLARI ==================
async def menu_handler(update, context):
    text = (update.message.text or "").strip()
    user_id = update.effective_user.id
    ensure_user(user_id)

    if text == CANCEL_TEXT:
        return await cancel(update, context)

    if text == BACK_TEXT:
        await update.message.reply_text(
            "Siz asosiy menyudasiz. Kerakli bo‘limni tanlang.",
            reply_markup=main_menu(),
        )
        return ConversationHandler.END

    if text == RESTART_TEXT:
        return await begin_ad(update, context)

    if text == BOT_RESTART_TEXT:
        return await start(update, context)

    if text == MENU_AD:
        return await begin_ad(update, context)

    if text == MENU_INVITE:
        await update.message.reply_text(
            "👥 Taklif havolasi va 5 ta a’zo sharti hozircha o‘chirilgan. "
            "Keyinroq qo‘shamiz.",
            reply_markup=main_menu(),
        )
        return ConversationHandler.END

    if text == MENU_RULES:
        context.user_data.pop("ad", None)

        await update.message.reply_text(
            rules_text(),
            reply_markup=main_menu(),
        )
        return ConversationHandler.END

    if text == MENU_MY:
        with db() as con:
            rows = con.execute(
                """
                SELECT id, model, status, created_at
                FROM ads
                WHERE user_id=?
                ORDER BY id DESC
                LIMIT 10
                """,
                (user_id,),
            ).fetchall()

        if not rows:
            await update.message.reply_text(
                "Hozircha e’lonlaringiz yo‘q.",
                reply_markup=main_menu(),
            )
        else:
            lines = ["📋 Mening e’lonlarim:"]

            for row in rows:
                lines.append(
                    f"#{row['id']} — {row['model']} — {row['status']}"
                )

            await update.message.reply_text(
                "\n".join(lines),
                reply_markup=main_menu(),
            )

        context.user_data.pop("ad", None)
        return ConversationHandler.END

    if text == MENU_ADMIN:
        context.user_data.pop("ad", None)

        await update.message.reply_text(
            "👨‍💻 Administrator bilan bog‘lanish: @DAS_Admin",
            reply_markup=main_menu(),
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "👇 Kerakli bo‘limni menyudan tanlang.",
        reply_markup=main_menu(),
    )
    return ConversationHandler.END


# ================== XATOLAR ==================
async def error_handler(update, context):
    log.exception("Bot xatosi:", exc_info=context.error)


# ================== BOTNI ISHGA TUSHIRISH ==================
def main():
    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN environment variable kiritilmagan."
        )

    init_db()

    app = Application.builder().token(BOT_TOKEN).build()

    active_menu = filters.Regex(
        r"^(⬅️ Orqaga qaytish|🔄 Boshidan boshlash|"
        r"♻️ Botni qayta ishga tushirish|❌ Bekor qilish|"
        r"🚘 E’lon berish|📋 Mening e’lonlarim|"
        r"📜 E’lon berish shartlari|👨‍💻 Admin bilan bog‘lanish|"
        r"👥 Taklif havolam)$"
    )

    state_handlers = {
        MODEL: get_model,
        YEAR: get_year,
        POSITION: get_position,
        ENGINE: get_engine,
        TRANSMISSION: get_transmission,
        MILEAGE: get_mileage,
        FUEL: get_fuel,
        COLOR: get_color,
        BODY: get_body,
        DRIVE: get_drive,
        PAINT: get_paint,
        PRICE: get_price,
        EXTRA: get_extra,
        LOCATION: get_location,
        PHONE: get_phone,
        PHOTOS: get_photos,
    }

    states = {}

    for state, handler in state_handlers.items():
        states[state] = [
            MessageHandler(active_menu, nav_or_menu)
        ]

        if state == PHOTOS:
            states[state].append(
                MessageHandler(filters.PHOTO, get_photos)
            )
            states[state].append(
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_photos,
                )
            )
        else:
            states[state].append(
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    handler,
                )
            )

    states[CURRENCY] = [
        MessageHandler(active_menu, nav_or_menu),
        CallbackQueryHandler(
            get_currency,
            pattern=r"^currency_(UZS|USD)$",
        ),
    ]

    states[REVIEW] = [
        MessageHandler(active_menu, nav_or_menu),
        CallbackQueryHandler(
            user_ad_decision,
            pattern=r"^user(confirm|cancel)_\d+$",
        ),
    ]

    conv = ConversationHandler(
        entry_points=[
            MessageHandler(
                filters.Regex(r"^🚘 E’lon berish$"),
                begin_ad,
            )
        ],
        states=states,
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("start", start),
        ],
        allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("start", start))

    app.add_handler(
        CallbackQueryHandler(
            check_access_button,
            pattern=r"^check_access$",
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            admin_decision,
            pattern=r"^admin(approve|reject)_\d+$",
        )
    )

    app.add_handler(
        ChatMemberHandler(
            track_group_member,
            ChatMemberHandler.CHAT_MEMBER,
        )
    )

    app.add_handler(
        ChatMemberHandler(
            channel_member_update,
            ChatMemberHandler.CHAT_MEMBER,
        ),
        group=1,
    )

    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & ~filters.COMMAND,
            group_message_gate,
        ),
        group=0,
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            menu_handler,
        )
    )

    app.add_error_handler(error_handler)

    log.info("Denov Avto Savdo bot ishga tushmoqda.")

    app.run_polling(
        allowed_updates=[
            "message",
            "callback_query",
            "chat_member",
            "my_chat_member",
        ]
    )


if __name__ == "__main__":
    main()
