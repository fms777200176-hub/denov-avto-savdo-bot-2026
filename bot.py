#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Denov Avto Savdo Telegram bot.

Requires: python-telegram-bot==21.6
Environment: BOT_TOKEN, ADMIN_ID, CHANNEL_ID, CHANNEL_URL,
             POST_CHANNEL_ID (optional), GROUP_ID (optional), DATABASE_PATH (optional).
"""
import os
import re
import sqlite3
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton, InputMediaPhoto,
    ChatPermissions,
)
from telegram.constants import ChatMemberStatus
from telegram.error import TelegramError
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ChatMemberHandler, ConversationHandler, ContextTypes, filters,
)

# ------------------------- CONFIG -------------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "8545646821"))
MAIN_CHANNEL = os.getenv("CHANNEL_ID", "@denov_avto_savdo").strip()
MAIN_CHANNEL_URL = os.getenv("CHANNEL_URL", "https://t.me/denov_avto_savdo").strip()
POST_CHANNEL = os.getenv("POST_CHANNEL_ID", MAIN_CHANNEL).strip()
GROUP_ID = os.getenv("GROUP_ID", "@Denov_avto_savdo_chat").strip()
GROUP_URL = os.getenv("GROUP_URL", "https://t.me/Denov_avto_savdo_chat").strip()
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "@DAS_Admin").strip()
DB_PATH = os.getenv("DATABASE_PATH", "bot_data.sqlite3")
MAX_PHOTOS = 10

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("DenovAvtoSavdo")

# Conversation states
(
    MODEL, YEAR, POSITION, ENGINE, TRANSMISSION, MILEAGE, FUEL, COLOR,
    BODY, DRIVE, PAINT, CURRENCY, PRICE, EXTRA, LOCATION, PHONE,
    PHOTOS, REVIEW,
) = range(18)

BACK_TEXT = "⬅️ Orqaga qaytish"
RESTART_TEXT = "🔄 Boshidan boshlash"
BOT_RESTART_TEXT = "♻️ Botni qayta ishga tushirish"
PHOTOS_DONE_TEXT = "✅ Rasmlar tayyor"
PHOTOS_MORE_TEXT = "📸 Hali tayyor emas, yana rasm yuboraman"
MENU_AD = "🚘 E’lon berish"
MENU_MY = "📋 Mening e’lonlarim"
MENU_RULES = "📜 E’lon berish shartlari"
MENU_ADMIN = "👨‍💻 Administrator bilan bog‘lanish"

WELCOME_TEXT = """🚘 DENOV AVTO SAVDO BOTIGA XUSH KELIBSIZ!

Assalomu alaykum! Ushbu bot orqali avtomobilingizni sotish uchun e’lon berishingiz mumkin.

📋 BOT QANDAY ISHLAYDI?
1. Kanalga obuna bo‘lasiz.
2. E’lon berish shartlari bilan tanishib, rozilik bildirasiz.
3. Avtomobil haqidagi savollarga javob berasiz.
4. Rasmlarni yuborasiz.
5. E’loningizni tekshirib, kerak bo‘lsa tahrirlaysiz.
6. E’lon admin ko‘rigiga yuboriladi.
7. Admin tasdiqlasa, kanalga joylanadi.

📌 E’LON BERISH SHARTLARI
• E’lon joylashtirish bepul.
• Ma’lumotlarni to‘g‘ri va aniq kiriting.
• Yolg‘on yoki chalg‘ituvchi ma’lumot yubormang.
• E’lon admin tomonidan tekshiriladi va tasdiqlangandan keyin kanalga joylanadi.

⚠️ DIQQAT! MUHIM OGOHLANTIRISH

📢 Denov Avto Savdo admini foydalanuvchilar yuborgan e’lonlarni kanalga joylashtirish bilan shug‘ullanadi.

🚫 Admin xaridor va sotuvchi o‘rtasidagi oldi-sotdi jarayoniga, pul o‘tkazmalariga, avtomobilning holatiga yoki o‘zaro kelishuvlarga javobgar emas.

⚠️ FIRIBGARLARDAN EHTIYOT BO‘LING!
🚗 Avtomobilni sotib olishdan oldin uning holati va hujjatlarini shaxsan tekshiring.
💰 Pul o‘tkazishdan oldin sotuvchi yoki xaridorning ishonchliligiga ishonch hosil qiling.
🤝 Xaridor va sotuvchi o‘rtasidagi barcha kelishuvlar o‘z javobgarliklarida amalga oshiriladi.

Hurmat bilan, Denov Avto Savdo admini!"""

# ------------------------- DATABASE -------------------------
def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def init_db():
    """Create tables and migrate old SQLite database without deleting data."""
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            invite_link TEXT,
            invite_count INTEGER NOT NULL DEFAULT 0,
            joined_at TEXT,
            terms_accepted INTEGER NOT NULL DEFAULT 0
        )""")
        user_cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
        if "terms_accepted" not in user_cols:
            con.execute("ALTER TABLE users ADD COLUMN terms_accepted INTEGER NOT NULL DEFAULT 0")

        con.execute("""CREATE TABLE IF NOT EXISTS counted_joins (
            user_id INTEGER NOT NULL,
            new_member_id INTEGER NOT NULL UNIQUE,
            joined_at TEXT
        )""")

        con.execute("""CREATE TABLE IF NOT EXISTS ads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            model TEXT, year TEXT, position TEXT, engine TEXT, transmission TEXT,
            mileage TEXT, fuel TEXT, color TEXT, body TEXT, drive TEXT,
            paint TEXT, price TEXT, currency TEXT, extra TEXT, location TEXT,
            phone TEXT, photos TEXT, status TEXT DEFAULT 'draft',
            channel_message_id INTEGER, created_at TEXT
        )""")
        ad_cols = {r[1] for r in con.execute("PRAGMA table_info(ads)")}
        for col in ("engine", "transmission", "body", "drive"):
            if col not in ad_cols:
                con.execute(f"ALTER TABLE ads ADD COLUMN {col} TEXT")

        con.execute("""CREATE TABLE IF NOT EXISTS ad_photos (
            ad_id INTEGER NOT NULL,
            file_id TEXT NOT NULL,
            PRIMARY KEY(ad_id, file_id)
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_ads_user ON ads(user_id, id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_ads_status ON ads(status, id)")


def ensure_user(uid: int):
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(user_id, joined_at) VALUES(?,?)",
            (uid, now_iso()),
        )


def get_user(uid: int):
    ensure_user(uid)
    with db() as con:
        return con.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()


def set_invite(uid: int, link: str):
    with db() as con:
        con.execute("UPDATE users SET invite_link=? WHERE user_id=?", (link, uid))


def add_join(inviter_id: int, new_member_id: int) -> bool:
    if inviter_id == new_member_id:
        return False
    with db() as con:
        try:
            con.execute(
                "INSERT INTO counted_joins(user_id,new_member_id,joined_at) VALUES(?,?,?)",
                (inviter_id, new_member_id, now_iso()),
            )
            con.execute("UPDATE users SET invite_count=invite_count+1 WHERE user_id=?", (inviter_id,))
            return True
        except sqlite3.IntegrityError:
            return False


async def get_personal_invite(update, context):
    uid = update.effective_user.id
    row = get_user(uid)
    if row["invite_link"]:
        link = row["invite_link"]
    else:
        try:
            invite = await context.bot.create_chat_invite_link(
                chat_id=GROUP_ID, name=f"taklif-{uid}", creates_join_request=False
            )
            link = invite.invite_link
            set_invite(uid, link)
        except TelegramError as exc:
            log.exception("Taklif havolasi yaratilmadi: %s", exc)
            await update.effective_message.reply_text(
                "❌ Taklif havolasi yaratilmadi. Bot guruhda administrator ekanini tekshiring.",
                reply_markup=main_menu(),
            )
            return
    row = get_user(uid)
    await update.effective_message.reply_text(
        f"👥 Shaxsiy taklif havolangiz:\n{link}\n\nHisoblangan yangi a’zolar: {row['invite_count']}",
        reply_markup=main_menu(),
    )


def accepted_terms(uid: int) -> bool:
    row = get_user(uid)
    return bool(row and row["terms_accepted"])


def accept_terms(uid: int):
    with db() as con:
        con.execute("UPDATE users SET terms_accepted=1 WHERE user_id=?", (uid,))


def get_ad(ad_id: int):
    with db() as con:
        ad = con.execute("SELECT * FROM ads WHERE id=?", (ad_id,)).fetchone()
        photos = con.execute(
            "SELECT file_id FROM ad_photos WHERE ad_id=? ORDER BY rowid", (ad_id,)
        ).fetchall()
    return ad, [p["file_id"] for p in photos]


def save_ad(uid: int, data: Dict[str, Any], status: str = "draft", ad_id: Optional[int] = None) -> int:
    fields = ["model", "year", "position", "engine", "transmission", "mileage",
              "fuel", "color", "body", "drive", "paint", "price", "currency",
              "extra", "location", "phone"]
    values = [data.get(k, "") for k in fields]
    with db() as con:
        if ad_id is None:
            sql = ("INSERT INTO ads(user_id," + ",".join(fields) +
                   ",status,created_at) VALUES(" + ",".join(["?"] * (len(fields) + 3)) + ")")
            cur = con.execute(sql, [uid] + values + [status, now_iso()])
            ad_id = int(cur.lastrowid)
        else:
            cur = con.execute(
                "UPDATE ads SET " + ",".join(f"{f}=?" for f in fields) +
                ",status=? WHERE id=? AND user_id=?",
                values + [status, ad_id, uid],
            )
            if cur.rowcount != 1:
                raise ValueError("E’lon topilmadi yoki foydalanuvchiga tegishli emas")
            con.execute("DELETE FROM ad_photos WHERE ad_id=?", (ad_id,))
        for fid in data.get("photos", []):
            con.execute("INSERT OR IGNORE INTO ad_photos(ad_id, file_id) VALUES(?, ?)", (ad_id, fid))
    return ad_id


def update_ad_field(ad_id: int, field: str, value: str):
    allowed = {"model", "year", "position", "engine", "transmission", "mileage",
               "fuel", "color", "body", "drive", "paint", "price", "currency",
               "extra", "location", "phone"}
    if field not in allowed:
        raise ValueError("Noto‘g‘ri maydon")
    with db() as con:
        cur = con.execute(
            f"UPDATE ads SET {field}=? WHERE id=? AND status='waiting_admin'",
            (value, ad_id),
        )
        if cur.rowcount != 1:
            raise ValueError("E’lon tahrirlash uchun mavjud emas")


def replace_ad_photos(ad_id: int, photos: List[str]):
    with db() as con:
        row = con.execute("SELECT status FROM ads WHERE id=?", (ad_id,)).fetchone()
        if not row or row["status"] != "waiting_admin":
            raise ValueError("E’lon tahrirlash uchun mavjud emas")
        con.execute("DELETE FROM ad_photos WHERE ad_id=?", (ad_id,))
        for fid in photos[:MAX_PHOTOS]:
            con.execute(
                "INSERT OR IGNORE INTO ad_photos(ad_id,file_id) VALUES(?,?)",
                (ad_id, fid),
            )


def set_ad_status(ad_id: int, old: str, new: str) -> bool:
    with db() as con:
        cur = con.execute(
            "UPDATE ads SET status=? WHERE id=? AND status=?",
            (new, ad_id, old),
        )
        return cur.rowcount == 1


# ------------------------- KEYBOARDS / ACCESS -------------------------
def main_menu():
    return ReplyKeyboardMarkup(
        [[MENU_AD], [MENU_MY], [MENU_RULES], [MENU_ADMIN]],
        resize_keyboard=True,
        is_persistent=True,
    )


def nav_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton(BACK_TEXT), KeyboardButton(RESTART_TEXT)],
         [KeyboardButton(BOT_RESTART_TEXT)]],
        resize_keyboard=True,
        is_persistent=True,
    )


def photo_keyboard():
    return ReplyKeyboardMarkup(
        [[PHOTOS_DONE_TEXT], [PHOTOS_MORE_TEXT],
         [BACK_TEXT, RESTART_TEXT], [BOT_RESTART_TEXT]],
        resize_keyboard=True,
        is_persistent=True,
    )


def access_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Kanalga obuna bo‘lish", url=MAIN_CHANNEL_URL)],
        [InlineKeyboardButton("✅ Shartlarga roziman", callback_data="terms_accept")],
        [InlineKeyboardButton("🔄 Obunani tekshirish", callback_data="access_check")],
    ])


async def is_subscribed(bot, uid: int) -> bool:
    try:
        member = await bot.get_chat_member(MAIN_CHANNEL, uid)
        return member.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
        )
    except TelegramError as exc:
        log.warning("Kanal obunasini tekshirishda xato: %s", exc)
        return False


async def has_user_access(bot, uid: int) -> bool:
    return await is_subscribed(bot, uid) and accepted_terms(uid)


async def show_start_message(message, user, context):
    ensure_user(user.id)
    if accepted_terms(user.id) and await is_subscribed(context.bot, user.id):
        await message.reply_text(
            "👋 Xush kelibsiz!\n\n👇 Pastdagi menyudan kerakli bo‘limni tanlang.",
            reply_markup=main_menu(),
        )
    else:
        await message.reply_text(
            WELCOME_TEXT + "\n\nDavom etish uchun kanalga obuna bo‘ling va shartlarga rozilik bildiring.",
            reply_markup=access_keyboard(),
        )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await show_start_message(update.effective_message, update.effective_user, context)
    return ConversationHandler.END


async def access_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    ensure_user(uid)

    if q.data == "terms_accept":
        if not await is_subscribed(context.bot, uid):
            await q.message.reply_text(
                "📢 Avval kanalga obuna bo‘ling, so‘ng obunani tekshiring.",
                reply_markup=access_keyboard(),
            )
            return
        accept_terms(uid)
        await q.message.reply_text(
            "✅ Shartlarga roziligingiz saqlandi. Xush kelibsiz!\n\n👇 Pastdagi menyudan kerakli bo‘limni tanlang.",
            reply_markup=main_menu(),
        )
        return

    if await is_subscribed(context.bot, uid):
        if accepted_terms(uid):
            await q.message.reply_text(
                "🎉 Kanal obunasi tasdiqlandi!\n\n👇 Pastdagi menyudan kerakli bo‘limni tanlang.",
                reply_markup=main_menu(),
            )
        else:
            await q.message.reply_text(
                "✅ Kanal obunasi tasdiqlandi. Endi shartlarga rozilik bildiring.",
                reply_markup=access_keyboard(),
            )
    else:
        await q.message.reply_text(
            "❌ Kanalga obuna aniqlanmadi. Obuna bo‘ling va qayta tekshiring.",
            reply_markup=access_keyboard(),
        )


# ------------------------- QUESTIONNAIRE -------------------------
ORDER = [
    MODEL, YEAR, POSITION, ENGINE, TRANSMISSION, MILEAGE, FUEL, COLOR,
    BODY, DRIVE, PAINT, CURRENCY, PRICE, EXTRA, LOCATION, PHONE, PHOTOS
]

KEYS = {
    MODEL: "model", YEAR: "year", POSITION: "position", ENGINE: "engine",
    TRANSMISSION: "transmission", MILEAGE: "mileage", FUEL: "fuel",
    COLOR: "color", BODY: "body", DRIVE: "drive", PAINT: "paint",
    CURRENCY: "currency", PRICE: "price", EXTRA: "extra", LOCATION: "location",
    PHONE: "phone", PHOTOS: "photos",
}

PROMPTS = {
    MODEL: "🚘 Avtomobil markasi va modelini yozing. Masalan: Chevrolet Matiz",
    YEAR: "📅 Ishlab chiqarilgan yilini tanlang:",
    POSITION: "🔢 Mashina pozitsiyasini tanlang:",
    ENGINE: "⚙️ Mashina dvigatel hajmini tanlang:",
    TRANSMISSION: "⚙️ Uzatish qutisini tanlang:",
    MILEAGE: "🛣 Yurgan masofasini yozing. Masalan: 161 000 km",
    FUEL: "⛽️ Yoqilg‘i turini tanlang:",
    COLOR: "🎨 Mashina rangini yozing. Bilinmasa: Ko‘rsatilmagan",
    BODY: "🚗 Kuzov turini tanlang:",
    DRIVE: "⚙️ Uzatma turini tanlang:",
    PAINT: "🎨 Kraska holatini tanlang:",
    CURRENCY: "💱 Valyuta turini tanlang:",
    PRICE: "💰 Narxini yozing. Masalan: 45 mln yoki 9300",
    EXTRA: "✏️ Qo‘shimcha ma’lumot yozing yoki ‘Yo‘q’ deb yuboring.",
    LOCATION: "📍 Manzilni yozing. Masalan: Surxondaryo, Denov",
    PHONE: "📞 Telefon raqamingizni yozing. Masalan: +998900722406",
    PHOTOS: "📸 Avtomobil rasmlarini yuboring. 10 tagacha rasm yuborishingiz mumkin. Rasmlar tugagach, ‘✅ Rasmlar tayyor’ tugmasini bosing.",
}

OPTIONS = {
    YEAR: [str(y) for y in range(1990, 2028)],
    POSITION: [
        "1-pozitsiya", "2-pozitsiya", "3-pozitsiya", "4-pozitsiya",
        "5-pozitsiya", "Standart", "Full", "LT", "LS",
    ],
    ENGINE: [
        "0.8", "1.0", "1.2", "1.3", "1.4", "1.5", "1.6", "1.8",
        "2.0", "2.2", "2.4", "2.5", "3.0", "3.5", "4.0",
    ],
    TRANSMISSION: [
        "Mexanika", "Avtomat", "Variator (CVT)", "Robot", "DSG", "Tiptronik",
    ],
    FUEL: [
        "Benzin", "Metan", "Propan", "Elektr", "Gibrid",
        "Benzin + Metan", "Benzin + Propan",
    ],
    BODY: [
        "Sedan", "Xetchbek", "Universal", "Krossover", "SUV", "Kupe",
        "Miniven", "Pikap", "Kabriolet", "Liftbek",
    ],
    DRIVE: ["Oldi", "Orqa", "To‘liq"],
    PAINT: [
        "Toza", "Kraskasi bor", "Qisman bo‘yalgan",
        "To‘liq bo‘yalgan", "Pyatno bor", "Ko‘rsatilmagan",
    ],
    CURRENCY: ["🇺🇿 So‘m", "🇺🇸 Dollar"],
}

CUSTOM_STATES = {POSITION, ENGINE, TRANSMISSION, FUEL, BODY}


def current_ad(context):
    return context.user_data.setdefault("ad", {"photos": []})


def choice_keyboard(state: int):
    opts = OPTIONS[state]
    per_row = 3 if state in (YEAR, ENGINE, POSITION) else 2
    rows = []
    for i in range(0, len(opts), per_row):
        rows.append([
            InlineKeyboardButton(v, callback_data=f"pick:{state}:{i+j}")
            for j, v in enumerate(opts[i:i + per_row])
        ])
    if state in CUSTOM_STATES:
        rows.append([
            InlineKeyboardButton(
                "✏️ Boshqa qiymatni yozish",
                callback_data=f"custom:{state}",
            )
        ])
    return InlineKeyboardMarkup(rows)


async def ask_step(message, context, state: int, notice: Optional[str] = None):
    context.user_data["step"] = state
    prompt = (notice + "\n\n" if notice else "") + PROMPTS[state]

    if state == PHOTOS:
        await message.reply_text(prompt, reply_markup=photo_keyboard())
    elif state in OPTIONS:
        await message.reply_text(prompt, reply_markup=choice_keyboard(state))
        await message.reply_text(
            "⬇️ Navigatsiya tugmalari pastda.",
            reply_markup=nav_keyboard(),
        )
    else:
        await message.reply_text(prompt, reply_markup=nav_keyboard())


async def begin_ad(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await has_user_access(context.bot, update.effective_user.id):
        await show_start_message(
            update.effective_message, update.effective_user, context
        )
        return ConversationHandler.END

    context.user_data["ad"] = {"photos": []}
    context.user_data.pop("edit_field", None)
    await ask_step(update.effective_message, context, MODEL)
    return MODEL


async def restart_ad(update, context):
    context.user_data["ad"] = {"photos": []}
    context.user_data.pop("edit_field", None)
    context.user_data.pop("pending_ad_id", None)
    await ask_step(
        update.effective_message, context, MODEL,
        "🔄 Yangi e’lon boshlandi.",
    )
    return MODEL


async def back_step(update, context):
    state = context.user_data.get("step", MODEL)

    if state == REVIEW:
        await show_preview(update.effective_message, context)
        return REVIEW

    try:
        idx = ORDER.index(state)
    except ValueError:
        idx = 0

    if idx <= 0:
        await update.effective_message.reply_text(
            "Bu birinchi savol. Boshidan boshlash tugmasidan foydalaning.",
            reply_markup=nav_keyboard(),
        )
        return MODEL

    previous = ORDER[idx - 1]
    await ask_step(update.effective_message, context, previous)
    return previous


NAV_TEXTS = {BACK_TEXT, RESTART_TEXT, BOT_RESTART_TEXT}
MENU_TEXTS = {MENU_AD, MENU_MY, MENU_RULES, MENU_ADMIN}


async def nav_or_menu(update, context):
    text = (update.effective_message.text or "").strip()

    if text == BACK_TEXT:
        return await back_step(update, context)

    if text == RESTART_TEXT:
        return await restart_ad(update, context)

    if text == BOT_RESTART_TEXT:
        context.user_data.clear()
        await show_start_message(
            update.effective_message, update.effective_user, context
        )
        return ConversationHandler.END

    if text in MENU_TEXTS:
        return await menu_handler(update, context)

    return context.user_data.get("step", MODEL)


async def text_answer(update, context):
    state = context.user_data.get("step", MODEL)
    text = (update.message.text or "").strip()

    if not text:
        await update.message.reply_text(
            "Iltimos, javobni yozing.", reply_markup=nav_keyboard()
        )
        return state

    if state == YEAR and (
        not text.isdigit() or not 1990 <= int(text) <= 2027
    ):
        await update.message.reply_text(
            "Yil 1990–2027 oralig‘ida bo‘lishi kerak.",
            reply_markup=choice_keyboard(YEAR),
        )
        return YEAR

    if state == PHONE and len(re.sub(r"\D", "", text)) < 9:
        await update.message.reply_text(
            "Telefon raqami to‘liq emas. Qayta yozing.",
            reply_markup=nav_keyboard(),
        )
        return PHONE

    if state == EXTRA and text.lower() in ("yo‘q", "yoq", "yo'q", "-"):
        text = ""

    current_ad(context)[KEYS[state]] = text

    if context.user_data.pop("edit_field", False):
        await show_preview(update.message, context)
        return REVIEW

    next_state = ORDER[ORDER.index(state) + 1]
    await ask_step(update.message, context, next_state)
    return next_state


async def choice_callback(update, context):
    q = update.callback_query
    await q.answer()
    parts = q.data.split(":")
    state = int(parts[1])

    if parts[0] == "custom":
        context.user_data["step"] = state
        context.user_data["edit_field"] = bool(
            context.user_data.get("edit_field")
        )
        await q.message.reply_text(
            "✏️ Kerakli qiymatni yozing:",
            reply_markup=nav_keyboard(),
        )
        return state

    index = int(parts[2])
    value = OPTIONS[state][index]

    if state == CURRENCY:
        value = "so‘m" if "So‘m" in value else "dollar"

    current_ad(context)[KEYS[state]] = value

    if context.user_data.pop("edit_field", False):
        await show_preview(q.message, context)
        return REVIEW

    next_state = ORDER[ORDER.index(state) + 1]
    await ask_step(q.message, context, next_state)
    return next_state


async def photo_answer(update, context):
    ad = current_ad(context)
    text = (update.message.text or "").strip()

    if update.message.photo:
        fid = update.message.photo[-1].file_id

        if fid not in ad["photos"]:
            if len(ad["photos"]) >= MAX_PHOTOS:
                await update.message.reply_text(
                    f"⚠️ Eng ko‘pi bilan {MAX_PHOTOS} ta rasm yuborish mumkin.",
                    reply_markup=photo_keyboard(),
                )
                return PHOTOS
            ad["photos"].append(fid)

        await update.message.reply_text(
            f"✅ Rasm qabul qilindi: {len(ad['photos'])}/{MAX_PHOTOS}. "
            "Yana rasm yuboring yoki tayyor tugmasini bosing.",
            reply_markup=photo_keyboard(),
        )
        return PHOTOS

    if text == PHOTOS_MORE_TEXT:
        await update.message.reply_text(
            "Mayli, yana rasmlarni yuboravering.",
            reply_markup=photo_keyboard(),
        )
        return PHOTOS

    if text != PHOTOS_DONE_TEXT:
        await update.message.reply_text(
            "Rasm yuboring yoki ‘✅ Rasmlar tayyor’ tugmasini bosing.",
            reply_markup=photo_keyboard(),
        )
        return PHOTOS

    if not ad["photos"]:
        await update.message.reply_text(
            "Avval kamida bitta rasm yuboring.",
            reply_markup=photo_keyboard(),
        )
        return PHOTOS

    await show_preview(update.message, context)
    return REVIEW


# ------------------------- AD FORMAT / USER PREVIEW -------------------------
def format_ad(ad: Dict[str, Any]) -> str:
    year = str(ad.get("year") or "Ko‘rsatilmagan")
    if year != "Ko‘rsatilmagan" and not year.endswith("-yil"):
        year += "-yil"

    lines = [
        f"🚗❤️‍🔥 {ad.get('model') or 'Avtomobil'} SOTILADI!",
        f"📅 Ishlab chiqarilgan yili: {year} ({ad.get('position') or 'Ko‘rsatilmagan'})",
        f"⚙️ Dvigatel hajmi: {ad.get('engine') or 'Ko‘rsatilmagan'}",
        f"⚙️ Uzatish qutisi: {ad.get('transmission') or 'Ko‘rsatilmagan'}",
        f"🛣 Yurgan masofasi: {ad.get('mileage') or 'Ko‘rsatilmagan'}",
        f"⛽️ Yoqilg‘i turi: {ad.get('fuel') or 'Ko‘rsatilmagan'}",
        f"🎨 Rangi: {ad.get('color') or 'Ko‘rsatilmagan'}",
        f"🚗 Kuzov: {ad.get('body') or 'Ko‘rsatilmagan'}",
        f"⚙️ Uzatma: {ad.get('drive') or 'Ko‘rsatilmagan'}",
        f"🎨 Kraska holati: {ad.get('paint') or 'Ko‘rsatilmagan'}",
        f"💰 Narxi: {ad.get('price') or 'Kelishiladi'} {ad.get('currency') or 'so‘m'}",
    ]

    if ad.get("extra"):
        lines += ["✏️ Qo‘shimcha ma’lumot:", str(ad["extra"])]

    lines += [
        f"📍 Manzil: {ad.get('location') or 'Ko‘rsatilmagan'}",
        f"📞 Aloqa uchun: {ad.get('phone') or 'Ko‘rsatilmagan'}",
        "⤵️⤵️⤵️⤵️⤵️⤵️",
        "",
        "DenovAvtoSavdo",
    ]
    return "\n".join(lines)


EDIT_FIELDS = [
    (MODEL, "🚘 Model"),
    (YEAR, "📅 Yil"),
    (POSITION, "🔢 Pozitsiya"),
    (ENGINE, "⚙️ Dvigatel"),
    (TRANSMISSION, "⚙️ Uzatish qutisi"),
    (MILEAGE, "🛣 Yurgan masofa"),
    (FUEL, "⛽ Yoqilg‘i"),
    (COLOR, "🎨 Rang"),
    (BODY, "🚗 Kuzov"),
    (DRIVE, "⚙️ Uzatma"),
    (PAINT, "🎨 Kraska"),
    (CURRENCY, "💱 Valyuta"),
    (PRICE, "💰 Narx"),
    (EXTRA, "✏️ Qo‘shimcha ma’lumot"),
    (LOCATION, "📍 Manzil"),
    (PHONE, "📞 Telefon"),
    (PHOTOS, "📸 Rasmlar"),
]


def user_edit_keyboard():
    rows = []
    for i in range(0, len(EDIT_FIELDS), 2):
        rows.append([
            InlineKeyboardButton(
                EDIT_FIELDS[j][1],
                callback_data=f"useredit:{EDIT_FIELDS[j][0]}",
            )
            for j in range(i, min(i + 2, len(EDIT_FIELDS)))
        ])

    rows.append([
        InlineKeyboardButton(
            "⬅️ E’longa qaytish", callback_data="userpreview"
        )
    ])
    return InlineKeyboardMarkup(rows)


async def show_preview(message, context):
    ad = current_ad(context)

    await message.reply_text(
        "📋 E’loningizni tekshiring:\n\n" + format_ad(ad) +
        f"\n\n📸 Rasmlar soni: {len(ad.get('photos', []))}",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✏️ Tahrirlash", callback_data="useredit_menu")],
            [InlineKeyboardButton("✅ E’lonni yuborish", callback_data="user_submit")],
            [InlineKeyboardButton("❌ Bekor qilish", callback_data="user_cancel")],
        ]),
    )

    await message.reply_text(
        "👇 Kerak bo‘lsa, pastdagi navigatsiya tugmalaridan foydalaning.",
        reply_markup=nav_keyboard(),
    )


async def user_review_callback(update, context):
    q = update.callback_query
    await q.answer()

    if q.data == "useredit_menu":
        await q.message.reply_text(
            "Qaysi ma’lumotni o‘zgartirmoqchisiz?",
            reply_markup=user_edit_keyboard(),
        )
        return REVIEW

    if q.data == "userpreview":
        await show_preview(q.message, context)
        return REVIEW

    if q.data.startswith("useredit:"):
        state = int(q.data.split(":")[1])
        context.user_data["step"] = state
        context.user_data["edit_field"] = True

        if state == PHOTOS:
            context.user_data["ad"]["photos"] = []
            await q.message.reply_text(
                "📸 Rasmlarni qaytadan yuboring (1–10 ta). "
                "Eski rasmlar almashtiriladi. Tugagach ‘Rasmlar tayyor’ni bosing.",
                reply_markup=photo_keyboard(),
            )
            return PHOTOS

        await ask_step(q.message, context, state)
        return state

    if q.data == "user_cancel":
        context.user_data.clear()
        await q.message.reply_text(
            "❌ E’lon bekor qilindi.", reply_markup=main_menu()
        )
        return ConversationHandler.END

    if q.data == "user_submit":
        ad = current_ad(context)

        if not ad.get("photos"):
            await q.message.reply_text("Avval kamida bitta rasm yuboring.")
            return REVIEW

        try:
            ad_id = save_ad(q.from_user.id, ad, status="waiting_admin")
        except Exception:
            log.exception("E’lon bazaga saqlanmadi")
            await q.message.reply_text(
                "❌ E’lonni saqlashda xato yuz berdi. Qayta urinib ko‘ring."
            )
            return REVIEW

        try:
            await send_admin_ad(context, ad_id)
            await q.message.reply_text(
                "✅ E’lon admin ko‘rigiga yuborildi. Tasdiqlansa kanalga joylanadi.",
                reply_markup=main_menu(),
            )
        except TelegramError as exc:
            log.exception("Adminga yuborish xatosi: %s", exc)
            set_ad_status(ad_id, "waiting_admin", "failed_send")
            await q.message.reply_text(
                "❌ E’lonni adminga yuborib bo‘lmadi. Keyinroq urinib ko‘ring.",
                reply_markup=main_menu(),
            )

        context.user_data.clear()
        return ConversationHandler.END

    return REVIEW


# ------------------------- ADMIN REVIEW / EDIT -------------------------
def admin_keyboard(ad_id: int):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ E’lonni tahrirlash", callback_data=f"admin_edit:{ad_id}")],
        [InlineKeyboardButton("✅ Tasdiqlash va kanalga joylash", callback_data=f"admin_approve:{ad_id}")],
        [InlineKeyboardButton("❌ E’lonni rad etish", callback_data=f"admin_reject:{ad_id}")],
    ])


async def send_admin_ad(context, ad_id: int):
    ad, photos = get_ad(ad_id)

    if not ad:
        raise ValueError("E’lon topilmadi")

    text = (
        f"🆕 Yangi e’lon #{ad_id}\n"
        f"Yuboruvchi ID: {ad['user_id']}\n\n"
        f"{format_ad(dict(ad))}"
    )

    if len(photos) == 1:
        await context.bot.send_photo(ADMIN_ID, photos[0])
    else:
        media = [InputMediaPhoto(fid) for fid in photos[:MAX_PHOTOS]]
        await context.bot.send_media_group(ADMIN_ID, media)

    await context.bot.send_message(
        ADMIN_ID, text, reply_markup=admin_keyboard(ad_id)
    )


def admin_edit_keyboard(ad_id: int):
    rows = []

    for i in range(0, len(EDIT_FIELDS), 2):
        rows.append([
            InlineKeyboardButton(
                EDIT_FIELDS[j][1],
                callback_data=f"aeditfield:{ad_id}:{EDIT_FIELDS[j][0]}",
            )
            for j in range(i, min(i + 2, len(EDIT_FIELDS)))
        ])

    rows.append([
        InlineKeyboardButton(
            "⬅️ Admin menyusiga qaytish",
            callback_data=f"admin_back:{ad_id}",
        )
    ])
    return InlineKeyboardMarkup(rows)


async def admin_callback(update, context):
    q = update.callback_query

    if q.from_user.id != ADMIN_ID:
        await q.answer("Bu tugma faqat admin uchun.", show_alert=True)
        return

    await q.answer()
    action, *parts = q.data.split(":")
    ad_id = int(parts[0])
    ad, photos = get_ad(ad_id)

    if not ad:
        await q.message.reply_text("❌ E’lon topilmadi.")
        return

    if action == "admin_edit":
        if ad["status"] != "waiting_admin":
            await q.message.reply_text(
                "Bu e’lon endi tahrirlash uchun ochiq emas."
            )
            return

        await q.message.reply_text(
            f"✏️ E’lon #{ad_id} — o‘zgartirmoqchi bo‘lgan bo‘limni tanlang.\n"
            "Har bir o‘zgarish darhol bazaga saqlanadi.",
            reply_markup=admin_edit_keyboard(ad_id),
        )
        return

    if action == "admin_back":
        await q.message.reply_text(
            f"E’lon #{ad_id} bo‘yicha admin amallari:",
            reply_markup=admin_keyboard(ad_id),
        )
        return

    if action == "aeditfield":
        state = int(parts[1])

        if ad["status"] != "waiting_admin":
            await q.message.reply_text("Bu e’lon tahrirlash uchun ochiq emas.")
            return

        context.user_data["admin_edit"] = {
            "ad_id": ad_id, "state": state, "photos": []
        }

        if state == PHOTOS:
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton(
                    "➕ Rasmlarga qo‘shish",
                    callback_data=f"aphoto_mode:{ad_id}:add",
                )],
                [InlineKeyboardButton(
                    "🔄 Rasmlarni almashtirish",
                    callback_data=f"aphoto_mode:{ad_id}:replace",
                )],
                [InlineKeyboardButton(
                    "⬅️ Orqaga", callback_data=f"admin_edit:{ad_id}"
                )],
            ])
            await q.message.reply_text(
                "📸 Rasmlar bilan nima qilamiz?", reply_markup=kb
            )
            return

        if state in OPTIONS:
            await q.message.reply_text(
                PROMPTS[state], reply_markup=choice_keyboard(state)
            )
            context.user_data["admin_edit"]["choice_state"] = state
            return

        await q.message.reply_text(
            f"✏️ {dict(EDIT_FIELDS).get(state, 'Maydon')} uchun yangi qiymatni yuboring.\n"
            "Bekor qilish uchun /cancel yuboring."
        )
        return

    if action == "aphoto_mode":
        mode = parts[1]
        context.user_data["admin_edit"] = {
            "ad_id": ad_id,
            "state": PHOTOS,
            "photos": [],
            "photo_mode": mode,
        }
        await q.message.reply_text(
            "📸 Endi rasmlarni yuboring. 10 tagacha. Tugatish uchun /done yuboring.\n"
            "Rasmlar /done bosilganda bazaga saqlanadi."
        )
        return

    if action in ("admin_approve", "admin_reject"):
        if ad["status"] != "waiting_admin":
            await q.message.reply_text(
                f"⚠️ Bu e’lon hozir '{ad['status']}' holatida. "
                "Qayta qaror qabul qilib bo‘lmaydi."
            )
            return

        if action == "admin_reject":
            if not set_ad_status(ad_id, "waiting_admin", "rejected"):
                await q.message.reply_text(
                    "Bu e’lon bo‘yicha qaror allaqachon qabul qilingan."
                )
                return

            await q.message.reply_text(f"❌ E’lon #{ad_id} rad etildi.")

            try:
                await context.bot.send_message(
                    ad["user_id"],
                    f"❌ E’loningiz (#{ad_id}) admin tomonidan rad etildi.",
                )
            except TelegramError:
                pass
            return

        if not set_ad_status(ad_id, "waiting_admin", "publishing"):
            await q.message.reply_text(
                "E’lon boshqa jarayonda yoki oldin ko‘rib chiqilgan."
            )
            return

        ad, photos = get_ad(ad_id)

        try:
            caption = format_ad(dict(ad))

            if not photos:
                raise ValueError("E’londa rasm yo‘q")

            if len(photos) == 1:
                sent = await context.bot.send_photo(
                    POST_CHANNEL, photos[0], caption=caption[:1024]
                )
                message_id = sent.message_id

                if len(caption) > 1024:
                    await context.bot.send_message(
                        POST_CHANNEL, caption[1024:]
                    )
            else:
                media = [
                    InputMediaPhoto(
                        fid, caption=caption[:1024] if i == 0 else None
                    )
                    for i, fid in enumerate(photos[:MAX_PHOTOS])
                ]
                sent_media = await context.bot.send_media_group(
                    POST_CHANNEL, media
                )
                message_id = sent_media[0].message_id

                if len(caption) > 1024:
                    await context.bot.send_message(
                        POST_CHANNEL, caption[1024:]
                    )

            with db() as con:
                con.execute(
                    "UPDATE ads SET status='posted', channel_message_id=? WHERE id=?",
                    (message_id, ad_id),
                )

            await q.message.reply_text(
                f"✅ E’lon #{ad_id} kanalga joylandi."
            )

            try:
                await context.bot.send_message(
                    ad["user_id"],
                    f"🎉 E’loningiz tasdiqlandi va kanalga joylandi!\n{MAIN_CHANNEL_URL}",
                )
            except TelegramError:
                pass

        except Exception as exc:
            log.exception("Kanalga joylash xatosi: %s", exc)
            set_ad_status(ad_id, "publishing", "waiting_admin")
            await q.message.reply_text(
                "❌ Kanalga joylash amalga oshmadi. Bot kanalda admin ekanini va rasm borligini tekshiring."
            )


# ------------------------- ADMIN EDIT INPUTS -------------------------
async def admin_edit_choice(update, context):
    q = update.callback_query

    if q.from_user.id != ADMIN_ID:
        await q.answer("Faqat admin uchun.", show_alert=True)
        return

    await q.answer()
    parts = q.data.split(":")
    state = int(parts[1])
    data = context.user_data.get("admin_edit")

    if not data or data.get("state") != state:
        await q.message.reply_text(
            "Tahrirlash sessiyasi topilmadi. E’lon menyusidan qayta boshlang."
        )
        return

    if parts[0] == "custom":
        data.pop("choice_state", None)
        await q.message.reply_text(
            "✏️ Yangi qiymatni yozib yuboring. Bekor qilish uchun /cancel yuboring."
        )
        return

    value = OPTIONS[state][int(parts[2])]

    if state == CURRENCY:
        value = "so‘m" if "So‘m" in value else "dollar"

    update_ad_field(data["ad_id"], KEYS[state], value)
    ad_id = data["ad_id"]
    context.user_data.pop("admin_edit", None)

    await q.message.reply_text(
        f"✅ {dict(EDIT_FIELDS)[state]} yangilandi va saqlandi.",
        reply_markup=admin_keyboard(ad_id),
    )


async def admin_edit_text(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    data = context.user_data.get("admin_edit")

    if not data or data.get("state") == PHOTOS or data.get("choice_state"):
        return

    text = (update.message.text or "").strip()

    if text == "/cancel":
        ad_id = data["ad_id"]
        context.user_data.pop("admin_edit", None)
        await update.message.reply_text(
            "Tahrirlash bekor qilindi. Saqlangan oldingi o‘zgarishlar saqlanib qoldi.",
            reply_markup=admin_keyboard(ad_id),
        )
        return

    state = data["state"]

    if state == YEAR and (
        not text.isdigit() or not 1990 <= int(text) <= 2027
    ):
        await update.message.reply_text(
            "Yil 1990–2027 oralig‘ida bo‘lishi kerak. Qayta yuboring."
        )
        return

    if state == PHONE and len(re.sub(r"\D", "", text)) < 9:
        await update.message.reply_text(
            "Telefon raqami to‘liq emas. Qayta yuboring."
        )
        return

    if state == EXTRA and text.lower() in ("yo‘q", "yoq", "yo'q", "-"):
        text = ""

    ad_id = data["ad_id"]
    update_ad_field(ad_id, KEYS[state], text)
    context.user_data.pop("admin_edit", None)

    await update.message.reply_text(
        "✅ O‘zgarish bazaga saqlandi.",
        reply_markup=admin_keyboard(ad_id),
    )


async def admin_edit_photo_message(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    data = context.user_data.get("admin_edit")

    if not data or data.get("state") != PHOTOS:
        return

    if update.message.text and update.message.text.strip() == "/done":
        ad_id = data["ad_id"]
        new_photos = data.get("photos", [])

        if not new_photos:
            await update.message.reply_text(
                "Hech qanday yangi rasm kelmadi. Rasmlarni yuboring yoki /cancel yuboring."
            )
            return

        ad, old_photos = get_ad(ad_id)

        if data.get("photo_mode") == "add":
            merged = old_photos + [p for p in new_photos if p not in old_photos]
        else:
            merged = new_photos

        if len(merged) > MAX_PHOTOS:
            await update.message.reply_text(
                f"Jami rasmlar {MAX_PHOTOS} tadan oshmasligi kerak. "
                f"Hozir {len(merged)} ta bo‘ldi. /cancel qiling va qayta boshlang."
            )
            return

        replace_ad_photos(ad_id, merged)
        context.user_data.pop("admin_edit", None)

        await update.message.reply_text(
            f"✅ Rasmlar saqlandi. Jami: {len(merged)} ta.",
            reply_markup=admin_keyboard(ad_id),
        )
        return

    if update.message.text and update.message.text.strip() == "/cancel":
        ad_id = data["ad_id"]
        context.user_data.pop("admin_edit", None)

        await update.message.reply_text(
            "Rasm tahriri bekor qilindi. Eski rasmlar saqlanib qoldi.",
            reply_markup=admin_keyboard(ad_id),
        )
        return

    if update.message.photo:
        photos = data.setdefault("photos", [])
        fid = update.message.photo[-1].file_id

        if fid not in photos and len(photos) < MAX_PHOTOS:
            photos.append(fid)

        await update.message.reply_text(
            f"📸 Qabul qilindi: {len(photos)}/{MAX_PHOTOS}. "
            "Davom eting yoki /done yuboring."
        )


# ------------------------- USER MENU -------------------------
async def menu_handler(update, context):
    if not update.message or not update.message.text:
        return ConversationHandler.END

    text = update.message.text.strip()
    uid = update.effective_user.id
    ensure_user(uid)

    if text == MENU_AD:
        return await begin_ad(update, context)

    if text == MENU_RULES:
        await update.message.reply_text(
            WELCOME_TEXT, reply_markup=main_menu()
        )
        return ConversationHandler.END

    if text == MENU_MY:
        with db() as con:
            rows = con.execute(
                "SELECT id,model,status,created_at FROM ads "
                "WHERE user_id=? ORDER BY id DESC LIMIT 10",
                (uid,),
            ).fetchall()

        if not rows:
            msg = "Hozircha e’lonlaringiz yo‘q."
        else:
            status_names = {
                "waiting_admin": "Admin ko‘rigida",
                "posted": "Kanalga joylangan",
                "rejected": "Rad etilgan",
                "failed_send": "Yuborishda xato",
                "cancelled": "Bekor qilingan",
            }
            msg = "📋 Mening e’lonlarim:\n" + "\n".join(
                f"#{r['id']} — {r['model']} — "
                f"{status_names.get(r['status'], r['status'])}"
                for r in rows
            )

        await update.message.reply_text(msg, reply_markup=main_menu())
        return ConversationHandler.END

    if text == MENU_ADMIN:
        await update.message.reply_text(
            f"👨‍💻 Administrator bilan bog‘lanish: {ADMIN_USERNAME}",
            reply_markup=main_menu(),
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "👇 Pastdagi menyudan kerakli bo‘limni tanlang.",
        reply_markup=main_menu(),
    )
    return ConversationHandler.END


# ------------------------- OPTIONAL GROUP SUBSCRIPTION GATE -------------------------
def is_target_group(chat):
    if not chat:
        return False

    configured = str(GROUP_ID).strip()

    if configured.lstrip("-").isdigit():
        return chat.id == int(configured)

    return (
        (getattr(chat, "username", None) or "").lower()
        == configured.lstrip("@").lower()
    )


def is_target_channel(chat):
    if not chat:
        return False

    configured = str(MAIN_CHANNEL).strip()

    if configured.lstrip("-").isdigit():
        return chat.id == int(configured)

    return (
        (getattr(chat, "username", None) or "").lower()
        == configured.lstrip("@").lower()
    )


async def track_group_member(update, context):
    cm = update.chat_member

    if not cm or not is_target_group(cm.chat) or not cm.invite_link:
        return

    old_status = cm.old_chat_member.status
    new_status = cm.new_chat_member.status

    joined = (
        old_status in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED)
        and new_status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
        )
    )

    if not joined:
        return

    link = cm.invite_link.invite_link

    with db() as con:
        inviter = con.execute(
            "SELECT user_id FROM users WHERE invite_link=?", (link,)
        ).fetchone()

    if inviter:
        add_join(inviter["user_id"], cm.new_chat_member.user.id)


async def group_message_gate(update, context):
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if (
        not message or not user or user.is_bot or not chat
        or chat.type not in ("group", "supergroup")
    ):
        return

    if not is_target_group(chat):
        return

    if await is_subscribed(context.bot, user.id):
        return

    try:
        await message.delete()
    except TelegramError:
        pass

    try:
        await context.bot.restrict_chat_member(
            chat.id, user.id,
            ChatPermissions(can_send_messages=False),
        )
        await context.bot.send_message(
            chat.id,
            f"📢 {user.mention_html()} guruhda yozish uchun avval "
            f"<a href='{MAIN_CHANNEL_URL}'>kanalga obuna bo‘ling</a>.",
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except TelegramError as exc:
        log.warning("Guruh a’zosi cheklanmadi: %s", exc)


async def channel_member_update(update, context):
    cm = update.chat_member

    if not cm:
        return

    configured = str(MAIN_CHANNEL).strip()
    matches = (
        cm.chat.id == int(configured)
        if configured.lstrip("-").isdigit()
        else (cm.chat.username or "").lower()
        == configured.lstrip("@").lower()
    )

    if not matches:
        return

    new_status = cm.new_chat_member.status

    if new_status in (
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.OWNER,
    ):
        try:
            await context.bot.restrict_chat_member(
                GROUP_ID,
                cm.new_chat_member.user.id,
                ChatPermissions(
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
        except TelegramError as exc:
            log.warning("Guruhdagi cheklov yechilmadi: %s", exc)


# ------------------------- ERROR / MAIN -------------------------
async def error_handler(update, context):
    log.exception(
        "Botda ishlov berilmagan xato", exc_info=context.error
    )


def main():
    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN environment variable kiritilmagan."
        )

    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    nav_filter = filters.Regex(
        r"^(⬅️ Orqaga qaytish|🔄 Boshidan boshlash|"
        r"♻️ Botni qayta ishga tushirish|🚘 E’lon berish|"
        r"📋 Mening e’lonlarim|📜 E’lon berish shartlari|"
        r"👨‍💻 Administrator bilan bog‘lanish)$"
    )

    states = {}

    for state in ORDER:
        if state == PHOTOS:
            states[state] = [
                MessageHandler(nav_filter, nav_or_menu),
                MessageHandler(filters.PHOTO, photo_answer),
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, photo_answer
                ),
            ]

        elif state in OPTIONS:
            states[state] = [
                MessageHandler(nav_filter, nav_or_menu),
                CallbackQueryHandler(
                    choice_callback, pattern=r"^(pick|custom):"
                ),
            ]

        else:
            states[state] = [
                MessageHandler(nav_filter, nav_or_menu),
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, text_answer
                ),
            ]

    states[REVIEW] = [
        MessageHandler(nav_filter, nav_or_menu),
        CallbackQueryHandler(
            user_review_callback,
            pattern=r"^(useredit_menu|userpreview|useredit:|user_submit$|user_cancel$)",
        ),
    ]

    conv = ConversationHandler(
        entry_points=[
            MessageHandler(
                filters.Regex(r"^🚘 E’lon berish$"), begin_ad
            )
        ],
        states=states,
        fallbacks=[CommandHandler("start", start)],
        allow_reentry=True,
        per_chat=True,
        per_user=True,
        per_message=False,
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("start", start))

    app.add_handler(
        CallbackQueryHandler(
            access_callback,
            pattern=r"^(terms_accept|access_check)$",
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            admin_callback,
            pattern=r"^(admin_edit|admin_back|aeditfield|aphoto_mode|admin_approve|admin_reject):",
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            admin_edit_choice,
            pattern=r"^(pick|custom):",
        ),
        group=1,
    )

    app.add_handler(
        MessageHandler(
            filters.User(user_id=ADMIN_ID) & filters.PHOTO,
            admin_edit_photo_message,
        ),
        group=1,
    )

    app.add_handler(
        MessageHandler(
            filters.User(user_id=ADMIN_ID)
            & filters.TEXT & ~filters.COMMAND,
            admin_edit_text,
        ),
        group=1,
    )

    app.add_handler(
        MessageHandler(
            filters.User(user_id=ADMIN_ID)
            & filters.TEXT & filters.COMMAND,
            admin_edit_photo_message,
        ),
        group=1,
    )

    app.add_handler(
        ChatMemberHandler(
            track_group_member, ChatMemberHandler.CHAT_MEMBER
        ),
        group=1,
    )

    app.add_handler(
        ChatMemberHandler(
            channel_member_update, ChatMemberHandler.CHAT_MEMBER
        ),
        group=2,
    )

    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & ~filters.COMMAND,
            group_message_gate,
        ),
        group=3,
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            menu_handler,
        ),
        group=4,
    )

    app.add_error_handler(error_handler)

    log.info("Denov Avto Savdo bot ishga tushmoqda.")

    app.run_polling(
        allowed_updates=[
            "message", "callback_query", "chat_member", "my_chat_member"
        ]
    )


if __name__ == "__main__":
    main()
