"""Локальная генерация TELEGRAM_SESSION_STRING. Запускайте ТОЛЬКО на своём компьютере.
Результат не отправляйте в чаты и не коммитьте: вставьте в Railway Variables."""
import getpass
from telethon.sync import TelegramClient
from telethon.sessions import StringSession

api_id = int(getpass.getpass("API ID: "))
api_hash = getpass.getpass("API HASH: ")
with TelegramClient(StringSession(), api_id, api_hash) as client:   # спросит телефон и код
    print("\nTELEGRAM_SESSION_STRING (скопируйте в Railway Variables, никому не показывайте):\n")
    print(client.session.save())
