import os
import re
import sqlite3
import logging
import json
from html import escape
from datetime import datetime

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ChatPermissions,
    ReplyKeyboardRemove,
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

# Asosiy kanal: obunani tekshirish uchun
MAIN_CHANNEL = os.getenv("CHANNEL_ID", "@denov_avto_savdo").strip()
MAIN_CHANNEL_URL = os.getenv(
    "CHANNEL_URL", "https://t.me/denov_avto_savdo"
).strip()

# Tasdiqlangan e'lonlar to'g'ridan-to'g'ri asosiy kanalga joylanadi.
POST_CHANNEL = MAIN_CHANNEL

# Takliflar hisoblanadigan muhokama guruhi
GROUP_ID = os.getenv("GROUP_ID", "@Denov_avto_savdo_chat").strip()
GROUP_URL = os.getenv(
    "GROUP_URL", "https://t.me/Denov_avto_savdo_chat"
).strip()

# Hozircha 5 ta a’zo taklif qilish sharti o‘chirilgan; keyin qo‘shish mumkin.
INVITE_TARGET = 5
DB_PATH = os.getenv("DATABASE_PATH", "bot_data.sqlite3")

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("DenovAvtoSavdo")

# Conversation holatlari
MODEL, YEAR, POSITION, ENGINE, TRANSMISSION, MILEAGE, FUEL, COLOR, BODY, DRIVE, PAINT, PRICE, CURRENCY, EXTRA, LOCATION, PHONE, PHOTOS, REVIEW = range(18)

CANCEL_TEXT = "❌ Bekor qilish"
BACK_TEXT = "⬅️ Orqaga qaytish"
RESTART_TEXT = "🔄 Boshidan boshlash"
BOT_RESTART_TEXT = "♻️ Botni qayta ishga tushirish"
MAX_PHOTOS = 10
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
                joined_at TEXT,
                terms_accepted INTEGER NOT NULL DEFAULT 0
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
                model TEXT, year TEXT, position TEXT, engine TEXT, transmission TEXT,
                mileage TEXT, fuel TEXT, color TEXT, body TEXT, drive TEXT,
                paint TEXT, price TEXT,
                currency TEXT, extra TEXT, location TEXT, phone TEXT,
                photos TEXT, status TEXT DEFAULT 'draft',
                channel_message_id INTEGER,
                rejection_reason TEXT,
                custom_caption TEXT,
                custom_entities TEXT,
                created_at TEXT
            )
        """)
        # Eski SQLite bazasini o‘chirmasdan yangi ustunlarni qo‘shish.
        user_columns = {row[1] for row in con.execute("PRAGMA table_info(users)").fetchall()}
        if "terms_accepted" not in user_columns:
            con.execute("ALTER TABLE users ADD COLUMN terms_accepted INTEGER NOT NULL DEFAULT 0")
        existing = {row[1] for row in con.execute("PRAGMA table_info(ads)").fetchall()}
        for column in ("engine", "transmission", "body", "drive", "rejection_reason", "custom_caption", "custom_entities"):
            if column not in existing:
                con.execute(f"ALTER TABLE ads ADD COLUMN {column} TEXT")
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
            "INSERT OR IGNORE INTO users(user_id, joined_at) VALUES(?, ?)",
            (user_id, datetime.utcnow().isoformat()),
        )


def get_user(user_id):
    with db() as con:
        return con.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def set_invite(user_id, link):
    with db() as con:
        con.execute("UPDATE users SET invite_link=? WHERE user_id=?", (link, user_id))


def add_join(inviter_id, new_member_id):
    if inviter_id == new_member_id:
        return False
    with db() as con:
        try:
            con.execute(
                "INSERT INTO counted_joins(user_id, new_member_id, joined_at) VALUES(?,?,?)",
                (inviter_id, new_member_id, datetime.utcnow().isoformat()),
            )
            con.execute(
                "UPDATE users SET invite_count=invite_count+1 WHERE user_id=?",
                (inviter_id,),
            )
            return True
        except sqlite3.IntegrityError:
            return False


def create_ad_row(user_id, data):
    with db() as con:
        cur = con.execute("""
            INSERT INTO ads(
                user_id, model, year, position, engine, transmission, mileage,
                fuel, color, body, drive, paint, price, currency, extra,
                location, phone, status, created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?)
        """, (
            user_id, data["model"], data["year"], data["position"],
            data.get("engine", "Ko‘rsatilmagan"), data.get("transmission", "Ko‘rsatilmagan"),
            data["mileage"], data["fuel"], data.get("color", "Ko‘rsatilmagan"),
            data.get("body", "Ko‘rsatilmagan"), data.get("drive", "Ko‘rsatilmagan"),
            data["paint"], data["price"], data["currency"], data["extra"],
            data["location"], data["phone"], datetime.utcnow().isoformat()
        ))
        ad_id = cur.lastrowid
        for file_id in data["photos"]:
            con.execute(
                "INSERT OR IGNORE INTO ad_photos(ad_id, file_id) VALUES(?,?)",
                (ad_id, file_id),
            )
        return ad_id


def get_ad(ad_id):
    with db() as con:
        ad = con.execute("SELECT * FROM ads WHERE id=?", (ad_id,)).fetchone()
        photos = con.execute(
            "SELECT file_id FROM ad_photos WHERE ad_id=? ORDER BY rowid", (ad_id,)
        ).fetchall()
    return ad, [p["file_id"] for p in photos]


# ================== MENYU VA MATNLAR ==================
def main_menu():
    # Asosiy menyuda ham uchta boshqaruv tugmasi doim ko‘rinib turadi.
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


def rules_text():
    return (
        "📜 E’LON BERISH SHARTLARI\n\n"
        "✅ Asosiy kanalga obuna bo‘ling.\n"
        "🚘 E’lon joylashtirish bepul.\n"
        "🛡 E’lon avval administrator tekshiruvidan o‘tadi.\n"
        "📸 Rasmda davlat raqamini berkitmoqchi bo‘lsangiz, yuborishdan oldin uni telefonda xiralashtiring yoki yoping. Bot raqamni avtomatik aniqlab berkitmaydi.\n"
        "⚠️ Faqat to‘g‘ri ma’lumot yuboring."
    )


def access_buttons():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Kanalga obuna bo‘lish", url=MAIN_CHANNEL_URL)],
        [InlineKeyboardButton("💬 Muhokama guruhiga kirish", url=GROUP_URL)],
        [InlineKeyboardButton("🔄 Qayta tekshirish", callback_data="check_access")],
    ])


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
    # Hozircha faqat asosiy kanalga obuna tekshiriladi.
    # 5 ta a’zo taklif qilish sharti keyin alohida qo‘shiladi.
    subscribed = await is_subscribed(bot, user_id)
    return subscribed, True


async def show_gate(update, context, greeting=False):
    user_id = update.effective_user.id
    ensure_user(user_id)
    user = get_user(user_id)
    subscribed, invited = await has_access(context.bot, user_id)
    greeting_text = (
        f"👋 *ASSALOMU ALAYKUM!*\n"
        f"*{update.effective_user.first_name}*, Denov Avto Savdo botiga xush kelibsiz! 🚘❤️‍🔥\n\n"
        "🚗 Avtomobilingizni kanalimizda *BEPUL* e’lon qiling.\n\n"
    ) if greeting else ""
    if not subscribed:
        status = "📢 Avval asosiy kanalga obuna bo‘ling.\n\n"
        status += "Obuna bo‘lgach, “🔄 Qayta tekshirish” tugmasini bosing."
        await update.effective_message.reply_text(
            greeting_text + status,
            reply_markup=access_buttons(),
        )
        await update.effective_message.reply_text(
            "⬇️ Kerakli amalni pastdagi tugmalardan tanlang.", reply_markup=NAV_KEYBOARD
        )
    else:
        if not user["terms_accepted"]:
            terms = (
                "📜 *E’LON BERISH SHARTLARI*\n\n"
                "✅ E’lon joylashtirish bepul.\n"
                "✅ Ma’lumotlar to‘g‘ri va aniq bo‘lishi kerak.\n"
                "✅ E’lon admin tekshiruvidan keyin kanalga joylanadi.\n\n"
                "⚠️ Admin faqat e’lonni kanalga joylaydi. Xaridor va sotuvchi o‘rtasidagi oldi-sotdi, pul o‘tkazmalari, avtomobil holati va kelishuvlar uchun javobgar emas. Firibgarlardan ehtiyot bo‘ling, hujjatlarni va avtomobilni tekshiring."
            )
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Shartlarga roziman", callback_data="accept_terms")]])
            await update.effective_message.reply_text(greeting_text + terms, reply_markup=keyboard, parse_mode="Markdown")
        else:
            await update.effective_message.reply_text(
                greeting_text + "👇 Pastdagi menyudan kerakli bo‘limni tanlang.",
                reply_markup=main_menu(),
            )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Bu tugma hostingdagi jarayonni o‘chirmaydi; faqat foydalanuvchi
    # suhbatini tozalab, botning boshlang‘ich oynasini qayta ochadi.
    context.user_data.clear()
    await show_gate(update, context, greeting=True)
    return ConversationHandler.END


async def check_access_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ensure_user(query.from_user.id)
    subscribed, _ = await has_access(context.bot, query.from_user.id)
    if subscribed:
        # Obuna tasdiqlansa, shartlar qabul qilingan-qilinmaganini ham tekshiramiz.
        await show_gate(update, context, greeting=False)
    else:
        await query.message.reply_text(
            "❌ Kanalga obuna aniqlanmadi. Avval obuna bo‘ling, so‘ng qayta tekshiring.",
            reply_markup=access_buttons(),
        )


async def accept_terms_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    ensure_user(q.from_user.id)
    with db() as con:
        con.execute("UPDATE users SET terms_accepted=1 WHERE user_id=?", (q.from_user.id,))
    await q.message.reply_text("✅ <b>SHARTLARGA ROZILIGINGIZ SAQLANDI</b>\n👇 Pastdagi menyudan kerakli bo‘limni tanlang.", reply_markup=main_menu(), parse_mode="HTML")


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
                "❌ Shaxsiy havola yaratilmadi. Botni muhokama guruhiga administrator qilib qo‘ying va qayta urinib ko‘ring.",
                reply_markup=main_menu(),
            )
            return
    user = get_user(user_id)
    await update.effective_message.reply_text(
        f"👥 Sizning shaxsiy taklif havolangiz:\n{link}\n\n"
        f"Hisoblangan yangi a’zolar: {user['invite_count']}/{INVITE_TARGET}\n"
        "Faqat shu havola orqali guruhga yangi kirgan a’zolar hisoblanadi.",
        reply_markup=main_menu(),
    )


def is_target_group(chat):
    """Faqat sozlamada ko‘rsatilgan muhokama guruhini tekshiradi."""
    if not chat:
        return False
    configured = str(GROUP_ID).strip()
    if configured.lstrip("-").isdigit():
        return chat.id == int(configured)
    username = (getattr(chat, "username", None) or "").lower()
    return username == configured.lstrip("@").lower()


def is_target_channel(chat):
    """Faqat obuna tekshiriladigan asosiy kanal yangilanishini qabul qiladi."""
    if not chat:
        return False
    configured = str(MAIN_CHANNEL).strip()
    if configured.lstrip("-").isdigit():
        return chat.id == int(configured)
    username = (getattr(chat, "username", None) or "").lower()
    return username == configured.lstrip("@").lower()


async def track_group_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cm = update.chat_member
    if not cm or not is_target_group(cm.chat):
        return
    old_status = cm.old_chat_member.status
    new_status = cm.new_chat_member.status
    joined = old_status in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED) and new_status in (
        ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER
    )
    if not joined or not cm.invite_link:
        return
    invite_link = cm.invite_link.invite_link
    with db() as con:
        inviter = con.execute(
            "SELECT user_id FROM users WHERE invite_link=?", (invite_link,)
        ).fetchone()
        if inviter:
            add_join(inviter["user_id"], cm.new_chat_member.user.id)



# ================== GURUHDA OBUNANI MAJBURIY QILISH ==================
async def group_message_gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Guruhda yozayotgan foydalanuvchi asosiy kanalga obuna ekanini tekshiradi."""
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not user or not chat or chat.type not in ("group", "supergroup"):
        return
    if not is_target_group(chat):
        return
    if user.is_bot:
        return

    try:
        subscribed = await is_subscribed(context.bot, user.id)
        if subscribed:
            # Obunali foydalanuvchining boshqa admin cheklovlariga tegmaymiz.
            return

        try:
            await message.delete()
        except TelegramError:
            pass

        await context.bot.restrict_chat_member(
            chat_id=chat.id,
            user_id=user.id,
            permissions=ChatPermissions(can_send_messages=False),
        )
        try:
            await context.bot.send_message(
                chat_id=chat.id,
                text=(
                    f"📢 {user.mention_html()} guruhda yozish uchun avval "
                    f'<a href="{MAIN_CHANNEL_URL}">asosiy kanalga obuna bo‘ling</a>.\n'
                    "Obuna bo‘lgach, guruhga qayta yozishingiz mumkin."
                ),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except TelegramError:
            pass
    except TelegramError as e:
        log.warning(
            "Guruh obuna cheklovi bajarilmadi. Bot guruhda administrator va "
            "a'zolarni cheklash huquqiga ega ekanini tekshiring: %s", e
        )


async def channel_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Kanalga a'zo bo‘lganda guruhdagi yozish cheklovini olib tashlaydi."""
    cm = update.chat_member
    if not cm:
        return

    if not is_target_channel(cm.chat):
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
            log.warning("Obuna bo‘lgach guruh cheklovi yechilmadi: %s", e)


# ================== E'LON YIG'ISH ==================
def current_ad(context):
    return context.user_data.setdefault("ad", {"photos": []})


NAV_KEYBOARD = ReplyKeyboardMarkup(
    [
        [KeyboardButton(BACK_TEXT), KeyboardButton(RESTART_TEXT)],
        [KeyboardButton(BOT_RESTART_TEXT)],
    ],
    resize_keyboard=True,
    is_persistent=True,
)

PROMPTS = {
    MODEL: "🚘 <b>AVTOMOBIL MARKASI VA MODELINI YOZING</b>\nMasalan: Chevrolet Matiz",
    YEAR: "📅 <b>ISHLAB CHIQARILGAN YILINI TANLANG</b>\n👇 Pastdagi tugmalardan yilni tanlang yoki yozib yuboring.",
    POSITION: "🔢 <b>AVTOMOBIL POZITSIYASINI TANLANG</b>\n👇 Pastdagi tugmalardan tanlang yoki yozib yuboring.",
    ENGINE: "⚙️ <b>DVIGATEL HAJMINI TANLANG</b>\n👇 Pastdagi tugmalardan tanlang yoki yozib yuboring.",
    TRANSMISSION: "⚙️ <b>UZATISH QUTISINI TANLANG</b>\n👇 Pastdagi tugmalardan tanlang yoki yozib yuboring.",
    MILEAGE: "🛣 <b>YURGAN MASOFASINI YOZING</b>\nMasalan: 161 000 km",
    FUEL: "⛽️ <b>YOQILG‘I TURINI TANLANG</b>\n👇 Pastdagi tugmalardan tanlang yoki yozib yuboring.",
    COLOR: "🎨 <b>AVTOMOBIL RANGINI YOZING</b>\nMasalan: Oq. Bilinmasa: Ko‘rsatilmagan",
    BODY: "🚗 <b>KUZOV TURINI TANLANG</b>\n👇 Pastdagi tugmalardan tanlang yoki yozib yuboring.",
    DRIVE: "⚙️ <b>UZATMASINI TANLANG</b>\n👇 Pastdagi tugmalardan tanlang yoki yozib yuboring.",
    PAINT: "🎨 <b>KRASKA HOLATINI TANLANG</b>\n👇 Pastdagi tugmalardan tanlang yoki yozib yuboring.",
    PRICE: "💰 <b>NARXINI YOZING</b>\nMasalan: 45 mln so‘m yoki 9300 $",
    CURRENCY: "💱 <b>VALYUTANI TANLANG</b>\n👇 Pastdagi tugmalardan tanlang.",
    EXTRA: "✏️ <b>QO‘SHIMCHA MA’LUMOT YOZING</b>\nMa’lumot bo‘lmasa, «Yo‘q» deb yuboring.",
    LOCATION: "📍 <b>MANZILNI YOZING</b>\nMasalan: Surxondaryo, Denov",
    PHONE: "📞 <b>TELEFON RAQAMINGIZNI YOZING</b>\nMasalan: +998900722406",
    PHOTOS: "🖼 <b>AVTOMOBIL RASMLARINI YUBORING</b>\n1 tadan 10 tagacha rasm yuborishingiz mumkin. Tugagach, «✅ Rasmlar tayyor» tugmasini bosing.",
}

PREVIOUS = {
    YEAR: MODEL, POSITION: YEAR, ENGINE: POSITION, TRANSMISSION: ENGINE,
    MILEAGE: TRANSMISSION, FUEL: MILEAGE, COLOR: FUEL, BODY: COLOR,
    DRIVE: BODY, PAINT: DRIVE, CURRENCY: PAINT, PRICE: CURRENCY,
    EXTRA: PRICE, LOCATION: EXTRA, PHONE: LOCATION, PHOTOS: PHONE,
    REVIEW: PHOTOS,
}

CHOICES = {
    YEAR: [str(y) for y in range(1990, 2028)],
    POSITION: ["1-pozitsiya", "2-pozitsiya", "3-pozitsiya", "4-pozitsiya", "5-pozitsiya", "Standart", "Full", "LT", "LS", "Boshqa"],
    ENGINE: ["0.8", "1.0", "1.2", "1.3", "1.4", "1.5", "1.6", "1.8", "2.0", "2.2", "2.4", "2.5", "3.0", "3.5", "4.0", "Boshqa"],
    TRANSMISSION: ["Mexanika", "Avtomat", "Variator (CVT)", "Robot", "DSG", "Tiptronik", "Boshqa"],
    FUEL: ["Benzin", "Metan", "Propan", "Elektr", "Gibrid", "Benzin + Metan", "Benzin + Propan", "Boshqa"],
    BODY: ["Sedan", "Xetchbek", "Universal", "Krossover", "SUV", "Kupe", "Miniven", "Pikap", "Kabriolet", "Liftbek", "Boshqa"],
    DRIVE: ["Oldi", "Orqa", "To‘liq"],
    PAINT: ["Toza", "Kraskasi bor", "Qisman bo‘yalgan", "To‘liq bo‘yalgan", "Pyatno bor", "Ko‘rsatilmagan"],
    CURRENCY: ["🇺🇿 So‘m", "🇺🇸 Dollar"],
}


def step_keyboard(state):
    """Tanlovlarni xabar ostida inline tugmalarda ko‘rsatadi."""
    options = CHOICES.get(state, [])
    if not options:
        if state == PHOTOS:
            return ReplyKeyboardMarkup(
                [[KeyboardButton("✅ Rasmlar tayyor")],
                 [KeyboardButton("📸 Hali tayyor emas, yana rasm yuboraman")],
                 [KeyboardButton(BACK_TEXT), KeyboardButton(RESTART_TEXT)],
                 [KeyboardButton(BOT_RESTART_TEXT)]],
                resize_keyboard=True, is_persistent=True,
            )
        return NAV_KEYBOARD
    rows = []
    width = 4 if state == YEAR else 2
    for i in range(0, len(options), width):
        rows.append([InlineKeyboardButton(v, callback_data=f"pick_{state}_{i+j}")
                     for j, v in enumerate(options[i:i+width])])
    return InlineKeyboardMarkup(rows)


async def ask_step(message, context, state, extra_text=None):
    context.user_data["step"] = state
    prompt = extra_text or PROMPTS[state]
    await message.reply_text(
        prompt,
        reply_markup=step_keyboard(state),
        parse_mode="HTML",
    )

async def begin_ad(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ensure_user(user_id)
    subscribed, _ = await has_access(context.bot, user_id)
    if not subscribed:
        await show_gate(update, context)
        return ConversationHandler.END
    context.user_data["ad"] = {"photos": []}
    await ask_step(update.effective_message, context, MODEL)
    return MODEL

async def restart_ad(update, context):
    pending_id = context.user_data.get("pending_ad_id")
    if pending_id:
        with db() as con:
            con.execute("UPDATE ads SET status='cancelled' WHERE id=? AND status='pending'", (pending_id,))
    context.user_data.pop("pending_ad_id", None)
    context.user_data["ad"] = {"photos": []}
    await ask_step(update.effective_message, context, MODEL, "🔄 Yangi e’lon boshlandi.\n\n" + PROMPTS[MODEL])
    return MODEL

async def back_step(update, context):
    current = context.user_data.get("step", MODEL)
    previous = PREVIOUS.get(current)
    if previous is None:
        await update.effective_message.reply_text(
            "ℹ️ Bu birinchi savol. Boshidan boshlash uchun tugmani bosing.",
            reply_markup=NAV_KEYBOARD,
        )
        return MODEL
    # Orqaga qaytish faqat bir qadam ortga o‘tadi; kiritilgan qiymatlar saqlanadi.
    await ask_step(update.effective_message, context, previous)
    return previous

async def nav_or_menu(update, context):
    text = (update.message.text or "").strip()
    if text == BACK_TEXT:
        if context.user_data.get("step") is not None and context.user_data.get("ad") is not None:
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


async def choice_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    try:
        _, state_s, index_s = q.data.split("_")
        state = int(state_s); index = int(index_s)
        value = CHOICES[state][index]
    except (ValueError, IndexError, KeyError):
        return context.user_data.get("step", MODEL)

    try:
        await q.edit_message_reply_markup(reply_markup=None)
    except TelegramError:
        pass

    field_next = {
        YEAR: ("year", POSITION), POSITION: ("position", ENGINE),
        ENGINE: ("engine", TRANSMISSION), TRANSMISSION: ("transmission", MILEAGE),
        FUEL: ("fuel", COLOR), BODY: ("body", DRIVE), DRIVE: ("drive", PAINT),
        PAINT: ("paint", CURRENCY), CURRENCY: ("currency", PRICE),
    }
    if state == POSITION and value == "Boshqa" or state == ENGINE and value == "Boshqa" or state == TRANSMISSION and value == "Boshqa" or state == FUEL and value == "Boshqa" or state == BODY and value == "Boshqa":
        context.user_data.setdefault("awaiting_custom", {})[state] = True
        await q.message.reply_text("✍️ <b>O‘zingizning variantingizni yozing:</b>", parse_mode="HTML", reply_markup=NAV_KEYBOARD)
        return state
    field, next_state = field_next[state]
    current_ad(context)[field] = "so‘m" if value == "🇺🇿 So‘m" else "dollar" if value == "🇺🇸 Dollar" else value
    await q.message.reply_text("✅ " + value)
    await ask_step(q.message, context, next_state)
    return next_state

async def get_model(update, context):
    current_ad(context)["model"] = update.message.text.strip()
    await ask_step(update.message, context, YEAR); return YEAR

async def get_year(update, context):
    value = update.message.text.strip()
    if not re.fullmatch(r"\d{4}", value):
        await update.message.reply_text("Yilni 4 ta raqam bilan yozing. Masalan: 2011", reply_markup=NAV_KEYBOARD); return YEAR
    current_ad(context)["year"] = value
    await ask_step(update.message, context, POSITION); return POSITION

async def save_choice(update, context, field, state, next_state):
    value = (update.message.text or "").strip()
    if value == "Boshqa" and state in (POSITION, ENGINE, TRANSMISSION, FUEL, BODY):
        context.user_data.setdefault("awaiting_custom", {})[state] = True
        await update.message.reply_text("✍️ <b>O‘zingizning variantingizni yozing:</b>", parse_mode="HTML", reply_markup=NAV_KEYBOARD)
        return state
    if context.user_data.get("awaiting_custom", {}).pop(state, False):
        if not value:
            await update.message.reply_text("Qiymat bo‘sh bo‘lmasin. Qayta yozing.", reply_markup=NAV_KEYBOARD)
            context.user_data.setdefault("awaiting_custom", {})[state] = True
            return state
    current_ad(context)[field] = value
    await ask_step(update.message, context, next_state)
    return next_state

async def get_position(update, context):
    return await save_choice(update, context, "position", POSITION, ENGINE)

async def get_engine(update, context):
    return await save_choice(update, context, "engine", ENGINE, TRANSMISSION)

async def get_transmission(update, context):
    return await save_choice(update, context, "transmission", TRANSMISSION, MILEAGE)

async def get_mileage(update, context):
    current_ad(context)["mileage"] = update.message.text.strip()
    await ask_step(update.message, context, FUEL); return FUEL

async def get_fuel(update, context):
    return await save_choice(update, context, "fuel", FUEL, COLOR)

async def get_color(update, context):
    current_ad(context)["color"] = update.message.text.strip()
    await ask_step(update.message, context, BODY); return BODY

async def get_body(update, context):
    return await save_choice(update, context, "body", BODY, DRIVE)

async def get_drive(update, context):
    return await save_choice(update, context, "drive", DRIVE, PAINT)

async def get_paint(update, context):
    return await save_choice(update, context, "paint", PAINT, CURRENCY)

async def get_currency(update, context):
    value = (update.message.text or "").strip()
    if value == "🇺🇿 So‘m":
        current_ad(context)["currency"] = "so‘m"
    elif value == "🇺🇸 Dollar":
        current_ad(context)["currency"] = "dollar"
    else:
        await update.message.reply_text("Valyutani pastdagi tugmalardan tanlang.", reply_markup=step_keyboard(CURRENCY))
        return CURRENCY
    await ask_step(update.message, context, PRICE)
    return PRICE

async def get_price(update, context):
    value = (update.message.text or "").strip()
    if not value:
        await update.message.reply_text("Narxni kiriting. Masalan: 45 mln so‘m yoki 9300 $", reply_markup=NAV_KEYBOARD)
        return PRICE
    current_ad(context)["price"] = value
    await ask_step(update.message, context, EXTRA)
    return EXTRA

async def get_extra(update, context):
    value = update.message.text.strip()
    current_ad(context)["extra"] = "" if value.lower() in ("yo‘q", "yoq", "yo'q", "-") else value
    await ask_step(update.message, context, LOCATION); return LOCATION

async def get_location(update, context):
    current_ad(context)["location"] = update.message.text.strip()
    await ask_step(update.message, context, PHONE); return PHONE

async def get_phone(update, context):
    phone = update.message.text.strip()
    if len(re.sub(r"\D", "", phone)) < 9:
        await update.message.reply_text("Telefon raqam to‘liq ko‘rinmayapti. Qayta yozing.", reply_markup=NAV_KEYBOARD); return PHONE
    current_ad(context)["phone"] = phone
    await ask_step(update.message, context, PHOTOS); return PHOTOS

async def get_photos(update, context):
    ad = current_ad(context)
    if update.message.photo:
        file_id = update.message.photo[-1].file_id
        if file_id not in ad["photos"]:
            if len(ad["photos"]) >= MAX_PHOTOS:
                await update.message.reply_text(f"⚠️ Bir e’lon uchun eng ko‘pi bilan {MAX_PHOTOS} ta rasm yuborish mumkin.", reply_markup=NAV_KEYBOARD)
                return PHOTOS
            ad["photos"].append(file_id)
        await update.message.reply_text(f"✅ *RASM QABUL QILINDI* ({len(ad['photos'])}/{MAX_PHOTOS})\nYana rasm yuboring yoki *Rasmlar tayyor* tugmasini bosing.", reply_markup=step_keyboard(PHOTOS), parse_mode="Markdown")
        return PHOTOS
    if (update.message.text or "").strip().lower() in ("📸 hali tayyor emas, yana rasm yuboraman", "hali tayyor emas, yana rasm yuboraman"):
        await update.message.reply_text("📸 Mayli, rasmlarni yuborishda davom eting. Tugagach, *Rasmlar tayyor* tugmasini bosing.", reply_markup=step_keyboard(PHOTOS), parse_mode="Markdown")
        return PHOTOS
    if (update.message.text or "").strip().lower() in ("rasmlar tayyor", "✅ rasmlar tayyor"):
        if not ad["photos"]:
            await update.message.reply_text("Kamida bitta rasm yuboring.", reply_markup=NAV_KEYBOARD); return PHOTOS
        ad_id = create_ad_row(update.effective_user.id, ad)
        context.user_data["pending_ad_id"] = ad_id
        preview = format_ad(ad)
        # Rasmlarni ham foydalanuvchiga ko‘rsatamiz; matn va tasdiqlash tugmalari alohida xabarda.
        photos = ad["photos"][:MAX_PHOTOS]
        try:
            if len(photos) == 1:
                await context.bot.send_photo(chat_id=update.effective_chat.id, photo=photos[0], caption=preview if len(preview) <= 1024 else None)
            else:
                media = [InputMediaPhoto(media=fid, caption=preview if i == 0 and len(preview) <= 1024 else None)
                         for i, fid in enumerate(photos)]
                await context.bot.send_media_group(chat_id=update.effective_chat.id, media=media)
            if len(preview) > 1024:
                await context.bot.send_message(chat_id=update.effective_chat.id, text=preview)
        except TelegramError as exc:
            log.warning("Foydalanuvchi preview rasmlari yuborilmadi: %s", exc)
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ E’lonni yuborish", callback_data=f"userconfirm_{ad_id}")],
            [InlineKeyboardButton("❌ Bekor qilish", callback_data=f"usercancel_{ad_id}")],
        ])
        await update.message.reply_text("📋 E’LONINGIZNI TEKSHIRING. Rasmlar va e’lon matni yuqorida ko‘rsatilgan. Tasdiqlaysizmi?", reply_markup=keyboard)
        context.user_data["step"] = REVIEW
        return REVIEW
    await update.message.reply_text("📸 Rasm yuboring yoki *Rasmlar tayyor* tugmasini bosing.", reply_markup=step_keyboard(PHOTOS), parse_mode="Markdown")
    return PHOTOS


def format_ad(ad):
    if ad.get("custom_caption"):
        return ad["custom_caption"]
    model = ad.get("model", "Avtomobil")
    position = ad.get("position", "Ko‘rsatilmagan")
    currency = ad.get("currency", "so‘m")
    currency_label = "$" if currency in ("dollar", "USD", "$") else "so‘m"
    extra = ad.get("extra", "")
    lines = [
        f"🚗❤️‍🔥 {model} SOTILADI!",
        f"📅 Ishlab chiqarilgan yili: {ad.get('year', 'Ko‘rsatilmagan')}-yil ({position})",
        f"⚙️ Dvigatel hajmi: {ad.get('engine') or 'Ko‘rsatilmagan'}",
        f"⚙️ Uzatish qutisi: {ad.get('transmission') or 'Ko‘rsatilmagan'}",
        f"🛣 Yurgan masofasi: {ad.get('mileage', 'Ko‘rsatilmagan')}",
        f"⛽️ Yoqilg‘i turi: {ad.get('fuel', 'Ko‘rsatilmagan')}",
        f"🎨 Rangi: {ad.get('color') or 'Ko‘rsatilmagan'}",
        f"🚗 Kuzov: {ad.get('body') or 'Ko‘rsatilmagan'}",
        f"⚙️ Uzatma: {ad.get('drive') or 'Ko‘rsatilmagan'}",
        f"🎨 Kraska holati: {ad.get('paint', 'Ko‘rsatilmagan')}",
        f"💰 Narxi: {ad.get('price', 'Kelishiladi')} {currency_label}",
    ]
    if extra:
        lines += ["", "✏️ Qo‘shimcha ma’lumot:", extra]
    lines += ["", f"📍 Manzil: {ad.get('location', 'Ko‘rsatilmagan')}", "", f"📞 Aloqa uchun: {ad.get('phone', 'Ko‘rsatilmagan')}", "", "⤵️⤵️⤵️⤵️⤵️⤵️", "", "DenovAvtoSavdo"]
    return "\n".join(lines)


async def user_ad_decision(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action, ad_id_str = query.data.split("_", 1)
    ad_id = int(ad_id_str)
    ad, photos = get_ad(ad_id)
    if not ad or ad["user_id"] != query.from_user.id:
        await query.message.reply_text("❌ Bu e’lon sizga tegishli emas.")
        return ConversationHandler.END
    if action == "userconfirm" and ad["status"] != "pending":
        await query.message.reply_text("⚠️ Bu e’lon avval yuborilgan yoki bekor qilingan.")
        return ConversationHandler.END
    if action == "usercancel":
        with db() as con:
            con.execute("UPDATE ads SET status='cancelled' WHERE id=?", (ad_id,))
        await query.message.reply_text("❌ E’lon bekor qilindi.", reply_markup=main_menu())
        context.user_data.pop("ad", None)
        return ConversationHandler.END

    with db() as con:
        cur = con.execute("UPDATE ads SET status='sending_admin' WHERE id=? AND status='pending'", (ad_id,))
        if cur.rowcount != 1:
            await query.message.reply_text("⚠️ Bu e’lon allaqachon yuborilmoqda yoki bekor qilingan.")
            return ConversationHandler.END
    admin_caption = (
        f"🆕 *YANGI E’LON №{ad_id}*\n"
        f"👤 Yuboruvchi ID: `{ad['user_id']}`\n"
        f"📅 Sana: {ad['created_at']}\n\n"
        + format_ad(dict(ad))
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ E’lonni tahrirlash", callback_data=f"adminedit_{ad_id}")],
        [InlineKeyboardButton("✅ Tasdiqlash va kanalga joylash", callback_data=f"adminapprove_{ad_id}")],
        [InlineKeyboardButton("❌ E’lonni rad etish", callback_data=f"adminreject_{ad_id}")],
    ])
    try:
        if len(photos) == 1:
            await context.bot.send_photo(ADMIN_ID, photos[0], caption=admin_caption[:1024] if len(admin_caption) <= 1024 else None)
            if len(admin_caption) > 1024:
                await context.bot.send_message(ADMIN_ID, admin_caption)
        else:
            media = [InputMediaPhoto(media=fid, caption=admin_caption[:1024] if i == 0 and len(admin_caption) <= 1024 else None) for i, fid in enumerate(photos[:10])]
            await context.bot.send_media_group(ADMIN_ID, media)
            if len(admin_caption) > 1024:
                await context.bot.send_message(ADMIN_ID, admin_caption)
        await context.bot.send_message(ADMIN_ID, f"🛠 *№{ad_id} e’lon bo‘yicha boshqaruv:*", reply_markup=keyboard, parse_mode="Markdown")
        with db() as con:
            con.execute("UPDATE ads SET status='waiting_admin' WHERE id=? AND status='sending_admin'", (ad_id,))
        await query.message.reply_text(
            "✅ *E’LONINGIZ ADMIN TEKSHIRUVIGA YUBORILDI!*\nTasdiqlansa, kanalga joylanadi.",
            reply_markup=main_menu(), parse_mode="Markdown",
        )
    except TelegramError as e:
        with db() as con:
            con.execute("UPDATE ads SET status='pending' WHERE id=? AND status='sending_admin'", (ad_id,))
        log.exception("Adminga yuborishda xato: %s", e)
        await query.message.reply_text("❌ E’lonni adminga yuborib bo‘lmadi. Keyinroq urinib ko‘ring.")
    context.user_data.pop("ad", None)
    context.user_data.pop("pending_ad_id", None)
    return ConversationHandler.END


ADMIN_EDIT_FIELDS = {"caption": "✏️ E’lon matnini to‘liq tahrirlash", "photos": "📸 Rasmlarni boshqarish"}


def admin_edit_keyboard(ad_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ Butun matnni tahrirlash", callback_data=f"adtext_{ad_id}")],
        [InlineKeyboardButton("📸 Rasmlarni almashtirish", callback_data=f"adphotosreplace_{ad_id}")],
        [InlineKeyboardButton("➕ Rasm qo‘shish", callback_data=f"adphotosadd_{ad_id}")],
        [InlineKeyboardButton("🗑 Rasmlarni o‘chirish", callback_data=f"adphotosdelete_{ad_id}")],
        [InlineKeyboardButton("↩️ Tahrirlashni yakunlash", callback_data=f"adeditdone_{ad_id}")],
    ])


async def admin_edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.from_user.id != ADMIN_ID:
        await q.answer("Bu amal faqat admin uchun.", show_alert=True); return
    await q.answer()
    ad_id = int(q.data.split("_")[1])
    ad, _ = get_ad(ad_id)
    if not ad or ad["status"] != "waiting_admin":
        await q.message.reply_text("⚠️ E’lon tahrirlash uchun mavjud emas."); return
    context.user_data.pop("reject_ad_id", None)
    context.user_data.pop("admin_edit_mode", None)
    context.user_data["admin_edit_ad_id"] = ad_id
    await q.message.reply_text(
        f"✏️ <b>№{ad_id} E’LONNI TAHRIRLASH</b>\nKerakli amalni tanlang. Matnni bitta xabarda to‘liq almashtirishingiz mumkin.",
        reply_markup=admin_edit_keyboard(ad_id), parse_mode="HTML")


async def admin_edit_text_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q=update.callback_query
    if q.from_user.id != ADMIN_ID:
        await q.answer("Bu amal faqat admin uchun.", show_alert=True); return
    await q.answer()
    ad_id=int(q.data.split("_")[1]); ad,_=get_ad(ad_id)
    if not ad or ad["status"] != "waiting_admin":
        await q.message.reply_text("⚠️ E’lon tahrirlash uchun mavjud emas."); return
    context.user_data["admin_edit_ad_id"]=ad_id
    context.user_data["admin_edit_mode"]="caption"
    context.user_data.pop("admin_edit_photos",None)
    text=ad["custom_caption"] or format_ad(dict(ad))
    await q.message.reply_text(
        "✏️ TO‘LIQ E’LON MATNINI TAHRIRLANG\nQuyidagi matnni nusxalab, xohlagancha o‘zgartiring va bitta xabar qilib yuboring. Premium emoji’larni Telegram emoji panelidan qo‘shishingiz mumkin.")
    entities=None
    if ad["custom_entities"]:
        try:
            entities=[__import__("telegram").MessageEntity.de_json(x, context.bot) for x in json.loads(ad["custom_entities"])]
        except Exception:
            entities=None
    await context.bot.send_message(chat_id=q.from_user.id, text=text, entities=entities)


async def admin_photo_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q=update.callback_query
    if q.from_user.id != ADMIN_ID:
        await q.answer("Bu amal faqat admin uchun.", show_alert=True); return
    await q.answer()
    action,ad_id_s=q.data.split("_",1); ad_id=int(ad_id_s)
    ad,photos=get_ad(ad_id)
    if not ad or ad["status"]!="waiting_admin":
        await q.message.reply_text("⚠️ E’lon tahrirlash uchun mavjud emas."); return
    if action=="adphotosdelete":
        with db() as con: con.execute("DELETE FROM ad_photos WHERE ad_id=?",(ad_id,))
        await q.message.reply_text("🗑 E’lon rasmlari o‘chirildi.",reply_markup=admin_edit_keyboard(ad_id)); return
    mode="replace" if action=="adphotosreplace" else "add"
    context.user_data["admin_edit_ad_id"]=ad_id
    context.user_data["admin_edit_mode"]="photos_"+mode
    context.user_data["admin_edit_photos"]=[]
    await q.message.reply_text(
        ("📸 Yangi rasmlarni yuboring. Ular eski rasmlarning o‘rnini egallaydi." if mode=="replace" else "➕ Qo‘shiladigan rasmlarni yuboring." )+
        "\nTugatgach <b>TAYYOR</b> deb yozing. Ko‘pi bilan 10 ta rasm.",parse_mode="HTML")


async def admin_edit_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.from_user.id != ADMIN_ID:
        await q.answer("Bu amal faqat admin uchun.", show_alert=True); return
    await q.answer()
    ad_id = int(q.data.split("_")[1])
    ad, _ = get_ad(ad_id)
    if not ad:
        await q.message.reply_text("E’lon topilmadi."); return
    context.user_data.pop("admin_edit_ad_id", None)
    context.user_data.pop("admin_edit_mode", None)
    await q.message.reply_text(
        f"✅ №{ad_id} e’lon tahriri yakunlandi. Endi tasdiqlashingiz yoki rad etishingiz mumkin.",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✏️ Yana tahrirlash", callback_data=f"adminedit_{ad_id}")],
            [InlineKeyboardButton("✅ Tasdiqlash va kanalga joylash", callback_data=f"adminapprove_{ad_id}")],
            [InlineKeyboardButton("❌ E’lonni rad etish", callback_data=f"adminreject_{ad_id}")],
        ]))


async def admin_edit_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID or not update.message:
        return
    ad_id=context.user_data.get("admin_edit_ad_id")
    mode=context.user_data.get("admin_edit_mode")
    if not ad_id or not mode: return
    ad,_=get_ad(ad_id)
    if not ad or ad["status"]!="waiting_admin":
        context.user_data.pop("admin_edit_mode",None); return
    if mode=="caption":
        message_text=update.message.text or update.message.caption
        if not message_text:
            await update.message.reply_text("❗ To‘liq e’lon matnini matnli xabar qilib yuboring."); return
        entities=update.message.entities if update.message.text else update.message.caption_entities
        entity_data=[e.to_dict() for e in (entities or [])]
        with db() as con:
            con.execute("UPDATE ads SET custom_caption=?, custom_entities=? WHERE id=?",
                        (message_text,json.dumps(entity_data,ensure_ascii=False),ad_id))
        context.user_data.pop("admin_edit_mode",None)
        await update.message.reply_text("✅ Butun e’lon matni va mavjud maxsus emoji entity’lari saqlandi.",reply_markup=admin_edit_keyboard(ad_id)); return
    if mode.startswith("photos_"):
        photos=context.user_data.setdefault("admin_edit_photos",[])
        if update.message.text and update.message.text.strip().upper()=="TAYYOR":
            if not photos:
                await update.message.reply_text("❗ Kamida bitta rasm yuboring."); return
            with db() as con:
                if mode=="photos_replace": con.execute("DELETE FROM ad_photos WHERE ad_id=?",(ad_id,))
                existing=[r[0] for r in con.execute("SELECT file_id FROM ad_photos WHERE ad_id=?",(ad_id,)).fetchall()]
                merged=(existing+photos)[:MAX_PHOTOS]
                con.execute("DELETE FROM ad_photos WHERE ad_id=?",(ad_id,))
                con.executemany("INSERT INTO ad_photos(ad_id,file_id) VALUES(?,?)",[(ad_id,x) for x in merged])
            context.user_data.pop("admin_edit_mode",None); context.user_data.pop("admin_edit_photos",None)
            await update.message.reply_text(f"✅ Rasmlar saqlandi ({len(merged)} ta).",reply_markup=admin_edit_keyboard(ad_id)); return
        if update.message.photo:
            fid=update.message.photo[-1].file_id
            if fid not in photos:
                if len(photos)>=MAX_PHOTOS:
                    await update.message.reply_text("⚠️ Bir martada 10 tagacha rasm yuborish mumkin."); return
                photos.append(fid)
            await update.message.reply_text(f"✅ Rasm qabul qilindi ({len(photos)}/10). Davom eting yoki TAYYOR deb yozing."); return
        await update.message.reply_text("📸 Rasm yuboring yoki TAYYOR deb yozing.")

async def admin_reject_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.from_user.id != ADMIN_ID:
        await q.answer("Bu amal faqat admin uchun.", show_alert=True); return
    await q.answer()
    ad_id = int(q.data.split("_")[1])
    ad, _ = get_ad(ad_id)
    if not ad or ad["status"] != "waiting_admin":
        await q.message.reply_text("⚠️ Bu e’lon rad etish uchun mavjud emas."); return
    context.user_data.pop("admin_edit_field", None)
    context.user_data.pop("admin_edit_mode", None)
    context.user_data.pop("admin_edit_ad_id", None)
    context.user_data.pop("admin_edit_photos", None)
    context.user_data["reject_ad_id"] = ad_id
    await q.message.reply_text(f"❌ *№{ad_id} e’lonni rad etish sababini yozing:*", parse_mode="Markdown")


async def admin_reject_reason(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID or not context.user_data.get("reject_ad_id"):
        return
    ad_id = context.user_data.pop("reject_ad_id")
    reason = (update.message.text or "").strip()
    if not reason:
        context.user_data["reject_ad_id"] = ad_id
        await update.message.reply_text("❗ Rad etish sababini matn ko‘rinishida yozing."); return
    with db() as con:
        cur = con.execute("UPDATE ads SET status='rejected', rejection_reason=? WHERE id=? AND status='waiting_admin'", (reason, ad_id))
        if cur.rowcount != 1:
            await update.message.reply_text("⚠️ Bu e’lon bo‘yicha qaror oldin qabul qilingan."); return
        owner = con.execute("SELECT user_id FROM ads WHERE id=?", (ad_id,)).fetchone()
    await update.message.reply_text(f"❌ №{ad_id} e’lon rad etildi. Sabab saqlandi.")
    try:
        await context.bot.send_message(owner["user_id"], f"❌ <b>E’LONINGIZ RAD ETILDI</b>\n\n📝 <b>Sabab:</b> {escape(reason)}", parse_mode="HTML")
    except TelegramError:
        pass


async def admin_decision(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query.from_user.id != ADMIN_ID:
        await query.answer("Bu tugma faqat administrator uchun.", show_alert=True); return
    await query.answer()
    action, ad_id_str = query.data.split("_", 1)
    ad_id = int(ad_id_str)
    ad, photos = get_ad(ad_id)
    if not ad:
        await query.message.reply_text("E’lon topilmadi."); return
    if ad["status"] != "waiting_admin":
        await query.message.reply_text(f"⚠️ Bu e’lon hozir '{ad['status']}' holatida."); return
    if not photos:
        await query.message.reply_text("⚠️ E’londa rasm yo‘q. Avval rasm qo‘shing, keyin tasdiqlang.", reply_markup=admin_edit_keyboard(ad_id)); return
    with db() as con:
        cur = con.execute("UPDATE ads SET status='publishing' WHERE id=? AND status='waiting_admin'", (ad_id,))
        if cur.rowcount != 1:
            await query.message.reply_text("⚠️ Bu e’lon boshqa jarayonda ko‘rib chiqilmoqda."); return
    caption = format_ad(dict(ad))
    entity_json = ad["custom_entities"] if "custom_entities" in ad.keys() else None
    caption_entities = None
    if entity_json:
        try:
            caption_entities = [__import__("telegram").MessageEntity.de_json(x, context.bot) for x in json.loads(entity_json)]
        except Exception:
            log.exception("Maxsus emoji entity’larini tiklashda xato")
    try:
        if len(photos) == 1:
            sent = await context.bot.send_photo(POST_CHANNEL, photos[0], caption=caption if len(caption) <= 1024 else None, caption_entities=caption_entities if len(caption) <= 1024 else None)
            msg_id = sent.message_id
            if len(caption) > 1024:
                await context.bot.send_message(POST_CHANNEL, caption)
        else:
            media = [InputMediaPhoto(media=fid, caption=caption if i == 0 and len(caption) <= 1024 else None, caption_entities=caption_entities if i == 0 and len(caption) <= 1024 else None) for i, fid in enumerate(photos[:10])]
            sent_media = await context.bot.send_media_group(POST_CHANNEL, media)
            msg_id = sent_media[0].message_id
            if len(caption) > 1024:
                await context.bot.send_message(POST_CHANNEL, caption, entities=caption_entities)
        with db() as con:
            con.execute("UPDATE ads SET status='posted', channel_message_id=? WHERE id=?", (msg_id, ad_id))
        await query.message.reply_text(f"✅ №{ad_id} e’lon kanalga joylandi.")
        try:
            await context.bot.send_message(ad["user_id"], f"🎉 *E’LONINGIZ TASDIQLANDI!*\nKanalimizda joylandi: {MAIN_CHANNEL_URL}", parse_mode="Markdown")
        except TelegramError:
            pass
    except TelegramError as e:
        with db() as con:
            con.execute("UPDATE ads SET status='waiting_admin' WHERE id=? AND status='publishing'", (ad_id,))
        log.exception("Kanalga joylashda xato: %s", e)
        await query.message.reply_text("❌ Kanalga joylab bo‘lmadi. Bot kanal administratori ekanini tekshiring.")


# ================== MENYU HANDLERLARI ==================
async def menu_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
            "👥 Taklif havolasi va 5 ta a’zo sharti hozircha o‘chirilgan. Keyinroq qo‘shamiz.",
            reply_markup=main_menu(),
        )
        return
    if text == MENU_RULES:
        context.user_data.pop("ad", None)
        await update.message.reply_text(rules_text(), reply_markup=main_menu())
        return ConversationHandler.END
    if text == MENU_MY:
        with db() as con:
            rows = con.execute(
                "SELECT id, model, status, created_at FROM ads WHERE user_id=? ORDER BY id DESC LIMIT 10",
                (user_id,),
            ).fetchall()
        if not rows:
            await update.message.reply_text("Hozircha e’lonlaringiz yo‘q.", reply_markup=main_menu())
        else:
            lines = ["📋 Mening e’lonlarim:"]
            for row in rows:
                lines.append(f"🚘 {row['model']} — {row['status']}")
            await update.message.reply_text("\n".join(lines), reply_markup=main_menu())
        context.user_data.pop("ad", None)
        return ConversationHandler.END
    if text == MENU_ADMIN:
        context.user_data.pop("ad", None)
        await update.message.reply_text(
            "👨‍💻 Administrator bilan bog‘lanish: @DAS_Admin",
            reply_markup=main_menu(),
        )
        return ConversationHandler.END

    # Menyu tashqarisidagi oddiy xabarlar uchun foydalanuvchini yo'naltiramiz.
    context.user_data.pop("ad", None)
    await update.message.reply_text(
        "👇 Kerakli bo‘limni menyudan tanlang.", reply_markup=main_menu()
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pending_id = context.user_data.pop("pending_ad_id", None)
    if pending_id:
        with db() as con:
            con.execute("UPDATE ads SET status='cancelled' WHERE id=? AND user_id=? AND status IN ('pending','waiting_admin')", (pending_id, update.effective_user.id))
    context.user_data.pop("ad", None)
    context.user_data.pop("step", None)
    await update.effective_message.reply_text("❌ Joriy jarayon bekor qilindi.", reply_markup=main_menu())
    return ConversationHandler.END


async def error_handler(update, context):
    log.exception("Bot xatosi:", exc_info=context.error)


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable kiritilmagan.")

    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    # Navigatsiya va menyu tugmalari suhbatning barcha bosqichlarida ishlaydi.
    active_menu = filters.Regex(r"^(⬅️ Orqaga qaytish|🔄 Boshidan boshlash|♻️ Botni qayta ishga tushirish|❌ Bekor qilish|🚘 E’lon berish|📋 Mening e’lonlarim|📜 E’lon berish shartlari|👨‍💻 Admin bilan bog‘lanish|👥 Taklif havolam)$")
    state_handlers = {
        MODEL: get_model, YEAR: get_year, POSITION: get_position, ENGINE: get_engine,
        TRANSMISSION: get_transmission, MILEAGE: get_mileage, FUEL: get_fuel,
        COLOR: get_color, BODY: get_body, DRIVE: get_drive, PAINT: get_paint,
        PRICE: get_price, EXTRA: get_extra, LOCATION: get_location, PHONE: get_phone,
        PHOTOS: get_photos,
    }
    states = {}
    for state, handler in state_handlers.items():
        states[state] = [MessageHandler(active_menu, nav_or_menu)]
        if state == PHOTOS:
            states[state].append(MessageHandler(filters.PHOTO, get_photos))
            states[state].append(MessageHandler(filters.TEXT & ~filters.COMMAND, get_photos))
        else:
            if state in CHOICES:
                states[state].append(CallbackQueryHandler(choice_callback, pattern=rf"^pick_{state}_\d+$"))
            states[state].append(MessageHandler(filters.TEXT & ~filters.COMMAND, handler))
    states[CURRENCY] = [
        MessageHandler(active_menu, nav_or_menu),
        CallbackQueryHandler(choice_callback, pattern=rf"^pick_{CURRENCY}_\d+$"),
        MessageHandler(filters.TEXT & ~filters.COMMAND, get_currency),
    ]
    states[REVIEW] = [
        MessageHandler(active_menu, nav_or_menu),
        CallbackQueryHandler(user_ad_decision, pattern=r"^user(confirm|cancel)_\d+$"),
    ]
    conv = ConversationHandler(
        entry_points=[MessageHandler(filters.Regex(r"^🚘 E’lon berish$"), begin_ad)],
        states=states,
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(check_access_button, pattern=r"^check_access$"))
    app.add_handler(CallbackQueryHandler(accept_terms_button, pattern=r"^accept_terms$"))
    app.add_handler(CallbackQueryHandler(admin_edit_start, pattern=r"^adminedit_\d+$"))
    app.add_handler(CallbackQueryHandler(admin_edit_text_start, pattern=r"^adtext_\d+$"))
    app.add_handler(CallbackQueryHandler(admin_photo_action, pattern=r"^adphotos(replace|add|delete)_\d+$"))
    app.add_handler(CallbackQueryHandler(admin_edit_done, pattern=r"^adeditdone_\d+$"))
    app.add_handler(CallbackQueryHandler(admin_reject_start, pattern=r"^adminreject_\d+$"))
    app.add_handler(CallbackQueryHandler(admin_decision, pattern=r"^adminapprove_\d+$"))
    app.add_handler(MessageHandler(filters.User(user_id=ADMIN_ID) & filters.TEXT & ~filters.COMMAND, admin_reject_reason), group=2)
    app.add_handler(MessageHandler(filters.User(user_id=ADMIN_ID) & (filters.TEXT | filters.PHOTO), admin_edit_message), group=3)
    app.add_handler(ChatMemberHandler(track_group_member, ChatMemberHandler.CHAT_MEMBER))
    app.add_handler(ChatMemberHandler(channel_member_update, ChatMemberHandler.CHAT_MEMBER), group=1)
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & ~filters.COMMAND, group_message_gate),
        group=0,
    )
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & ~filters.User(user_id=ADMIN_ID), menu_handler))
    app.add_error_handler(error_handler)

    log.info("Denov Avto Savdo bot ishga tushmoqda.")
    app.run_polling(
        allowed_updates=["message", "callback_query", "chat_member", "my_chat_member"]
    )


if __name__ == "__main__":
    main()
