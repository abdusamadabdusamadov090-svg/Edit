# Edit bot

## O'rnatish (GitHub + Railway)
1. @BotFather'dan yangi token oling.
2. Botni kanalingizga **admin** qiling (aks holda obunani tekshira olmaydi).
3. bot.py, editor.py, requirements.txt, Dockerfile fayllarini GitHub repoga yuklang.
4. Railway: New Project -> Deploy from GitHub. Variables:
   - BOT_TOKEN
   - CHANNEL = @kanal_username
   - ADMIN_ID = sizning Telegram ID
   - GEMINI_API_KEY = aistudio.google.com dan olingan kalit
   - GEMINI_MODEL = (ixtiyoriy) standart: gemini-3.8-flash
   - DATA_DIR = /data (Volume ulab, /data ga mount qiling, namunalar o'chmaydi)

## Namuna video qo'yish
Botga video yuboring, unga reply qilib `/namuna 1` yozing (1-5).

## Cheklovlar
- Telegram bot 20 MB gacha fayl yuklab oladi.
- Video 60 sekunddan oshmaydi.
- AI subtitrida xato bo'lishi mumkin. O'z matningizni yozsangiz, vaqt teng taqsimlanadi.
