import asyncio, json, logging, os, re, shutil, tempfile

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, InputProfilePhotoStatic, Message)

import billing
import editor
import gemini

logging.basicConfig(level=logging.INFO)
TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = os.environ["CHANNEL"]                # masalan @kanalim
ADMIN_ID = int(os.environ.get("ADMIN_ID", 0))
DATA_DIR = os.environ.get("DATA_DIR", ".")
SAMPLES = os.path.join(DATA_DIR, "samples.json")

CARD = os.environ.get("CARD", "5614682109524944")
CARD_OWNER = os.environ.get("CARD_OWNER", "Abdumutalipov Umidjan")
bot, dp = Bot(TOKEN), Dispatcher()
buying = {}                    # user_id -> {"count": n} yoki {} (son kutilmoqda)
sessions = {}                  # user_id -> holat
queue = asyncio.Semaphore(1)   # bir vaqtda bitta montaj

# nom, izoh, kerakli media (min, max), matn savoli
T = {
    1: ("🔥 Savol-javob edit 💥", "Savol bilan kirish, keyin musiqa zarbiga mos rasm/videolar", (2, 12),
        "✍️ Kirishda qanday savol chiqsin?\nMasalan: sizga qanaqa mashina yoqadi 😅💙"),
    2: ("⌨️ So'zma-so'z subtitr ✨", "Qora ekran yoki fonda so'zlar birma-bir chiqadi", (0, 2),
        "✍️ Subtitr matnini yuboring (qo'shiq so'zlari yoki fikringiz)."),
    3: ("🌙 Fon + matn 🖤", "Fon video ustida kichik yozuv", (1, 5),
        "✍️ Fon ustiga nima yozilsin?"),
    4: ("🎼 She'riy subtitr 🌹", "Keng ekran, har qator yumshoq paydo bo'ladi", (0, 2),
        "✍️ Matnni qatorma-qator yuboring. Har qator alohida chiqadi."),
    5: ("🤝 Men va do'stim 😂", "Kulgili edit: oxiri oq-qora va 😂", (1, 10),
        "✍️ 1-qatorga sarlavha, 2-qatorga Instagram nikingizni yozing.\n"
        "Masalan:\nmen va do'stim haqida qisqacha\n@nikingiz"),
}


ASK_MUSIC = ("🎵 Endi musiqani jo'nating (audio, ovozli xabar yoki qo'shiqli video).\n"
             "Joyini o'zingiz tanlamoqchi bo'lsangiz, izohga vaqtni yozing: 0:45")


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def btn(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


FONT_NAMES = ["🔤 Qalin", "📜 Klassik", "✍️ Lobster", "🫧 Yumshoq"]
FX_NAMES = ["🌫 Fade", "⬆️ Suzib chiqish", "💥 Pop zarba", "✨ Nur (glow)"]


TR_NAMES = ["☀️ Quyosh portlashi", "🌫 Yumshoq eritish", "⬛ Qora orqali", "🚫 Effektsiz"]


def load_samples():
    try:
        with open(SAMPLES) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


async def subscribed(uid):
    try:
        m = await bot.get_chat_member(CHANNEL, uid)
        return m.status in ("creator", "administrator", "member")
    except Exception:
        logging.exception("Obunani tekshirib bo'lmadi: bot kanalda adminmi?")
        return False


async def ask_sub(chat_id):
    link = InlineKeyboardButton(text="📢 Kanalga obuna bo'lish 🚀", url=f"https://t.me/{CHANNEL.lstrip('@')}")
    await bot.send_message(chat_id, "Botdan foydalanish uchun kanalimizga obuna bo'ling 👇",
                           reply_markup=kb([link], [btn("✅ Tasdiqlash", "check")]))


async def menu(chat_id):
    info = "♾ Admin: cheksiz" if chat_id == ADMIN_ID else billing.status(chat_id)
    await bot.send_message(chat_id, f"{info}\n\n🎬 Qaysi birini yasaymiz? 👇",
                           reply_markup=kb(*[[btn(f"{n}. {v[0]}", f"t:{n}")] for n, v in T.items()],
                                           [btn("💎 Limit / VIP sotib olish 🛍", "buy")]))


async def shop(chat_id):
    buttons = [btn(f"🎬 {n} ta · {billing.price(n):,}", f"p:{n}") for n in range(1, 51)]
    rows = [[btn(f"👑 VIP — cheksiz {billing.VIP_DAYS} kun · {billing.price(0):,} so'm 💎", "p:0")]]
    rows += [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    await bot.send_message(chat_id, "🛍 Paketni tanlang 👇\n\n✨ 1 ta video = "
                           f"{billing.PRICE_ONE:,} so'm\n👑 VIP = cheksiz video", reply_markup=kb(*rows))


async def invoice(chat_id, uid, count):
    if not CARD or not ADMIN_ID:
        buying.pop(uid, None)
        return await bot.send_message(chat_id, "To'lov hozircha sozlanmagan.")
    buying[uid] = {"count": count}
    name = f"🎬 {count} ta video" if count else f"👑 VIP ({billing.VIP_DAYS} kun)"
    await bot.send_message(chat_id, f"🛒 {name}\n💰 Summa: {billing.price(count):,} so'm\n\n"
                           f"💳 UzCard\n💳 <code>{CARD}</code>\n📌 {CARD_OWNER}\n\n"
                           "❗️ Chek tashlab bermasangiz video tayyorlanmaydi!\n\n"
                           "📸 To'lov qilib, chekni shu yerga yuboring 👇\n❌ Bekor qilish: /cancel",
                           parse_mode="HTML")


@dp.callback_query(F.data == "buy")
async def buy(c: CallbackQuery):
    await c.answer()
    await shop(c.message.chat.id)


@dp.callback_query(F.data.startswith("p:"))
async def package(c: CallbackQuery):
    await c.answer()
    drop_media(c.from_user.id)
    v = c.data[2:]
    if v == "x":
        buying[c.from_user.id] = {}
        return await c.message.answer(f"Nechta video kerak? Son yozing (1 tasi {billing.PRICE_ONE:,} so'm).")
    await invoice(c.message.chat.id, c.from_user.id, int(v))


@dp.callback_query(F.data.startswith("ok:") | F.data.startswith("no:"))
async def decide(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        return await c.answer()
    ok = c.data.startswith("ok:")
    o = billing.close(c.data[3:], ok)
    if not o:
        return await c.answer("Bu chek allaqachon ko'rilgan", show_alert=True)
    await c.answer("Bajarildi")
    await c.message.edit_reply_markup(reply_markup=None)
    await c.message.reply("✅ Tasdiqlandi" if ok else "❌ Rad etildi")
    await bot.send_message(o["uid"], "✅ To'lov tasdiqlandi!\n" + billing.status(o["uid"]) if ok
                           else "❌ To'lov tasdiqlanmadi. Chekni tekshirib qayta urinib ko'ring.")


def drop(uid):
    buying.pop(uid, None)
    drop_media(uid)


def drop_media(uid):
    s = sessions.pop(uid, None)
    if s:
        shutil.rmtree(s["dir"], ignore_errors=True)


@dp.message(CommandStart())
async def start(m: Message):
    drop(m.from_user.id)
    if await subscribed(m.from_user.id):
        await menu(m.chat.id)
    else:
        await ask_sub(m.chat.id)


@dp.callback_query(F.data == "check")
async def check(c: CallbackQuery):
    if await subscribed(c.from_user.id):
        await c.answer("Tasdiqlandi ✅")
        await menu(c.message.chat.id)
    else:
        await c.answer("Hali obuna bo'lmagansiz ❌", show_alert=True)


@dp.message(Command("cancel"))
async def cancel(m: Message):
    drop(m.from_user.id)
    await menu(m.chat.id)


@dp.message(Command("rasm"))
async def set_avatar(m: Message):
    """Admin: rasmga javob (reply) qilib /rasm deb yozadi."""
    if m.from_user.id != ADMIN_ID:
        return
    photo = m.reply_to_message and m.reply_to_message.photo
    if not photo:
        return await m.answer("Rasm yuboring, keyin unga reply qilib /rasm yozing.")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "avatar.jpg")
        await bot.download(photo[-1], destination=path)
        await bot.set_my_profile_photo(photo=InputProfilePhotoStatic(photo=FSInputFile(path)))
    await m.answer("✅ Bot rasmi almashtirildi 🖼")


@dp.message(Command("ism", "bio", "tavsif"))
async def set_profile(m: Message):
    """Admin: /ism, /bio (profildagi bio), /tavsif (start oldidagi matn)."""
    if m.from_user.id != ADMIN_ID:
        return
    cmd, _, value = m.text.partition(" ")
    cmd, value = cmd.lstrip("/").split("@")[0], value.strip()
    method, key, limit = {"ism": (bot.set_my_name, "name", 64),
                          "bio": (bot.set_my_short_description, "short_description", 120),
                          "tavsif": (bot.set_my_description, "description", 512)}[cmd]
    if not value or len(value) > limit:
        return await m.answer(f"Masalan: /{cmd} matn (ko'pi bilan {limit} belgi)")
    try:
        await method(**{key: value})
    except Exception as e:
        return await m.answer(f"❌ O'zgarmadi: {e}")
    await m.answer("✅ Saqlandi")


@dp.message(Command("namuna"))
async def set_sample(m: Message):
    """Admin: videoga javob (reply) qilib /namuna 1 deb yozadi."""
    if m.from_user.id != ADMIN_ID:
        return
    arg = (m.text.split() + [""])[1]
    video = m.reply_to_message and m.reply_to_message.video
    if arg not in map(str, T) or not video:
        return await m.answer("Videoga reply qilib yozing: /namuna 1 (1-5)")
    data = load_samples()
    data[arg] = video.file_id
    with open(SAMPLES, "w") as f:
        json.dump(data, f)
    await m.answer(f"✅ {arg}-shablon namunasi saqlandi")


@dp.callback_query(F.data.startswith("t:"))
async def choose(c: CallbackQuery):
    uid, chat = c.from_user.id, c.message.chat.id
    if not await subscribed(uid):
        await c.answer()
        return await ask_sub(chat)
    n = int(c.data[2:])
    name, info, *_ = T[n]
    caption = f"{n}. {name}\n{info}"
    ui = kb([btn("✅ Shuni tanlayman", f"go:{n}")], [btn("⬅️ Orqaga", "back")])
    sample = load_samples().get(str(n))
    await c.answer()
    if sample:
        await bot.send_video(chat, sample, caption=caption, reply_markup=ui)
    else:
        await bot.send_message(chat, caption, reply_markup=ui)


@dp.callback_query(F.data == "back")
async def back(c: CallbackQuery):
    await c.answer()
    await menu(c.message.chat.id)


@dp.callback_query(F.data.startswith("go:"))
async def go(c: CallbackQuery):
    uid = c.from_user.id
    if sessions.get(uid, {}).get("step") == "render":
        return await c.answer("Oldingi video tayyorlanmoqda ⏳", show_alert=True)
    if uid != ADMIN_ID and not billing.can_make(uid):
        await c.answer("Bepul limit tugadi", show_alert=True)
        return await shop(c.message.chat.id)
    drop(uid)
    n = int(c.data[3:])
    await c.answer()
    await c.message.answer("📐 Video formatini tanlang:", reply_markup=kb(
        [btn("📱 9:16 (Reels, TikTok)", f"f:{n}:0")], [btn("🖥 16:9 (YouTube)", f"f:{n}:1")]))


@dp.callback_query(F.data.startswith("f:"))
async def set_format(c: CallbackQuery):
    uid = c.from_user.id
    if sessions.get(uid, {}).get("step") == "render":
        return await c.answer("Oldingi video tayyorlanmoqda ⏳", show_alert=True)
    drop(uid)
    _, n, wide = c.data.split(":")
    n = int(n)
    sessions[uid] = {"n": n, "step": "style", "media": [], "dir": tempfile.mkdtemp(), "text": "", "count": 0, "wide": wide == "1"}
    await c.answer()
    await c.message.answer("🔠 Shriftni tanlang:", reply_markup=kb(
        *[[btn(name, f"fo:{i}")] for i, name in enumerate(FONT_NAMES)],
        *([[btn("🏺 Papyrus", f"fo:{len(FONT_NAMES)}")]] if editor.papyrus() else [])))


@dp.callback_query(F.data.startswith("fo:"))
async def set_font(c: CallbackQuery):
    s = sessions.get(c.from_user.id)
    await c.answer()
    if not s or s["step"] != "style":
        return
    s["font"] = int(c.data[3:])
    await c.message.answer("🎇 Matn effektini tanlang:", reply_markup=kb(
        *[[btn(name, f"fx:{i}")] for i, name in enumerate(FX_NAMES)]))


@dp.callback_query(F.data.startswith("fx:"))
async def set_fx(c: CallbackQuery):
    s = sessions.get(c.from_user.id)
    await c.answer()
    if not s or s["step"] != "style":
        return
    s["fx"] = int(c.data[3:])
    await c.message.answer("🎬 Fon almashganda qanday o'tsin?\n(Fon bitta bo'lsa, video o'rtasida bo'ladi)",
                           reply_markup=kb(*[[btn(name, f"tr:{i}")] for i, name in enumerate(TR_NAMES)]))


@dp.callback_query(F.data.startswith("tr:"))
async def set_tr(c: CallbackQuery):
    s = sessions.get(c.from_user.id)
    await c.answer()
    if not s or s["step"] != "style":
        return
    s["tr"], s["step"] = int(c.data[3:]), "media"
    n = s["n"]
    lo, hi = T[n][2]
    if n == 1:
        q = f"📥 Avval kirish videosini, keyin rasm/videolarni yuboring ({lo}-{hi} ta)."
    elif lo == 0:
        q = "📥 Fon video yoki rasm yuboring (2 ta bo'lsa, o'rtada almashadi). Qora fon kerak bo'lsa, «Tayyor»ni bosing."
    else:
        q = f"📥 Video yoki rasm yuboring ({lo}-{hi} ta)."
    await c.message.answer(q + "\n\nHammasini yuborgach «Tayyor»ni bosing. Har biri 20 MB gacha.",
                           reply_markup=kb([btn("✅ Tayyor", "done")]))


@dp.callback_query(F.data == "done")
async def done(c: CallbackQuery):
    s = sessions.get(c.from_user.id)
    if not s or s["step"] != "media":
        return await c.answer()
    if len(s["media"]) < T[s["n"]][2][0]:
        return await c.answer(f"Kamida {T[s['n']][2][0]} ta fayl kerak", show_alert=True)
    if s["count"] != len(s["media"]):
        return await c.answer("Fayllar hali yuklanmoqda, biroz kuting", show_alert=True)
    s["step"] = "text"
    await c.answer()
    ui = None
    if s["n"] in (2, 4):
        ui = kb([btn("🤖 AI o'zi yozsin", "ai")])
    await c.message.answer(T[s["n"]][3], reply_markup=ui)


@dp.callback_query(F.data == "ai")
async def use_ai(c: CallbackQuery):
    s = sessions.get(c.from_user.id)
    if not s or s["step"] != "text":
        return await c.answer()
    if not gemini.KEY:
        return await c.answer("GEMINI_API_KEY Railway'da topilmadi. Variables'ni tekshiring.", show_alert=True)
    s["text"], s["step"] = "", "music"
    await c.answer()
    await c.message.answer(ASK_MUSIC)


async def download(file, path):
    if (file.file_size or 0) > 20 * 1024 * 1024:
        raise ValueError("big")
    await bot.download(file, destination=path)


@dp.message(F.text | F.video | F.photo | F.audio | F.voice | F.document | F.animation)
async def receive(m: Message):
    uid = m.from_user.id
    if uid in buying:
        order = buying[uid]
        if "count" not in order:
            t = (m.text or "").strip()
            if not (t.isdecimal() and 1 <= int(t) <= 10000):
                return await m.answer("1 dan 10000 gacha son yozing.")
            return await invoice(m.chat.id, uid, int(t))
        if not (m.photo or m.document):
            return await m.answer("Chek rasmini yoki PDF yuboring. Bekor qilish: /cancel")
        count = buying.pop(uid)["count"]
        oid = billing.new_order(uid, count)
        name = f"{count} ta video" if count else "VIP"
        await m.copy_to(ADMIN_ID, caption=f"🧾 Yangi chek\n{m.from_user.full_name} (ID {uid})\n"
                        f"{name} — {billing.price(count):,} so'm",
                        reply_markup=kb([btn("✅ Tasdiqlash", f"ok:{oid}"), btn("❌ Rad etish", f"no:{oid}")]))
        return await m.answer("🧾 Chek adminga yuborildi. Tasdiqlanishini kuting.")
    s = sessions.get(uid)
    if not s:
        return await m.answer("Boshlash uchun /start bosing.")
    step = s["step"]
    if step == "style":
        return await m.answer("Avval tugmalardan shrift va effektni tanlang 👆")
    if step == "render":
        return await m.answer("Video tayyorlanmoqda, biroz kuting ⏳")
    if step == "text":
        if not (m.text and m.text.strip()):
            return await m.answer("Matn yuboring ✍️")
        s["text"], s["step"] = m.text[:1500], "music"
        return await m.answer(ASK_MUSIC)

    doc = m.document
    mime = (doc.mime_type or "") if doc else ""
    if step == "media":
        file = m.video or m.animation or (m.photo[-1] if m.photo else None) \
            or (doc if mime.startswith(("video/", "image/")) else None)
        if not file:
            return await m.answer("Video yoki rasm yuboring.")
        if len(s["media"]) >= T[s["n"]][2][1]:
            return await m.answer("Limit to'ldi, «Tayyor»ni bosing.")
        ext = ".jpg" if m.photo or mime.startswith("image/") else ".mp4"
        path = os.path.join(s["dir"], f"m{len(s['media'])}{ext}")
        s["media"].append(path)  # tartib saqlanadi (albom uchun)
        try:
            await download(file, path)
        except Exception:
            s["media"].remove(path)
            return await m.answer("Yuklab bo'lmadi (20 MB dan katta bo'lishi mumkin).")
        s["count"] += 1
        return await m.answer(f"✅ {s['count']}-fayl qabul qilindi", reply_markup=kb([btn("✅ Tayyor", "done")]))

    file = m.audio or m.voice or m.video or (doc if mime.startswith(("audio/", "video/")) else None)
    if not file:
        return await m.answer("Musiqa yuboring 🎵")
    if uid != ADMIN_ID and not billing.can_make(uid):
        await m.answer("Limit tugadi.")
        drop(uid)
        return await shop(m.chat.id)
    s["step"] = "render"
    music, out = os.path.join(s["dir"], "music"), os.path.join(s["dir"], "result.mp4")
    try:
        await download(file, music)
    except Exception:
        s["step"] = "music"
        return await m.answer("Musiqani yuklab bo'lmadi (20 MB gacha bo'lsin).")
    wait = await m.answer("⏳ Tayyorlayapman... 🎞✨")
    try:
        async with queue:
            start, length, timed = 0.0, None, None
            manual = re.search(r"(\d{1,2}):([0-5]\d)", m.caption or "")
            if manual:
                start = int(manual[1]) * 60 + int(manual[2])
            if gemini.KEY:
                try:
                    title = " - ".join(x for x in (getattr(file, "performer", None),
                                                   getattr(file, "title", None)) if x)
                    lyrics = s["text"] if s["n"] in (2, 4) else ""
                    start, length, timed = await asyncio.to_thread(
                        gemini.analyze, music, start if manual else None, title, lyrics)
                except Exception as e:
                    logging.exception("gemini")
                    if ADMIN_ID:  # sababi faqat adminga ko'rinadi
                        await bot.send_message(ADMIN_ID, f"🛠 Gemini xatosi:\n{str(e)[:900]}")
                    await m.answer("⚠️ AI musiqani tahlil qila olmadi.")
            if s["n"] not in (2, 4):
                timed = None
            elif not timed and not s["text"]:
                await m.answer("So'zlar topilmadi. Matnni o'zingiz yuborib qayta urinib ko'ring.")
                return
            await asyncio.to_thread(editor.render, s["n"], s["media"], s["text"], music, out,
                                    start, length, timed, s["wide"],
                                    s.get("font", 0), s.get("fx", 0), s.get("tr", 0))
        await m.answer_video(FSInputFile(out), caption="✅ Tayyor! 🔥🎉", supports_streaming=True)
        if uid != ADMIN_ID:
            billing.spend(uid)  # faqat video yetib borsa hisoblanadi
        await wait.delete()
    except Exception:
        logging.exception("render")
        await m.answer("❌ Xatolik bo'ldi. Boshqa fayl bilan qayta urinib ko'ring.")
    finally:
        drop(uid)
    await menu(m.chat.id)


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
