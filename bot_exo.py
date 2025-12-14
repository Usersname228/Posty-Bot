import asyncio
import logging
from typing import Union
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import os
import sqlite3
from contextlib import contextmanager

from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command
from aiogram.types import Message, ContentType, User, Chat
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties

# ============ НАСТРОЙКИ ============
# Токен вашего бота (получите у @BotFather)
BOT_TOKEN = "8580828771:AAFwGAKBRFBeyBtlEWVKhwBjMtfyHcbf3Nk"

# Ваш ID пользователя (узнайте у бота @userinfobot)
ADMIN_ID = 7669840193  # Замените на ваш ID

# Файл для хранения данных
DATA_FILE = "bot_data.json"
DB_FILE = "bot_database.db"
# ===================================

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Проверка токена
if BOT_TOKEN == "ваш токен.":
    logger.error("Пожалуйста, укажите ваш токен бота в переменной BOT_TOKEN!")
    exit(1)

# Инициализация бота и диспетчера
bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
dp = Dispatcher()
router = Router()
dp.include_router(router)

# Класс для управления базой данных SQLite
class DatabaseManager:
    def __init__(self, db_file: str = DB_FILE):
        self.db_file = db_file
        self.init_database()
    
    @contextmanager
    def get_connection(self):
        """Контекстный менеджер для соединения с БД"""
        conn = sqlite3.connect(self.db_file, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()
    
    def init_database(self):
        """Инициализация базы данных"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            # Таблица подписчиков
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS subscribers (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    full_name TEXT,
                    subscribed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_active INTEGER DEFAULT 1
                )
            ''')
            
            # Таблица рассылок (пересланных сообщений)
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS broadcasts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_type TEXT,
                    content_text TEXT,
                    media_file_id TEXT,
                    chat_id INTEGER,
                    chat_title TEXT,
                    from_user_id INTEGER,
                    from_user_name TEXT,
                    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    forwarded_count INTEGER DEFAULT 0
                )
            ''')
            
            # Таблица истории отправки (кто какое сообщение получил)
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS delivery_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    broadcast_id INTEGER,
                    user_id INTEGER,
                    delivered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (broadcast_id) REFERENCES broadcasts (id)
                )
            ''')
            
            # Таблица настроек
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT
                )
            ''')
            
            # Вставляем настройки по умолчанию
            cursor.execute('''
                INSERT OR IGNORE INTO settings (key, value) 
                VALUES (?, ?)
            ''', ('admin_id', str(ADMIN_ID)))
            
            cursor.execute('''
                INSERT OR IGNORE INTO settings (key, value) 
                VALUES (?, ?)
            ''', ('welcome_message', 'Добро пожаловать! Бот для пересылки сообщений из групп.'))
    
    def add_subscriber(self, user_id: int, username: str, full_name: str):
        """Добавляет нового подписчика"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT OR REPLACE INTO subscribers 
                (user_id, username, full_name, last_active, is_active) 
                VALUES (?, ?, ?, CURRENT_TIMESTAMP, 1)
            ''', (user_id, username, full_name))
            return cursor.lastrowid
    
    def remove_subscriber(self, user_id: int):
        """Удаляет подписчика"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE subscribers 
                SET is_active = 0 
                WHERE user_id = ?
            ''', (user_id,))
    
    def get_subscriber(self, user_id: int):
        """Получает информацию о подписчике"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM subscribers 
                WHERE user_id = ? AND is_active = 1
            ''', (user_id,))
            return cursor.fetchone()
    
    def get_all_subscribers(self):
        """Получает всех активных подписчиков"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM subscribers 
                WHERE is_active = 1 
                ORDER BY subscribed_at DESC
            ''')
            return cursor.fetchall()
    
    def get_subscribers_count(self):
        """Получает количество активных подписчиков"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*) FROM subscribers WHERE is_active = 1')
            return cursor.fetchone()[0]
    
    def update_last_active(self, user_id: int):
        """Обновляет время последней активности"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE subscribers 
                SET last_active = CURRENT_TIMESTAMP 
                WHERE user_id = ?
            ''', (user_id,))
    
    def add_broadcast(self, message_type: str, content_text: str, media_file_id: str,
                     chat_id: int, chat_title: str, from_user_id: int, from_user_name: str):
        """Добавляет новую рассылку"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO broadcasts 
                (message_type, content_text, media_file_id, chat_id, chat_title, 
                 from_user_id, from_user_name, sent_at) 
                VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ''', (message_type, content_text, media_file_id, chat_id, chat_title, 
                  from_user_id, from_user_name))
            return cursor.lastrowid
    
    def get_recent_broadcasts(self, limit: int = 5):
        """Получает последние рассылки"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM broadcasts 
                ORDER BY sent_at DESC 
                LIMIT ?
            ''', (limit,))
            return cursor.fetchall()
    
    def get_broadcast_by_id(self, broadcast_id: int):
        """Получает рассылку по ID"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM broadcasts WHERE id = ?', (broadcast_id,))
            return cursor.fetchone()
    
    def get_broadcasts_count(self):
        """Получает количество рассылок"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*) FROM broadcasts')
            return cursor.fetchone()[0]
    
    def update_forwarded_count(self, broadcast_id: int, count: int):
        """Обновляет счетчик пересланных сообщений"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE broadcasts 
                SET forwarded_count = ? 
                WHERE id = ?
            ''', (count, broadcast_id))
    
    def add_delivery_record(self, broadcast_id: int, user_id: int):
        """Добавляет запись о доставке сообщения"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO delivery_history (broadcast_id, user_id) 
                VALUES (?, ?)
            ''', (broadcast_id, user_id))
    
    def has_received_broadcast(self, user_id: int, broadcast_id: int):
        """Проверяет, получал ли пользователь сообщение"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT COUNT(*) FROM delivery_history 
                WHERE user_id = ? AND broadcast_id = ?
            ''', (user_id, broadcast_id))
            return cursor.fetchone()[0] > 0
    
    def get_user_received_broadcasts(self, user_id: int):
        """Получает все рассылки, полученные пользователем"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT DISTINCT broadcast_id FROM delivery_history 
                WHERE user_id = ?
            ''', (user_id,))
            return [row[0] for row in cursor.fetchall()]
    
    def get_inactive_subscribers(self, days_inactive: int = 30):
        """Получает неактивных подписчиков"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT user_id FROM subscribers 
                WHERE is_active = 1 
                AND last_active < datetime('now', ?)
            ''', (f'-{days_inactive} days',))
            return [row[0] for row in cursor.fetchall()]
    
    def get_stats(self):
        """Получает статистику"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute('SELECT COUNT(*) FROM subscribers WHERE is_active = 1')
            subscribers_count = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM broadcasts')
            broadcasts_count = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM delivery_history')
            deliveries_count = cursor.fetchone()[0]
            
            return {
                'subscribers_count': subscribers_count,
                'broadcasts_count': broadcasts_count,
                'deliveries_count': deliveries_count
            }

# Инициализация базы данных
db = DatabaseManager()

# Функция для отправки последних сообщений новым подписчикам
async def send_recent_messages_to_new_user(user_id: int):
    """Отправляет последние 5 сообщений новому пользователю"""
    try:
        # Получаем последние 5 рассылок
        recent_broadcasts = db.get_recent_broadcasts(limit=5)
        
        if not recent_broadcasts:
            return
        
        # Отправляем информационное сообщение
        await bot.send_message(
            user_id,
            "📬 <b>Последние сообщения из групп:</b>\n"
            "Вот 5 последних пересланных сообщений:",
            parse_mode=ParseMode.HTML
        )
        
        # Отправляем каждое сообщение
        for broadcast in recent_broadcasts:
            await send_broadcast_to_user(user_id, broadcast)
            await asyncio.sleep(0.5)  # Небольшая задержка между сообщениями
        
        # Записываем в историю доставки
        for broadcast in recent_broadcasts:
            db.add_delivery_record(broadcast['id'], user_id)
            
        logger.info(f"Отправлено {len(recent_broadcasts)} последних сообщений пользователю {user_id}")
        
    except Exception as e:
        logger.error(f"Ошибка при отправке последних сообщений пользователю {user_id}: {e}")

async def send_broadcast_to_user(user_id: int, broadcast):
    """Отправляет конкретную рассылку пользователю"""
    try:
        header = f"📨 <b>Сообщение из группы:</b> {broadcast['chat_title']}\n\n"
        
        if broadcast['message_type'] == 'text':
            await bot.send_message(
                user_id,
                f"{header}{broadcast['content_text']}",
                parse_mode=ParseMode.HTML
            )
        elif broadcast['message_type'] == 'photo' and broadcast['media_file_id']:
            await bot.send_photo(
                user_id,
                photo=broadcast['media_file_id'],
                caption=f"{header}{broadcast['content_text'] or ''}",
                parse_mode=ParseMode.HTML
            )
        elif broadcast['message_type'] == 'video' and broadcast['media_file_id']:
            await bot.send_video(
                user_id,
                video=broadcast['media_file_id'],
                caption=f"{header}{broadcast['content_text'] or ''}",
                parse_mode=ParseMode.HTML
            )
        elif broadcast['message_type'] == 'document' and broadcast['media_file_id']:
            await bot.send_document(
                user_id,
                document=broadcast['media_file_id'],
                caption=f"{header}{broadcast['content_text'] or ''}",
                parse_mode=ParseMode.HTML
            )
        else:
            # Для других типов или если нет медиа
            await bot.send_message(
                user_id,
                f"{header}{broadcast['content_text'] or '📎 Сообщение с медиа'}",
                parse_mode=ParseMode.HTML
            )
            
    except Exception as e:
        logger.error(f"Не удалось отправить рассылку {broadcast['id']} пользователю {user_id}: {e}")

# ============ КОМАНДЫ БОТА ============

# Команда /start
@router.message(Command("start"))
async def cmd_start(message: Message):
    user_id = message.from_user.id
    user_name = message.from_user.full_name
    username = message.from_user.username
    
    if message.chat.type == "private":
        # Добавляем подписчика в базу данных
        db.add_subscriber(user_id, username, user_name)
        
        welcome_text = f"""
👋 Привет, {user_name}!

🤖 <b>Я бот для пересылки сообщений из групп</b>

<b>Как использовать:</b>
1. Добавьте меня в группу как администратора
2. В группе ответьте на любое сообщение командой /forward
3. Я перешлю это сообщение всем подписчикам

<b>Ваша информация:</b>
├ ID: <code>{user_id}</code>
├ Имя: {user_name}
└ Подписка активна: ✅

<b>Статистика:</b>
├ Подписчиков: {db.get_subscribers_count()}
├ Сообщений в базе: {db.get_broadcasts_count()}
└ Вы получите последние 5 сообщений...

<code>Отправляю последние сообщения...</code>
        """
        
        await message.answer(welcome_text, parse_mode=ParseMode.HTML)
        logger.info(f"Пользователь {user_name} ({user_id}) запустил бота")
        
        # Отправляем последние 5 сообщений новому пользователю
        await send_recent_messages_to_new_user(user_id)
        
    else:
        await message.answer(
            "ℹ️ Я бот для пересылки сообщений. "
            "Напишите мне в личные сообщения /start для подписки."
        )

# Команда /help
@router.message(Command("help"))
async def cmd_help(message: Message):
    help_text = """
<b>📋 Список команд:</b>

<b>Для всех:</b>
/start - Подписаться на рассылку и получить последние сообщения
/help - Показать это сообщение
/unsubscribe - Отписаться от рассылки
/my_stats - Моя статистика

<b>В группах:</b>
/forward - Ответьте на сообщение, чтобы переслать его всем подписчикам
/info - Информация о боте в группе

<b>Для администратора:</b>
/stats - Статистика бота
/subscribers - Список подписчиков
/broadcast - Рассылка сообщения всем подписчикам
/cleanup - Очистка неактивных подписчиков
/recent - Показать последние рассылки
    """
    
    await message.answer(help_text, parse_mode=ParseMode.HTML)

# Команда /unsubscribe
@router.message(Command("unsubscribe"))
async def cmd_unsubscribe(message: Message):
    if message.chat.type != "private":
        await message.answer("ℹ️ Эта команда работает только в личных сообщениях")
        return
    
    user_id = message.from_user.id
    
    if db.get_subscriber(user_id):
        db.remove_subscriber(user_id)
        await message.answer(
            "✅ Вы отписались от рассылки.\n"
            "Чтобы снова подписаться, используйте /start"
        )
        logger.info(f"Пользователь {user_id} отписался от рассылки")
    else:
        await message.answer(
            "ℹ️ Вы и так не подписаны на рассылку.\n"
            "Используйте /start для подписки."
        )

# Команда /my_stats
@router.message(Command("my_stats"))
async def cmd_my_stats(message: Message):
    if message.chat.type != "private":
        await message.answer("ℹ️ Эта команда работает только в личных сообщениях")
        return
    
    user_id = message.from_user.id
    subscriber = db.get_subscriber(user_id)
    
    if not subscriber:
        await message.answer(
            "ℹ️ Вы не подписаны на рассылку.\n"
            "Используйте /start для подписки."
        )
        return
    
    # Получаем статистику пользователя
    received_broadcasts = db.get_user_received_broadcasts(user_id)
    
    stats_text = f"""
<b>📊 Ваша статистика</b>

<b>Основное:</b>
├ ID: <code>{user_id}</code>
├ Имя: {subscriber['full_name']}
├ Подписан: {subscriber['subscribed_at']}
└ Активен: {subscriber['last_active']}

<b>Сообщения:</b>
├ Получено сообщений: {len(received_broadcasts)}
├ Всего рассылок в базе: {db.get_broadcasts_count()}
└ Подписчиков всего: {db.get_subscribers_count()}

<b>Команды:</b>
/start - Получить последние сообщения
/unsubscribe - Отписаться
    """
    
    await message.answer(stats_text, parse_mode=ParseMode.HTML)

# Обновленная команда /forward
@router.message(Command("forward"))
async def cmd_forward(message: Message):
    # Проверяем, что команда вызвана в группе
    if message.chat.type not in ["group", "supergroup"]:
        await message.answer("ℹ️ Эта команда работает только в группах")
        return
    
    if not message.reply_to_message:
        await message.answer(
            "❌ Ответьте на сообщение, которое хотите переслать\n\n"
            "Пример использования:\n"
            "1. Выберите сообщение в группе\n"
            "2. Ответьте на него командой /forward\n"
            "3. Я перешлю его всем подписчикам"
        )
        return
    
    subscribers = db.get_all_subscribers()
    
    if not subscribers:
        await message.answer("ℹ️ Пока нет подписчиков для пересылки")
        return
    
    # Сохраняем сообщение в базу данных
    replied_msg = message.reply_to_message
    
    # Определяем тип сообщения и извлекаем данные
    message_type = replied_msg.content_type
    content_text = replied_msg.text or replied_msg.caption or ""
    media_file_id = None
    
    if message_type == 'photo' and replied_msg.photo:
        media_file_id = replied_msg.photo[-1].file_id
    elif message_type == 'video' and replied_msg.video:
        media_file_id = replied_msg.video.file_id
    elif message_type == 'document' and replied_msg.document:
        media_file_id = replied_msg.document.file_id
    
    from_user = replied_msg.from_user
    from_user_id = from_user.id if from_user else 0
    from_user_name = from_user.full_name if from_user else "Неизвестно"
    
    # Добавляем рассылку в базу данных
    broadcast_id = db.add_broadcast(
        message_type=message_type,
        content_text=content_text,
        media_file_id=media_file_id,
        chat_id=message.chat.id,
        chat_title=message.chat.title,
        from_user_id=from_user_id,
        from_user_name=from_user_name
    )
    
    # Получаем broadcast объект для отправки
    broadcast = db.get_broadcast_by_id(broadcast_id)
    
    # Пересылаем всем подписчикам
    success = 0
    errors = 0
    
    for subscriber in subscribers:
        user_id = subscriber['user_id']
        try:
            await send_broadcast_to_user(user_id, broadcast)
            db.add_delivery_record(broadcast_id, user_id)
            success += 1
            await asyncio.sleep(0.05)  # Задержка для избежания лимитов
        except Exception as e:
            logger.error(f"Ошибка отправки пользователю {user_id}: {e}")
            errors += 1
    
    # Обновляем счетчик пересланных
    db.update_forwarded_count(broadcast_id, success)
    
    # Отчет о пересылке
    report = f"""
✅ <b>Сообщение сохранено в базу и переслано!</b>

<b>Информация:</b>
├ От: {from_user_name}
├ Группа: {message.chat.title}
├ ID рассылки: <code>{broadcast_id}</code>
└ Тип: {message_type}

<b>Результат рассылки:</b>
├ Успешно: {success}
├ Ошибок: {errors}
└ Всего подписчиков: {len(subscribers)}

<b>Сообщение добавлено в базу данных:</b>
├ Новые подписчики получат его автоматически
└ Всего рассылок в базе: {db.get_broadcasts_count()}
    """
    
    await message.answer(report, parse_mode=ParseMode.HTML)
    logger.info(f"Сообщение из группы {message.chat.title} сохранено (ID: {broadcast_id}) и переслано {success} подписчикам")

# Команда /stats (для администратора)
@router.message(Command("stats"))
async def cmd_stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ Эта команда только для администратора")
        return
    
    stats = db.get_stats()
    
    stats_text = f"""
<b>📊 Статистика базы данных</b>

<b>Основное:</b>
├ Подписчиков: {stats['subscribers_count']}
├ Рассылок в базе: {stats['broadcasts_count']}
└ Всего доставок: {stats['deliveries_count']}

<b>Администратор:</b>
├ ID: <code>{ADMIN_ID}</code>
└ Имя: {message.from_user.full_name}

<b>Последние 5 рассылок:</b>
    """
    
    # Добавляем последние 5 рассылок
    recent_broadcasts = db.get_recent_broadcasts(5)
    for broadcast in recent_broadcasts:
        short_text = (broadcast['content_text'] or '📎 Медиа')[:50]
        stats_text += f"\n├ 📨 ID{broadcast['id']}: {short_text}..."
        stats_text += f"\n└ 👥 Доставлено: {broadcast['forwarded_count']} | {broadcast['sent_at'][:16]}"
    
    stats_text += f"\n\n<b>Размер базы данных:</b> {os.path.getsize(DB_FILE) / 1024:.1f} KB"
    
    await message.answer(stats_text, parse_mode=ParseMode.HTML)

# Команда /recent (показать последние рассылки)
@router.message(Command("recent"))
async def cmd_recent(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ Эта команда только для администратора")
        return
    
    try:
        limit = int(message.text.split()[1]) if len(message.text.split()) > 1 else 10
        limit = min(limit, 20)  # Максимум 20
    except:
        limit = 10
    
    recent_broadcasts = db.get_recent_broadcasts(limit)
    
    if not recent_broadcasts:
        await message.answer("📭 В базе нет рассылок")
        return
    
    recent_text = f"""
<b>📋 Последние {len(recent_broadcasts)} рассылок</b>

"""
    
    for broadcast in recent_broadcasts:
        recent_text += f"\n<b>ID{broadcast['id']}</b> | {broadcast['sent_at'][:16]}"
        recent_text += f"\n├ Тип: {broadcast['message_type']}"
        recent_text += f"\n├ Группа: {broadcast['chat_title']}"
        recent_text += f"\n├ От: {broadcast['from_user_name']}"
        recent_text += f"\n├ Доставлено: {broadcast['forwarded_count']}"
        
        if broadcast['content_text'] and len(broadcast['content_text']) > 0:
            text_preview = broadcast['content_text'][:100]
            recent_text += f"\n└ Текст: {text_preview}..."
        else:
            recent_text += f"\n└ Текст: [медиа-сообщение]"
        
        recent_text += "\n" + "-"*30
    
    await message.answer(recent_text, parse_mode=ParseMode.HTML)

# Обновленная команда /broadcast
@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ Эта команда только для администратора")
        return
    
    if not message.reply_to_message:
        await message.answer(
            "ℹ️ Ответьте этой командой на сообщение для рассылки\n\n"
            "Пример:\n"
            "1. Напишите сообщение\n"
            "2. Ответьте на него командой /broadcast\n"
            "3. Я разошлю его всем подписчикам"
        )
        return
    
    subscribers = db.get_all_subscribers()
    
    if not subscribers:
        await message.answer("ℹ️ Нет подписчиков для рассылки")
        return
    
    # Подтверждение
    confirm_text = f"""
⚠️ <b>Подтвердите рассылку</b>

<b>Сообщение для рассылки:</b>
{message.reply_to_message.text or message.reply_to_message.caption or '📎 Медиа-сообщение'}

<b>Кому:</b> {len(subscribers)} подписчикам

<b>Сообщение будет сохранено в базу данных</b>
Новые подписчики получат его автоматически

Для подтверждения отправьте: /confirm_broadcast
Для отмены: /cancel
    """
    
    await message.answer(confirm_text, parse_mode=ParseMode.HTML)

# Обновленная команда подтверждения рассылки
@router.message(Command("confirm_broadcast"))
async def cmd_confirm_broadcast(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    
    if not message.reply_to_message or not message.reply_to_message.reply_to_message:
        await message.answer("❌ Сначала используйте /broadcast")
        return
    
    original_message = message.reply_to_message.reply_to_message
    subscribers = db.get_all_subscribers()
    
    # Сохраняем сообщение в базу данных как рассылку от администратора
    message_type = original_message.content_type
    content_text = original_message.text or original_message.caption or ""
    media_file_id = None
    
    if message_type == 'photo' and original_message.photo:
        media_file_id = original_message.photo[-1].file_id
    elif message_type == 'video' and original_message.video:
        media_file_id = original_message.video.file_id
    elif message_type == 'document' and original_message.document:
        media_file_id = original_message.document.file_id
    
    # Добавляем рассылку в базу
    broadcast_id = db.add_broadcast(
        message_type=message_type,
        content_text=content_text,
        media_file_id=media_file_id,
        chat_id=0,  # 0 для рассылок от администратора
        chat_title="Администратор",
        from_user_id=ADMIN_ID,
        from_user_name="Администратор"
    )
    
    broadcast = db.get_broadcast_by_id(broadcast_id)
    
    success = 0
    errors = 0
    
    broadcast_text = "📢 <b>Сообщение от администратора:</b>\n\n"
    
    if original_message.text:
        broadcast_text += original_message.text
    elif original_message.caption:
        broadcast_text += original_message.caption
    
    for subscriber in subscribers:
        user_id = subscriber['user_id']
        try:
            await send_broadcast_to_user(user_id, broadcast)
            db.add_delivery_record(broadcast_id, user_id)
            success += 1
            await asyncio.sleep(0.05)
        except Exception as e:
            logger.error(f"Ошибка рассылки пользователю {user_id}: {e}")
            errors += 1
    
    # Обновляем счетчик
    db.update_forwarded_count(broadcast_id, success)
    
    await message.answer(
        f"✅ <b>Рассылка завершена и сохранена в базу!</b>\n\n"
        f"ID рассылки: <code>{broadcast_id}</code>\n"
        f"Успешно: {success}\n"
        f"Ошибок: {errors}\n"
        f"Всего: {len(subscribers)}\n\n"
        f"<i>Новые подписчики получат это сообщение автоматически</i>"
    )

# Команда /cleanup (очистка неактивных подписчиков)
@router.message(Command("cleanup"))
async def cmd_cleanup(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ Эта команда только для администратора")
        return
    
    inactive_users = db.get_inactive_subscribers(days_inactive=30)
    
    for user_id in inactive_users:
        db.remove_subscriber(user_id)
    
    if inactive_users:
        await message.answer(
            f"✅ Очистка завершена\n\n"
            f"Удалено неактивных подписчиков: {len(inactive_users)}\n"
            f"Осталось подписчиков: {db.get_subscribers_count()}"
        )
        logger.info(f"Удалено {len(inactive_users)} неактивных подписчиков")
    else:
        await message.answer("ℹ️ Неактивных подписчиков не найдено")

# Обработка добавления бота в группу
@router.message(lambda m: m.new_chat_members)
async def on_new_chat_members(message: Message):
    for user in message.new_chat_members:
        if user.id == (await bot.get_me()).id:
            welcome_text = f"""
✅ <b>Бот добавлен в группу!</b>

<b>Информация о группе:</b>
├ Название: {message.chat.title}
├ ID: <code>{message.chat.id}</code>
└ Тип: {message.chat.type}

<b>Для работы бота:</b>
1. Сделайте бота администратором
2. Дайте права на чтение сообщений
3. Для пересылки ответьте на сообщение командой /forward

<b>База данных активна:</b>
├ Сообщения сохраняются в БД
├ Новые подписчики получают последние 5 сообщений
└ Всего рассылок: {db.get_broadcasts_count()}

<b>Полезные команды:</b>
/info - информация о боте в этой группе
            """
            
            await message.answer(welcome_text, parse_mode=ParseMode.HTML)
            logger.info(f"Бот добавлен в группу: {message.chat.title} ({message.chat.id})")

# Основная функция
async def main():
    logger.info("=" * 50)
    logger.info("Запуск бота с базой данных SQLite")
    logger.info(f"Администратор: {ADMIN_ID}")
    logger.info(f"Подписчиков в базе: {db.get_subscribers_count()}")
    logger.info(f"Рассылок в базе: {db.get_broadcasts_count()}")
    logger.info(f"Файл базы данных: {DB_FILE}")
    logger.info("=" * 50)
    
    try:
        me = await bot.get_me()
        logger.info(f"Бот успешно запущен: @{me.username}")
        logger.info(f"ID бота: {me.id}")
        logger.info(f"Имя бота: {me.full_name}")
    except Exception as e:
        logger.error(f"Ошибка подключения к Telegram: {e}")
        logger.error("Проверьте токен бота в настройках!")
        return
    
    # Удаляем вебхук (если был)
    await bot.delete_webhook(drop_pending_updates=True)
    
    # Запускаем поллинг
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Бот остановлен пользователем")
    except Exception as e:
        logger.error(f"Критическая ошибка: {e}")