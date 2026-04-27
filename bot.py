import asyncio
import random
import sqlite3
import logging
from aiogram import Bot, Dispatcher, executor, types
from aiogram.dispatcher import FSMContext
from aiogram.contrib.fsm_storage.memory import MemoryStorage
from aiogram.dispatcher.filters.state import State, StatesGroup

logging.basicConfig(level=logging.INFO)

API_TOKEN = '8722685934:AAHSjFwV6sBCYftzvpXLc85VywM13sjUOeo'
ADMIN_ID = 8466258016

bot = Bot(token=API_TOKEN, parse_mode="HTML")
storage = MemoryStorage()
dp = Dispatcher(bot, storage=storage)

# --- ДАНІ ---
CLASH_CARDS = ["Елітні варвари", "Пекка", "Хог Райдер", "Спаркі", "Мегалицар", "Електрогігант", "Принц", "Бревно"]
BOT_PHRASES = ["Ясно", "Мм, цікаво", "Згоден", "Та ну?", "Жиза", "Чотко", "Хз навіть", "Ахах, реально"]

lobbies = {}
queue = []
active_chats = {}
is_bot_game = {}


class GameState(StatesGroup):
    searching = State()
    chatting = State()
    guessing = State()
    in_lobby = State()


# --- БАЗА ДАНИХ (з таблицею лідерів) ---
def init_db():
    conn = sqlite3.connect('game.db')
    cursor = conn.cursor()
    cursor.execute('CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT, wins INTEGER DEFAULT 0)')
    # Перевірка на випадок, якщо колонка wins ще не додана
    try:
        cursor.execute('ALTER TABLE users ADD COLUMN wins INTEGER DEFAULT 0')
    except:
        pass
    conn.commit()
    conn.close()


def add_win(user_id):
    conn = sqlite3.connect('game.db')
    conn.execute('UPDATE users SET wins = wins + 1 WHERE id = ?', (user_id,))
    conn.commit()
    conn.close()


@dp.message_handler(commands=['start', 'cancel'], state='*')
async def cmd_start(message: types.Message, state: FSMContext):
    await state.finish()

    conn = sqlite3.connect('game.db')
    conn.execute(
        'INSERT OR REPLACE INTO users (id, username, wins) VALUES (?, ?, (SELECT wins FROM users WHERE id = ?))',
        (message.from_user.id, message.from_user.username or "Гравець", message.from_user.id))
    conn.commit()
    conn.close()

    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.add("🤖 Human or Not", "🕵️ Шпигун (Лобі)")
    kb.add("📊 Топ гравців")
    if message.from_user.id == ADMIN_ID: kb.add("⚙️ Адмін Панель")

    await message.answer("<b>Головне меню</b>\n/stop — вгадати (Human or Not)\n/cancel — вихід у меню", reply_markup=kb)


# --- ТАБЛИЦЯ ЛІДЕРІВ ---
@dp.message_handler(lambda m: m.text == "📊 Топ гравців", state='*')
async def show_leaderboard(message: types.Message):
    conn = sqlite3.connect('game.db')
    top = conn.execute('SELECT username, wins FROM users ORDER BY wins DESC LIMIT 10').fetchall()
    conn.close()

    text = "<b>🏆 Таблиця лідерів (Перемоги):</b>\n\n"
    for i, user in enumerate(top, 1):
        text += f"{i}. @{user[0] or 'Анонім'} — <b>{user[1]}</b> перемога(и)\n"
    await message.answer(text)


# --- HUMAN OR NOT ---
@dp.message_handler(lambda m: m.text == "🤖 Human or Not", state='*')
async def hon_search(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    await GameState.searching.set()
    msg = await message.answer("🔍 Пошук... Напиши /stop, коли захочеш вгадати.",
                               reply_markup=types.ReplyKeyboardRemove())

    if random.random() < 0.5:
        await asyncio.sleep(2)
        is_bot_game[user_id] = True
        await GameState.chatting.set()
        await msg.answer("🎮 Співрозмовника знайдено!")
    else:
        if not queue:
            queue.append(user_id)
            await asyncio.sleep(5)
            if user_id in queue:
                queue.remove(user_id)
                is_bot_game[user_id] = True
                await msg.answer("🎮 Гравців немає, підключено бота.")
                await GameState.chatting.set()
        else:
            partner_id = queue.pop(0)
            active_chats[user_id] = partner_id
            active_chats[partner_id] = user_id
            is_bot_game[user_id], is_bot_game[partner_id] = False, False
            await msg.answer("🎮 Співрозмовника знайдено!")
            await bot.send_message(partner_id, "🎮 Співрозмовника знайдено!")
            await GameState.chatting.set()
            await dp.storage.set_state(chat=partner_id, state=GameState.chatting.state)

# --- ЗАВЕРШЕННЯ ГРИ (ГОЛОСУВАННЯ) ---
@dp.message_handler(commands=['stop'], state=GameState.chatting)
async def stop_game(message: types.Message, state: FSMContext):
    user_id = message.from_user.id

    # Якщо це була гра з людиною, зупиняємо обох
    if user_id in active_chats:
        p_id = active_chats.pop(user_id)
        active_chats.pop(p_id, None)
        await trigger_vote(p_id)

    await trigger_vote(user_id)

async def trigger_vote(user_id):
    await dp.storage.set_state(chat=user_id, state=GameState.guessing.state)
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True).add("🤖 Це був Бот", "👨 Це була Людина")
    await bot.send_message(user_id, "<b>ЧАС ВГАДУВАТИ!</b>\nХто це був на твою думку?", reply_markup=kb)

@dp.message_handler(state=GameState.guessing)
async def process_guess(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    user_thinks_bot = "Бот" in message.text
    actually_bot = is_bot_game.get(user_id, False)

    if user_thinks_bot == actually_bot:
        add_win(user_id)
        await message.answer("✅ <b>ВІРНО!</b> Ти отримуєш +1 перемогу в топ.")
    else:
        await message.answer(f"❌ <b>ПОМИЛКА!</b> Це була {'Людина' if not actually_bot else 'Бот'}.")

    await cmd_start(message, state)

# --- ШПИГУН (ЛОБІ) ---
@dp.message_handler(lambda m: m.text == "🕵️ Шпигун (Лобі)", state='*')
async def spy_menu(message: types.Message):
    kb = types.InlineKeyboardMarkup().add(
        types.InlineKeyboardButton("➕ Створити", callback_data="c_l"),
        types.InlineKeyboardButton("🚪 Зайти", callback_data="j_l")
    )
    await message.answer("🕵️ Режим Шпигун. /cancel — вийти", reply_markup=kb)

@dp.callback_query_handler(lambda c: c.data == "c_l", state='*')
async def c_l(c: types.CallbackQuery, state: FSMContext):
    l_id = random.randint(100, 999)
    lobbies[l_id] = {"p": [c.from_user.id]}
    await GameState.in_lobby.set()
    await state.update_data(l_id=l_id)
    kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🚀 СТАРТ", callback_data="s_s"))
    await c.message.edit_text(f"🏰 Лобі: <code>{l_id}</code>\nЧекаємо друзів...", reply_markup=kb)

@dp.callback_query_handler(lambda c: c.data == "j_l", state='*')
async def j_l(c: types.CallbackQuery):
    await c.message.answer("Введи номер лобі (або /cancel):")
    await GameState.in_lobby.set()

@dp.message_handler(state=GameState.in_lobby)
async def lobby_join(message: types.Message, state: FSMContext):
    if message.text.isdigit():
        lid = int(message.text)
        if lid in lobbies:
            if message.from_user.id not in lobbies[lid]["p"]:
                lobbies[lid]["p"].append(message.from_user.id)
                await state.update_data(l_id=lid)
                await message.answer("✅ Ти в лобі! Чекай старту.")
                for p in lobbies[lid]["p"]:
                    await bot.send_message(p, f"👤 Гравців у лобі: {len(lobbies[lid]['p'])}")
        else: await message.answer("Лобі не існує.")

@dp.callback_query_handler(lambda c: c.data == "s_s", state=GameState.in_lobby)
async def s_s(c: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    l = lobbies.get(data.get("l_id"))
    if not l or len(l["p"]) < 2: return await c.answer("Треба хоча б 2 гравці!")

    card = random.choice(CLASH_CARDS)
    spy = random.choice(l["p"])
    for p in l["p"]:
        await dp.storage.set_state(chat=p, state=GameState.chatting.state)
        await bot.send_message(p, "🕵️ <b>ТИ ШПІГУН!</b>" if p == spy else f"📦 Карта: <b>{card}</b>")
        # --- ЗАГАЛЬНИЙ ЧАТ ---
@dp.message_handler(state=GameState.chatting)
async def handle_chat(message: types.Message, state: FSMContext):
    uid = message.from_user.id
    if is_bot_game.get(uid):
        await asyncio.sleep(1)
        await message.answer(f"👤: {random.choice(BOT_PHRASES)}")
    elif uid in active_chats:
        await bot.send_message(active_chats[uid], f"👤: {message.text}")

if __name__ == '__main__':
    init_db()
    executor.start_polling(dp, skip_updates=True)