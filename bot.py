import asyncio, json, logging, os, re, shutil, tempfile

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)

import editor
import gemini

logging.basicConfig(level=logging.INFO)
TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = os.environ["CHANNEL"]                # masalan @kanalim
ADMIN_ID = int(os.environ.get("ADMIN_ID", 0))
DATA_DIR = os.environ.get("DATA_DIR", ".")
SAMPLES = os.path.join(DATA_DIR, "samples.json")

bot, dp = Bot(TOKEN), Dispatcher()
sessions = {}                  # user_id -> holat
queue = asyncio.Semaphore(1)   # bir vaqtda bitta montaj

# nom, izoh, kerakli media (min, max), matn savoli
T = {
    1: ("🔥 Savol-javob edit", "Savol bilan kirish, keyin musiqa zarbiga mos rasm/videolar", (2, 12),
        "✍️ Kirishda qanday savol chiqsin?\nMasalan: sizga qanaqa mashina yoqadi 😅💙"),
    2: ("⌨️ So'zma-so'z subtitr", "Qora ekran yoki fonda so'zlar birma-bir chiqadi", (0, 1),
        "✍️ Subtitr matnini yuboring (qo'shiq so'zlari yoki fikringiz)."),
    3: ("🌙 Fon + matn", "Fon video ustida kichik yozuv", (1, 5),
        "✍️ Fon ustiga nima yozilsin?"),
    4: ("🎼 She'riy subtitr", "Keng ekran, har qator yumshoq paydo bo'ladi", (0, 1),
        "✍️ Matnni qatorma-qator yuboring. Har qator alohida chiqadi."),
    5: ("🤝 Men va do'stim", "Kulgili edit: oxiri oq-qora va 😂", (1, 10),
        "✍️ 1-qatorga sarlavha, 2-qatorga Instagram nikingizni yozing.\n"
        "Masalan:\nmen va do'stim haqida qisqacha\n@nikingiz"),
}


ASK_MUSIC = ("🎵 Endi musiqani jo'nating (audio, ovozli xabar yoki qo'shiqli video).\n"
             "Joyini o'zingiz tanlamoqchi bo'lsangiz, izohga vaqtni yozing: 0:45")


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def btn(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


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
    link = InlineKeyboardButton(text="📢 Kanalga obuna bo'lish", url=f"https://t.me/{CHANNEL.lstrip('@')}")
    await bot.send_message(chat_id, "Botdan foydalanish uchun kanalimizga obuna bo'ling 👇",
                           reply_markup=kb([link], [btn("✅ Tasdiqlash", "check")]))


async def menu(chat_id):
    await bot.send_message(chat_id, "🎬 Qaysi birini yasaymiz?",
                           reply_markup=kb(*[[btn(f"{n}. {v[0]}", f"t:{n}")] for n, v in T.items()]))


def drop(uid):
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
    drop(uid)
    n = int(c.data[3:])
    lo, hi = T[n][2]
    sessions[uid] = {"n": n, "step": "media", "media": [], "dir": tempfile.mkdtemp(), "text": "", "count": 0}
    if n == 1:
        q = f"📥 Avval kirish videosini, keyin rasm/videolarni yuboring ({lo}-{hi} ta)."
    elif lo == 0:
        q = "📥 Fon video yoki rasm yuboring. Qora fon kerak bo'lsa, «Tayyor»ni bosing."
    else:
        q = f"📥 Video yoki rasm yuboring ({lo}-{hi} ta)."
    await c.answer()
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
    s = sessions.get(uid)
    if not s:
        return await m.answer("Boshlash uchun /start bosing.")
    step = s["step"]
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
    s["step"] = "render"
    music, out = os.path.join(s["dir"], "music"), os.path.join(s["dir"], "result.mp4")
    try:
        await download(file, music)
    except Exception:
        s["step"] = "music"
        return await m.answer("Musiqani yuklab bo'lmadi (20 MB gacha bo'lsin).")
    wait = await m.answer("⏳ Tayyorlayapman...")
    try:
        async with queue:
            start, length, timed = 0.0, None, None
            manual = re.search(r"(\d{1,2}):([0-5]\d)", m.caption or "")
            if manual:
                start = int(manual[1]) * 60 + int(manual[2])
            if gemini.KEY:
                try:
                    if manual:  # tanlangan joydan boshlab tahlil qilinadi
                        part = os.path.join(s["dir"], "part.m4a")
                        await asyncio.to_thread(editor.cut_music, music, start, 30, part)
                        a, ln, lines = await asyncio.to_thread(gemini.analyze, part)
                        timed = [(x + a, y + a, t) for x, y, t in lines]
                        length = 30
                    else:
                        start, length, timed = await asyncio.to_thread(gemini.analyze, music)
                except Exception:
                    logging.exception("gemini")
                    await m.answer("⚠️ AI musiqani tahlil qila olmadi.")
            if s["n"] in (2, 4):
                if s["text"]:
                    timed = None  # foydalanuvchi matni ustun
                elif not timed:
                    await m.answer("So'zlar topilmadi. Matnni o'zingiz yuborib qayta urinib ko'ring.")
                    return
            await asyncio.to_thread(editor.render, s["n"], s["media"], s["text"], music, out,
                                    start, length, timed)
        await m.answer_video(FSInputFile(out), caption="✅ Tayyor!", supports_streaming=True)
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
