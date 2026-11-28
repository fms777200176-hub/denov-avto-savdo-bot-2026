import os, re, sqlite3, logging
from datetime import datetime
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton, InputMediaPhoto,
    ChatPermissions
)
from telegram.constants import ChatMemberStatus
from telegram.error import TelegramError
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ChatMemberHandler,
    ConversationHandler, ContextTypes, filters
)

# ===================== SOZLAMALAR =====================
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

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("DenovAvtoSavdo")

(MODEL, YEAR, POSITION, ENGINE, TRANSMISSION, MILEAGE, FUEL, COLOR, BODY,
 DRIVE, PAINT, CURRENCY, PRICE, EXTRA, LOCATION, PHONE, PHOTOS, REVIEW, EDIT) = range(19)

BACK_TEXT = "⬅️ Orqaga qaytish"
RESTART_TEXT = "🔄 Boshidan boshlash"
BOT_RESTART_TEXT = "♻️ Botni qayta ishga tushirish"
MENU_AD = "🚘 E’lon berish"
MENU_MY = "📋 Mening e’lonlarim"
MENU_RULES = "📜 E’lon berish shartlari"
MENU_ADMIN = "👨‍💻 Administrator bilan bog‘lanish"

WELCOME_TEXT = """🚘 DENOV AVTO SAVDO BOTIGA XUSH KELIBSIZ!

Assalomu alaykum! Ushbu bot orqali avtomobilingizni sotish uchun e’lon berishingiz mumkin.

📋 BOT QANDAY ISHLAYDI?
1. Kanalga obuna bo‘lasiz va shartlarga rozilik bildirasiz.
2. Avtomobil haqidagi savollarga javob berasiz.
3. 10 tagacha rasm yuborasiz.
4. E’loningizni tekshirib, kerak bo‘lsa tahrirlaysiz.
5. E’lon admin ko‘rigiga yuboriladi.
6. Admin tasdiqlasa, e’lon kanalga joylanadi.

📌 E’LON BERISH SHARTLARI
• E’lon joylashtirish bepul.
• Ma’lumotlar to‘g‘ri va aniq bo‘lishi kerak.
• Yolg‘on yoki chalg‘ituvchi ma’lumot yuborish taqiqlanadi.
• E’lon admin tomonidan tekshiriladi va tasdiqlangandan keyin kanalga joylanadi.

⚠️ DIQQAT! MUHIM OGOHLANTIRISH

📢 Denov Avto Savdo admini foydalanuvchilar yuborgan e’lonlarni kanalga joylashtirish bilan shug‘ullanadi.

🚫 Admin xaridor va sotuvchi o‘rtasidagi oldi-sotdi jarayoniga, pul o‘tkazmalariga, avtomobilning holatiga yoki o‘zaro kelishuvlarga javobgar emas.

⚠️ FIRIBGARLARDAN EHTIYOT BO‘LING!
🚗 Avtomobilni sotib olishdan oldin uning holati va hujjatlarini shaxsan tekshiring.
💰 Pul o‘tkazishdan oldin sotuvchi yoki xaridorning ishonchliligiga ishonch hosil qiling.
🤝 Xaridor va sotuvchi o‘rtasidagi barcha kelishuvlar o‘z javobgarliklarida amalga oshiriladi.

Hurmat bilan, Denov Avto Savdo admini!"""

# ===================== BAZA =====================
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, invite_link TEXT,
            invite_count INTEGER NOT NULL DEFAULT 0,
            joined_at TEXT, terms_accepted INTEGER NOT NULL DEFAULT 0)""")

        cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
        if "terms_accepted" not in cols:
            con.execute("ALTER TABLE users ADD COLUMN terms_accepted INTEGER NOT NULL DEFAULT 0")

        con.execute("""CREATE TABLE IF NOT EXISTS counted_joins(
            user_id INTEGER NOT NULL, new_member_id INTEGER NOT NULL UNIQUE,
            joined_at TEXT)""")

        con.execute("""CREATE TABLE IF NOT EXISTS ads(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            model TEXT, year TEXT, position TEXT, engine TEXT, transmission TEXT,
            mileage TEXT, fuel TEXT, color TEXT, body TEXT, drive TEXT, paint TEXT,
            price TEXT, currency TEXT, extra TEXT, location TEXT, phone TEXT,
            photos TEXT, status TEXT DEFAULT 'draft',
            channel_message_id INTEGER, created_at TEXT)""")

        cols = {r[1] for r in con.execute("PRAGMA table_info(ads)")}
        for name in ("engine", "transmission", "body", "drive"):
            if name not in cols:
                con.execute(f"ALTER TABLE ads ADD COLUMN {name} TEXT")

        con.execute("""CREATE TABLE IF NOT EXISTS ad_photos(
            ad_id INTEGER NOT NULL, file_id TEXT NOT NULL,
            PRIMARY KEY(ad_id,file_id))""")

def ensure_user(uid):
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(user_id,joined_at) VALUES(?,?)",
            (uid, datetime.utcnow().isoformat())
        )

def accepted_terms(uid):
    ensure_user(uid)
    with db() as con:
        row = con.execute(
            "SELECT terms_accepted FROM users WHERE user_id=?", (uid,)
        ).fetchone()
        return bool(row and row[0])

def accept_terms(uid):
    with db() as con:
        con.execute(
            "UPDATE users SET terms_accepted=1 WHERE user_id=?", (uid,)
        )

def get_ad(ad_id):
    with db() as con:
        ad = con.execute("SELECT * FROM ads WHERE id=?", (ad_id,)).fetchone()
        photos = con.execute(
            "SELECT file_id FROM ad_photos WHERE ad_id=? ORDER BY rowid",
            (ad_id,)
        ).fetchall()
    return ad, [x["file_id"] for x in photos]

def save_ad(uid, data, status="draft", ad_id=None):
    fields = (
        "model","year","position","engine","transmission","mileage",
        "fuel","color","body","drive","paint","price","currency",
        "extra","location","phone"
    )
    values = [data.get(k, "") for k in fields]

    with db() as con:
        if ad_id:
            con.execute(
                "UPDATE ads SET " +
                ",".join(f"{k}=?" for k in fields) +
                ",status=? WHERE id=? AND user_id=?",
                values + [status, ad_id, uid]
            )
            con.execute("DELETE FROM ad_photos WHERE ad_id=?", (ad_id,))
            new_id = ad_id
        else:
            cur = con.execute(
                "INSERT INTO ads(user_id," + ",".join(fields) +
                ",status,created_at) VALUES(" +
                ",".join(["?"] * (len(fields) + 3)) + ")",
                [uid] + values + [status, datetime.utcnow().isoformat()]
            )
            new_id = cur.lastrowid

        for fid in data.get("photos", []):
            con.execute(
                "INSERT OR IGNORE INTO ad_photos(ad_id,file_id) VALUES(?,?)",
                (new_id, fid)
            )
    return new_id

# ===================== MENYU / OBUNA =====================
def main_menu():
    return ReplyKeyboardMarkup(
        [[MENU_AD], [MENU_MY], [MENU_RULES], [MENU_ADMIN]],
        resize_keyboard=True, is_persistent=True
    )

def nav_keyboard():
    return ReplyKeyboardMarkup(
        [[BACK_TEXT, RESTART_TEXT], [BOT_RESTART_TEXT]],
        resize_keyboard=True, is_persistent=True
    )

def access_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Kanalga obuna bo‘lish", url=MAIN_CHANNEL_URL)],
        [InlineKeyboardButton("✅ Shartlarga roziman", callback_data="accept_terms")],
        [InlineKeyboardButton("🔄 Obunani tekshirish", callback_data="check_access")]
    ])

async def is_subscribed(bot, uid):
    try:
        m = await bot.get_chat_member(MAIN_CHANNEL, uid)
        return m.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER
        )
    except TelegramError as e:
        log.warning("Obunani tekshirish xatosi: %s", e)
        return False

async def show_start(update, context):
    uid = update.effective_user.id
    ensure_user(uid)

    if accepted_terms(uid) and await is_subscribed(context.bot, uid):
        await update.effective_message.reply_text(
            "👋 Xush kelibsiz! Asosiy menyudan kerakli bo‘limni tanlang 👇",
            reply_markup=main_menu()
        )
    else:
        await update.effective_message.reply_text(
            WELCOME_TEXT +
            "\n\nDavom etish uchun kanalga obuna bo‘ling va shartlarga rozilik bildiring.",
            reply_markup=access_keyboard()
        )

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await show_start(update, context)
    return ConversationHandler.END

async def access_callback(update, context):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    ensure_user(uid)

    if q.data == "accept_terms":
        if not await is_subscribed(context.bot, uid):
            await q.message.reply_text(
                "Avval kanalga obuna bo‘ling, keyin obunani tekshiring.",
                reply_markup=access_keyboard()
            )
            return

        accept_terms(uid)
        await q.message.reply_text(
            "✅ Shartlarga roziligingiz saqlandi. Xush kelibsiz!",
            reply_markup=main_menu()
        )
        return

    if await is_subscribed(context.bot, uid):
        if accepted_terms(uid):
            await q.message.reply_text("🎉 Hammasi tayyor!", reply_markup=main_menu())
        else:
            await q.message.reply_text(
                "Kanal obunasi tasdiqlandi. Endi shartlarga rozilik bildiring.",
                reply_markup=access_keyboard()
            )
    else:
        await q.message.reply_text(
            "❌ Kanalga obuna aniqlanmadi. Obuna bo‘lib qayta tekshiring.",
            reply_markup=access_keyboard()
        )

async def require_access(update, context):
    uid = update.effective_user.id

    if not await is_subscribed(context.bot, uid):
        await update.effective_message.reply_text(
            "📢 Botdan foydalanish uchun kanalga obuna bo‘ling.",
            reply_markup=access_keyboard()
        )
        return False

    if not accepted_terms(uid):
        await update.effective_message.reply_text(
            WELCOME_TEXT + "\n\nShartlarga rozilik bildiring.",
            reply_markup=access_keyboard()
        )
        return False

    return True

# ===================== ANKETA =====================
ORDER = [
    MODEL,YEAR,POSITION,ENGINE,TRANSMISSION,MILEAGE,FUEL,COLOR,
    BODY,DRIVE,PAINT,CURRENCY,PRICE,EXTRA,LOCATION,PHONE,PHOTOS
]

KEYS = {
    MODEL:"model", YEAR:"year", POSITION:"position", ENGINE:"engine",
    TRANSMISSION:"transmission", MILEAGE:"mileage", FUEL:"fuel",
    COLOR:"color", BODY:"body", DRIVE:"drive", PAINT:"paint",
    CURRENCY:"currency", PRICE:"price", EXTRA:"extra",
    LOCATION:"location", PHONE:"phone", PHOTOS:"photos"
}

PROMPTS = {
    MODEL:"🚘 Avtomobil markasi va modelini yozing. Masalan: Chevrolet Matiz",
    YEAR:"📅 Ishlab chiqarilgan yilini tanlang:",
    POSITION:"🔢 Mashina pozitsiyasini tanlang:",
    ENGINE:"⚙️ Dvigatel hajmini tanlang:",
    TRANSMISSION:"⚙️ Uzatish qutisini tanlang:",
    MILEAGE:"🛣 Yurgan masofasini yozing. Masalan: 161 000 km",
    FUEL:"⛽️ Yoqilg‘i turini tanlang:",
    COLOR:"🎨 Mashina rangini yozing. Bilinmasa: Ko‘rsatilmagan",
    BODY:"🚗 Kuzov turini tanlang:",
    DRIVE:"⚙️ Uzatma turini tanlang:",
    PAINT:"🎨 Kraska holatini tanlang:",
    CURRENCY:"💱 Valyuta turini tanlang:",
    PRICE:"💰 Narxini yozing. Masalan: 45 mln yoki 9300",
    EXTRA:"✏️ Qo‘shimcha ma’lumot yozing yoki Yo‘q deb yuboring.",
    LOCATION:"📍 Manzilni yozing. Masalan: Surxondaryo, Denov",
    PHONE:"📞 Telefon raqamingizni yozing. Masalan: +998900722406",
    PHOTOS:"📸 Avtomobil rasmlarini yuboring. 10 tagacha rasm yuborishingiz mumkin. Rasmlar tugagach, pastdagi ‘Rasmlar tayyor’ tugmasini bosing."
}

OPTIONS = {
    YEAR:[str(y) for y in range(1990,2028)],
    POSITION:["1-pozitsiya","2-pozitsiya","3-pozitsiya","4-pozitsiya","5-pozitsiya","Standart","Full","LT","LS"],
    ENGINE:["0.8","1.0","1.2","1.3","1.4","1.5","1.6","1.8","2.0","2.2","2.4","2.5","3.0","3.5","4.0"],
    TRANSMISSION:["Mexanika","Avtomat","Variator (CVT)","Robot","DSG","Tiptronik"],
    FUEL:["Benzin","Metan","Propan","Elektr","Gibrid"],
    BODY:["Sedan","Xetchbek","Universal","Krossover","SUV","Kupe","Miniven","Pikap","Kabriolet","Liftbek"],
    DRIVE:["Oldi","Orqa","To‘liq"],
    PAINT:["Toza","Kraskasi bor","Qisman bo‘yalgan","To‘liq bo‘yalgan","Ko‘rsatilmagan"],
    CURRENCY:["🇺🇿 So‘m","🇺🇸 Dollar"]
}

def choice_keyboard(state):
    opts = OPTIONS[state]
    rows = []
    per = 3 if state in (YEAR, ENGINE, POSITION) else 2

    for i in range(0, len(opts), per):
        rows.append([
            InlineKeyboardButton(
                x, callback_data="pick:" + str(state) + ":" + str(i+j)
            )
            for j, x in enumerate(opts[i:i+per])
        ])

    if state in (POSITION, ENGINE, TRANSMISSION, FUEL, BODY):
        rows.append([
            InlineKeyboardButton(
                "✏️ Boshqa qiymatni yozish",
                callback_data=f"custom:{state}"
            )
        ])

    return InlineKeyboardMarkup(rows)

def nav_or_menu_filter():
    return filters.Regex(
        r"^(⬅️ Orqaga qaytish|🔄 Boshidan boshlash|♻️ Botni qayta ishga tushirish|🚘 E’lon berish|📋 Mening e’lonlarim|📜 E’lon berish shartlari|👨‍💻 Administrator bilan bog‘lanish)$"
    )

async def ask_step(message, context, state, notice=None):
    context.user_data["step"] = state
    txt = (notice + "\n\n" if notice else "") + PROMPTS[state]

    if state == PHOTOS:
        kb = ReplyKeyboardMarkup([
            ["✅ Rasmlar tayyor"],
            ["📸 Hali tayyor emas, yana rasm yuboraman"],
            [BACK_TEXT, RESTART_TEXT],
            [BOT_RESTART_TEXT]
        ], resize_keyboard=True, is_persistent=True)
        await message.reply_text(txt, reply_markup=kb)

    elif state in OPTIONS:
        await message.reply_text(txt, reply_markup=choice_keyboard(state))
        await message.reply_text(
            "⬇️ Navigatsiya tugmalari pastda.",
            reply_markup=nav_keyboard()
        )
    else:
        await message.reply_text(txt, reply_markup=nav_keyboard())

async def begin_ad(update, context):
    if not await require_access(update, context):
        return ConversationHandler.END

    context.user_data["ad"] = {"photos":[]}
    context.user_data.pop("edit_field", None)
    await ask_step(update.effective_message, context, MODEL)
    return MODEL

async def restart_ad(update, context):
    context.user_data.pop("pending_ad_id", None)
    context.user_data.pop("edit_field", None)
    context.user_data["ad"] = {"photos":[]}
    await ask_step(
        update.effective_message, context, MODEL,
        "🔄 Yangi e’lon boshlandi."
    )
    return MODEL

async def back_step(update, context):
    cur = context.user_data.get("step", MODEL)

    if cur == REVIEW:
        await show_preview(update.effective_message, context)
        return REVIEW

    if cur == PHOTOS:
        prev = PHONE
    else:
        idx = ORDER.index(cur) if cur in ORDER else 0
        if idx == 0:
            await update.effective_message.reply_text(
                "Bu birinchi savol. Boshidan boshlash tugmasidan foydalaning.",
                reply_markup=nav_keyboard()
            )
            return MODEL
        prev = ORDER[idx-1]

    await ask_step(update.effective_message, context, prev)
    return prev

async def nav_or_menu(update, context):
    t = update.effective_message.text.strip()

    if t == BACK_TEXT:
        return await back_step(update, context)

    if t == RESTART_TEXT:
        return await restart_ad(update, context)

    if t == BOT_RESTART_TEXT:
        context.user_data.clear()
        await show_start(update, context)
        return ConversationHandler.END

    return await menu_handler(update, context)

async def get_text(update, context):
    state = context.user_data.get("step", MODEL)
    val = (update.message.text or "").strip()

    if not val:
        await update.message.reply_text(
            "Iltimos, javobni yozing.", reply_markup=nav_keyboard()
        )
        return state

    if state == YEAR and (not val.isdigit() or not 1990 <= int(val) <= 2027):
        await ask_step(
            update.message, context, YEAR,
            "⚠️ 1990–2027 oralig‘idagi yilni tanlang."
        )
        return YEAR

    if state == PHONE and len(re.sub(r"\D", "", val)) < 9:
        await update.message.reply_text(
            "Telefon raqami to‘liq emas. Qayta kiriting.",
            reply_markup=nav_keyboard()
        )
        return PHONE

    if state == EXTRA and val.lower() in ("yo‘q","yoq","yo'q","-"):
        val = ""

    ad = context.user_data.setdefault("ad", {"photos":[]})
    ad[KEYS[state]] = val

    if context.user_data.get("edit_field"):
        context.user_data.pop("edit_field", None)
        await show_preview(update.message, context)
        return REVIEW

    idx = ORDER.index(state)
    nxt = ORDER[idx+1]
    await ask_step(update.message, context, nxt)
    return nxt

async def choice_callback(update, context):
    q = update.callback_query
    await q.answer()
    parts = q.data.split(":")

    if parts[0] == "custom":
        state = int(parts[1])
        context.user_data["step"] = state
        await q.message.reply_text(
            "✏️ Qiymatni yozib yuboring.",
            reply_markup=nav_keyboard()
        )
        return state

    state = int(parts[1])
    index = int(parts[2])
    value = OPTIONS[state][index]

    if state == CURRENCY:
        value = "so‘m" if "So‘m" in value else "dollar"

    context.user_data.setdefault("ad", {"photos":[]})[KEYS[state]] = value

    if context.user_data.get("edit_field"):
        context.user_data.pop("edit_field", None)
        await show_preview(q.message, context)
        return REVIEW

    nxt = ORDER[ORDER.index(state)+1]
    await ask_step(q.message, context, nxt)
    return nxt

async def get_photos(update, context):
    ad = context.user_data.setdefault("ad", {"photos":[]})

    if update.message.photo:
        fid = update.message.photo[-1].file_id

        if fid not in ad["photos"]:
            if len(ad["photos"]) >= MAX_PHOTOS:
                await update.message.reply_text(
                    f"⚠️ Eng ko‘pi bilan {MAX_PHOTOS} ta rasm yuborish mumkin.",
                    reply_markup=nav_keyboard()
                )
                return PHOTOS
            ad["photos"].append(fid)

        await update.message.reply_text(
            f"✅ Rasm qabul qilindi: {len(ad['photos'])}/{MAX_PHOTOS}. "
            "Yana rasm yuboring yoki tayyor tugmasini bosing.",
            reply_markup=ReplyKeyboardMarkup([
                ["✅ Rasmlar tayyor"],
                ["📸 Hali tayyor emas, yana rasm yuboraman"],
                [BACK_TEXT, RESTART_TEXT],
                [BOT_RESTART_TEXT]
            ], resize_keyboard=True, is_persistent=True)
        )
        return PHOTOS

    t = (update.message.text or "").strip()

    if t == "📸 Hali tayyor emas, yana rasm yuboraman":
        await update.message.reply_text(
            "Mayli, yana rasmlarni yuboravering.",
            reply_markup=nav_keyboard()
        )
        return PHOTOS

    if t != "✅ Rasmlar tayyor":
        await update.message.reply_text(
            "Rasm yuboring yoki ‘✅ Rasmlar tayyor’ tugmasini bosing.",
            reply_markup=nav_keyboard()
        )
        return PHOTOS

    if not ad["photos"]:
        await update.message.reply_text(
            "Avval kamida bitta rasm yuboring.",
            reply_markup=nav_keyboard()
        )
        return PHOTOS

    context.user_data["step"] = REVIEW
    await show_preview(update.message, context)
    return REVIEW

# ===================== E'LON FORMAT / PREVIEW =====================
def format_ad(ad):
    currency = ad.get("currency") or "so‘m"

    lines = [
        f"🚗❤️‍🔥 {ad.get('model','Avtomobil')} SOTILADI!",
        f"📅 Ishlab chiqarilgan yili: {ad.get('year','Ko‘rsatilmagan')}-yil ({ad.get('position','Ko‘rsatilmagan')})",
        f"⚙️ Dvigatel hajmi: {ad.get('engine') or 'Ko‘rsatilmagan'}",
        f"⚙️ Uzatish qutisi: {ad.get('transmission') or 'Ko‘rsatilmagan'}",
        f"🛣 Yurgan masofasi: {ad.get('mileage','Ko‘rsatilmagan')}",
        f"⛽️ Yoqilg‘i turi: {ad.get('fuel','Ko‘rsatilmagan')}",
        f"🎨 Rangi: {ad.get('color') or 'Ko‘rsatilmagan'}",
        f"🚗 Kuzov: {ad.get('body') or 'Ko‘rsatilmagan'}",
        f"⚙️ Uzatma: {ad.get('drive') or 'Ko‘rsatilmagan'}",
        f"🎨 Kraska holati: {ad.get('paint','Ko‘rsatilmagan')}",
        f"💰 Narxi: {ad.get('price','Kelishiladi')} {currency}"
    ]

    if ad.get("extra"):
        lines += ["✏️ Qo‘shimcha ma’lumot:", ad["extra"]]

    lines += [
        f"📍 Manzil: {ad.get('location','Ko‘rsatilmagan')}",
        f"📞 Aloqa uchun: {ad.get('phone','Ko‘rsatilmagan')}",
        "⤵️⤵️⤵️⤵️⤵️⤵️",
        "",
        "DenovAvtoSavdo"
    ]
    return "\n".join(lines)

EDIT_FIELDS = [
    (MODEL,"🚘 Model"),(YEAR,"📅 Yil"),(POSITION,"🔢 Pozitsiya"),
    (ENGINE,"⚙️ Dvigatel"),(TRANSMISSION,"⚙️ Uzatish qutisi"),
    (MILEAGE,"🛣 Yurgan masofa"),(FUEL,"⛽ Yoqilg‘i"),
    (COLOR,"🎨 Rang"),(BODY,"🚗 Kuzov"),(DRIVE,"⚙️ Uzatma"),
    (PAINT,"🎨 Kraska"),(CURRENCY,"💱 Valyuta"),(PRICE,"💰 Narx"),
    (EXTRA,"✏️ Qo‘shimcha ma’lumot"),(LOCATION,"📍 Manzil"),
    (PHONE,"📞 Telefon"),(PHOTOS,"📸 Rasmlar")
]

def edit_keyboard():
    rows = []
    for i in range(0, len(EDIT_FIELDS), 2):
        rows.append([
            InlineKeyboardButton(
                EDIT_FIELDS[j][1],
                callback_data=f"edit:{EDIT_FIELDS[j][0]}"
            )
            for j in range(i, min(i+2, len(EDIT_FIELDS)))
        ])
    rows.append([
        InlineKeyboardButton(
            "⬅️ Ko‘rishga qaytish",
            callback_data="preview_back"
        )
    ])
    return InlineKeyboardMarkup(rows)

async def show_preview(message, context):
    ad = context.user_data["ad"]

    await message.reply_text(
        "📋 E’loningizni tekshiring:\n\n" +
        format_ad(ad) +
        f"\n\n📸 Rasmlar soni: {len(ad.get('photos',[]))}",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✏️ Tahrirlash", callback_data="edit_menu")],
            [InlineKeyboardButton("✅ E’lonni yuborish", callback_data="submit_ad")],
            [InlineKeyboardButton("❌ Bekor qilish", callback_data="cancel_ad")]
        ])
    )

    await message.reply_text(
        "Kerak bo‘lsa, pastdagi navigatsiya tugmalaridan foydalaning.",
        reply_markup=nav_keyboard()
    )

async def review_callback(update, context):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id

    if q.data == "edit_menu":
        await q.message.reply_text(
            "Qaysi ma’lumotni o‘zgartirmoqchisiz?",
            reply_markup=edit_keyboard()
        )
        return REVIEW

    if q.data == "preview_back":
        await show_preview(q.message, context)
        return REVIEW

    if q.data.startswith("edit:"):
        state = int(q.data.split(":")[1])
        context.user_data["step"] = state
        context.user_data["edit_field"] = True

        if state == PHOTOS:
            await q.message.reply_text(
                f"Hozir {len(context.user_data['ad'].get('photos',[]))} ta rasm bor. "
                "Yangi rasmlarni yuboring; eski rasmlar o‘rniga yangilari ishlatiladi. "
                "Tugagach ‘Rasmlar tayyor’ni bosing.",
                reply_markup=ReplyKeyboardMarkup([
                    ["✅ Rasmlar tayyor"],
                    [BACK_TEXT, RESTART_TEXT],
                    [BOT_RESTART_TEXT]
                ], resize_keyboard=True)
            )
            context.user_data["ad"]["photos"] = []
            return PHOTOS

        await ask_step(q.message, context, state)
        return state

    if q.data == "cancel_ad":
        context.user_data.clear()
        await q.message.reply_text(
            "❌ E’lon bekor qilindi.",
            reply_markup=main_menu()
        )
        return ConversationHandler.END

    if q.data == "submit_ad":
        ad = context.user_data.get("ad", {})

        if not ad.get("photos"):
            await q.message.reply_text("Kamida bitta rasm bo‘lishi kerak.")
            return REVIEW

        ad_id = save_ad(uid, ad, "waiting_admin")
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"adminapprove:{ad_id}"),
            InlineKeyboardButton("❌ Rad etish", callback_data=f"adminreject:{ad_id}")
        ]])

        try:
            photos = ad["photos"]
            ad_caption = format_ad(ad)

            if len(photos) == 1:
                await context.bot.send_photo(
                    ADMIN_ID, photos[0], caption=ad_caption[:1024]
                )
                if len(ad_caption) > 1024:
                    await context.bot.send_message(ADMIN_ID, ad_caption[1024:])
            else:
                media = [
                    InputMediaPhoto(
                        fid, caption=ad_caption[:1024] if i == 0 else None
                    )
                    for i, fid in enumerate(photos)
                ]
                await context.bot.send_media_group(ADMIN_ID, media)
                if len(ad_caption) > 1024:
                    await context.bot.send_message(ADMIN_ID, ad_caption[1024:])

            await context.bot.send_message(
                ADMIN_ID,
                f"🆕 E’lon #{ad_id}\nYuboruvchi ID: {uid}\nAdmin qarori:",
                reply_markup=kb
            )

            await q.message.reply_text(
                "✅ E’lon admin ko‘rigiga yuborildi. Tasdiqlansa kanalga joylanadi.",
                reply_markup=main_menu()
            )

        except TelegramError as e:
            log.exception("Adminga yuborilmadi: %s", e)
            with db() as con:
                con.execute(
                    "UPDATE ads SET status='failed_send' WHERE id=?", (ad_id,)
                )
            await q.message.reply_text(
                "❌ E’lonni adminga yuborib bo‘lmadi. Keyinroq urinib ko‘ring.",
                reply_markup=main_menu()
            )

        context.user_data.clear()
        return ConversationHandler.END

    return REVIEW

async def admin_decision(update, context):
    q = update.callback_query

    if q.from_user.id != ADMIN_ID:
        await q.answer("Bu tugma faqat admin uchun.", show_alert=True)
        return

    await q.answer()
    action, aid = q.data.split(":")
    aid = int(aid)
    ad, photos = get_ad(aid)

    if not ad or ad["status"] != "waiting_admin":
        await q.message.reply_text("Bu e’lon topilmadi yoki oldin ko‘rib chiqilgan.")
        return

    if action == "adminreject":
        with db() as con:
            con.execute("UPDATE ads SET status='rejected' WHERE id=?", (aid,))

        await q.message.reply_text(f"❌ E’lon #{aid} rad etildi.")

        try:
            await context.bot.send_message(
                ad["user_id"],
                f"❌ E’loningiz (#{aid}) admin tomonidan rad etildi."
            )
        except TelegramError:
            pass
        return

    try:
        caption = format_ad(dict(ad))

        if len(photos) == 1:
            sent = await context.bot.send_photo(
                POST_CHANNEL, photos[0], caption=caption[:1024]
            )
            msgid = sent.message_id
            if len(caption) > 1024:
                await context.bot.send_message(POST_CHANNEL, caption[1024:])
        else:
            media = [
                InputMediaPhoto(
                    fid, caption=caption[:1024] if i == 0 else None
                )
                for i, fid in enumerate(photos)
            ]
            sent = await context.bot.send_media_group(POST_CHANNEL, media)
            msgid = sent[0].message_id
            if len(caption) > 1024:
                await context.bot.send_message(POST_CHANNEL, caption[1024:])

        with db() as con:
            con.execute(
                "UPDATE ads SET status='posted',channel_message_id=? WHERE id=?",
                (msgid, aid)
            )

        await q.message.reply_text(f"✅ E’lon #{aid} kanalga joylandi.")

        try:
            await context.bot.send_message(
                ad["user_id"],
                f"🎉 E’loningiz tasdiqlandi va kanalga joylandi!\n{MAIN_CHANNEL_URL}"
            )
        except TelegramError:
            pass

    except TelegramError as e:
        log.exception("Kanalga joylash xatosi: %s", e)
        await q.message.reply_text(
            "❌ Kanalga joylash amalga oshmadi. Bot kanalda admin ekanini tekshiring."
        )

# ===================== MENYU / QOLGAN HANDLERLAR =====================
async def cancel(update, context):
    context.user_data.clear()
    await update.effective_message.reply_text(
        "Jarayon bekor qilindi.", reply_markup=main_menu()
    )
    return ConversationHandler.END

async def menu_handler(update, context):
    if not update.message or not update.message.text:
        return ConversationHandler.END

    t = update.message.text.strip()
    uid = update.effective_user.id
    ensure_user(uid)

    if t == MENU_AD:
        return await begin_ad(update, context)

    if t == MENU_RULES:
        await update.message.reply_text(WELCOME_TEXT, reply_markup=main_menu())
        return ConversationHandler.END

    if t == MENU_MY:
        with db() as con:
            rows = con.execute(
                "SELECT id,model,status,created_at FROM ads "
                "WHERE user_id=? ORDER BY id DESC LIMIT 10",
                (uid,)
            ).fetchall()

        if not rows:
            msg = "Hozircha e’lonlaringiz yo‘q."
        else:
            msg = "📋 Mening e’lonlarim:\n" + "\n".join(
                f"#{r['id']} — {r['model']} — {r['status']}"
                for r in rows
            )

        await update.message.reply_text(msg, reply_markup=main_menu())
        return ConversationHandler.END

    if t == MENU_ADMIN:
        await update.message.reply_text(
            f"👨‍💻 Administrator bilan bog‘lanish: {ADMIN_USERNAME}",
            reply_markup=main_menu()
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "Kerakli bo‘limni menyudan tanlang.",
        reply_markup=main_menu()
    )
    return ConversationHandler.END

# Eski botdagi muhokama guruhida kanalga obuna bo‘lmaganlarni cheklash funksiyasi saqlangan.
def target_group(chat):
    if not chat:
        return False

    c = str(GROUP_ID).strip()
    return (
        chat.id == int(c)
        if c.lstrip('-').isdigit()
        else (chat.username or '').lower() == c.lstrip('@').lower()
    )

async def group_gate(update, context):
    msg = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if (
        not msg or not user or user.is_bot or not chat
        or chat.type not in ("group","supergroup") or not target_group(chat)
    ):
        return

    if await is_subscribed(context.bot, user.id):
        return

    try:
        await msg.delete()
    except TelegramError:
        pass

    try:
        await context.bot.restrict_chat_member(
            chat.id, user.id, ChatPermissions(can_send_messages=False)
        )
        await context.bot.send_message(
            chat.id,
            f"📢 {user.mention_html()} guruhda yozish uchun avval "
            f"<a href='{MAIN_CHANNEL_URL}'>kanalga obuna bo‘ling</a>.",
            parse_mode="HTML",
            disable_web_page_preview=True
        )
    except TelegramError as e:
        log.warning("Guruh cheklovi bajarilmadi: %s", e)

async def channel_member_update(update, context):
    cm = update.chat_member
    if not cm:
        return

    configured = str(MAIN_CHANNEL).strip()
    is_channel = (
        cm.chat.id == int(configured)
        if configured.lstrip('-').isdigit()
        else (cm.chat.username or '').lower() == configured.lstrip('@').lower()
    )

    if not is_channel:
        return

    new = cm.new_chat_member.status
    if new in (
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.OWNER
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
                    can_add_web_page_previews=True
                )
            )
        except TelegramError as e:
            log.warning("Guruh cheklovi yechilmadi: %s", e)

async def error_handler(update, context):
    log.exception("Bot xatosi", exc_info=context.error)

# ===================== ISHGA TUSHIRISH =====================
def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable kiritilmagan.")

    init_db()
    app = Application.builder().token(BOT_TOKEN).build()
    nav = nav_or_menu_filter()

    states = {}

    for st in ORDER:
        if st == PHOTOS:
            states[st] = [
                MessageHandler(nav, nav_or_menu),
                MessageHandler(filters.PHOTO, get_photos),
                MessageHandler(filters.TEXT & ~filters.COMMAND, get_photos)
            ]
        elif st in OPTIONS:
            states[st] = [
                MessageHandler(nav, nav_or_menu),
                CallbackQueryHandler(choice_callback, pattern=r"^(pick|custom):")
            ]
        else:
            states[st] = [
                MessageHandler(nav, nav_or_menu),
                MessageHandler(filters.TEXT & ~filters.COMMAND, get_text)
            ]

    states[REVIEW] = [
        MessageHandler(nav, nav_or_menu),
        CallbackQueryHandler(
            review_callback,
            pattern=r"^(edit_menu|preview_back|edit:|submit_ad$|cancel_ad$)"
        )
    ]

    conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex(r"^🚘 E’lon berish$"), begin_ad)
        ],
        states=states,
        fallbacks=[
            CommandHandler("start", start),
            CommandHandler("cancel", cancel)
        ],
        allow_reentry=True,
        per_message=False
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(
        CallbackQueryHandler(
            access_callback, pattern=r"^(accept_terms|check_access)$"
        )
    )
    app.add_handler(
        CallbackQueryHandler(
            admin_decision, pattern=r"^admin(approve|reject):\d+$"
        )
    )
    app.add_handler(
        ChatMemberHandler(channel_member_update, ChatMemberHandler.CHAT_MEMBER),
        group=1
    )
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & ~filters.COMMAND, group_gate),
        group=0
    )

    menu_filter = filters.Regex(
        r"^(🚘 E’lon berish|📋 Mening e’lonlarim|📜 E’lon berish shartlari|👨‍💻 Administrator bilan bog‘lanish)$"
    )
    app.add_handler(MessageHandler(menu_filter, menu_handler))
    app.add_error_handler(error_handler)

    log.info("Denov Avto Savdo bot ishga tushmoqda.")
    app.run_polling(
        allowed_updates=["message","callback_query","chat_member","my_chat_member"]
    )

if __name__ == "__main__":
    main()
