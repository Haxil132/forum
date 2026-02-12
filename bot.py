import asyncio
from aiogram import Bot, Dispatcher, types
from aiogram.contrib.middlewares.logging import LoggingMiddleware
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from config import Config
from app import app
from models import db, User, LoginRequest
import logging
import random
import string

logging.basicConfig(level=logging.INFO)

bot = Bot(token=Config.BOT_TOKEN)
dp = Dispatcher(bot)
dp.middleware.setup(LoggingMiddleware())

@dp.message_handler(commands=['start'])
async def start(message: types.Message):
    await message.reply("Привет! Я бот для регистрации и входа на форум.\n"
                        "Отправь мне код, который ты получил на сайте.")

@dp.message_handler(lambda msg: msg.text and msg.text.startswith('/'))
async def verify_registration(message: types.Message):
    code = message.text[1:]
    if len(code) != 25:
        await message.reply("Неверный формат кода.")
        return

    with app.app_context():
        user = User.query.filter_by(registration_code=code, reg_status='pending').first()
        if not user:
            await message.reply("Код недействителен или уже использован.")
            return

        verify_code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=7))
        user.verification_code = verify_code
        user.telegram_id = str(message.from_user.id)
        db.session.commit()

    await message.reply(f"Ваш код подтверждения: {verify_code}\n"
                        "Введите его на сайте для завершения регистрации.")

@dp.callback_query_handler(lambda c: c.data and c.data.startswith('confirm_'))
async def confirm_login(callback_query: types.CallbackQuery):
    code = callback_query.data.replace('confirm_', '')
    with app.app_context():
        login_req = LoginRequest.query.filter_by(code=code, status='pending').first()
        if not login_req:
            await callback_query.answer("Запрос не найден или устарел.")
            return

        login_req.status = 'confirmed'
        db.session.commit()
    await callback_query.answer("Вход подтверждён! Можете закрыть это сообщение.")
    await bot.edit_message_text(
        "✅ Вход подтверждён. Вернитесь на сайт.",
        chat_id=callback_query.message.chat.id,
        message_id=callback_query.message.message_id
    )

async def send_login_request(user: User, code: str):
    """Вызывается из Flask для отправки запроса на вход"""
    markup = InlineKeyboardMarkup()
    markup.add(
        InlineKeyboardButton("✅ Подтвердить", callback_data=f"confirm_{code}"),
        InlineKeyboardButton("❌ Отклонить", callback_data="reject")
    )
    await bot.send_message(
        user.telegram_id,
        f"Запрос на вход в аккаунт {user.username}.\nПодтверждаете?",
        reply_markup=markup
    )

def start_bot():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.create_task(dp.start_polling())
    loop.run_forever()
