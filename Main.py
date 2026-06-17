import os
import threading
import sqlite3
import telebot
from telebot import types
from flask import Flask

# --- 1. DUMMY WEB SERVER (Keep Render alive) ---
app = Flask(__name__)

@app.route('/')
def home():
    return "Bot is running!"

def run_web_server():
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)

# Start web server in background
threading.Thread(target=run_web_server, daemon=True).start()

# --- 2. BOT INITIALIZATION ---
# Pulling from Render Environment Variables
API_TOKEN = os.environ.get('API_TOKEN')
OWNER_ID = 8820081965

if not API_TOKEN:
    raise ValueError("❌ No API_TOKEN found in Environment Variables!")

bot = telebot.TeleBot(API_TOKEN)
USER_DATA = {}

# --- 3. DATABASE SETUP ---
def init_db():
    conn = sqlite3.connect('channels.db')
    cursor = conn.cursor()
    cursor.execute('''CREATE TABLE IF NOT EXISTS channels 
                      (id TEXT, name TEXT, owner_id INTEGER, 
                      PRIMARY KEY (id, owner_id))''')
    conn.commit()
    conn.close()

def get_user_channels(user_id):
    conn = sqlite3.connect('channels.db')
    cursor = conn.cursor()
    cursor.execute('SELECT id, name FROM channels WHERE owner_id = ?', (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return {row[0]: row[1] for row in rows}

init_db()

# --- 4. BOT COMMANDS ---
@bot.message_handler(commands=['start', 'menu'])
def send_welcome(message):
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(types.InlineKeyboardButton("⚙️ Manage My Channels", callback_data="manage_channels"),
               types.InlineKeyboardButton("📝 Create New Post", callback_data="create_post"))
    
    status = "👑 Admin" if message.chat.id == OWNER_ID else "👤 Member"
    bot.send_message(message.chat.id, f"🤖 **Fallen Multi-User Bot**\nStatus: {status}", 
                     reply_markup=markup, parse_mode="Markdown")

@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    chat_id = call.message.chat.id
    channels = get_user_channels(chat_id)

    if call.data == "menu":
        send_welcome(call.message)
    elif call.data == "manage_channels":
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("➕ Add New Channel", callback_data="add_channel"))
        if channels:
            markup.add(types.InlineKeyboardButton("➖ Remove Channel", callback_data="list_remove_channel"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="menu"))
        bot.edit_message_text("⚙️ **Manage Your Channels**", chat_id, call.message.message_id, reply_markup=markup)
    elif call.data == "list_remove_channel":
        markup = types.InlineKeyboardMarkup()
        for cid, name in channels.items():
            markup.add(types.InlineKeyboardButton(f"❌ {name}", callback_data=f"remove_{cid}"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="manage_channels"))
        bot.edit_message_text("Select to remove:", chat_id, call.message.message_id, reply_markup=markup)
    elif call.data.startswith("remove_"):
        cid = call.data.replace("remove_", "")
        conn = sqlite3.connect('channels.db')
        cursor = conn.cursor()
        cursor.execute('DELETE FROM channels WHERE id = ? AND owner_id = ?', (cid, chat_id))
        conn.commit()
        conn.close()
        bot.answer_callback_query(call.id, "✅ Removed successfully.")
        handle_callbacks(call)
    elif call.data == "add_channel":
        msg = bot.edit_message_text("Send channel ID/Username:", chat_id, call.message.message_id)
        bot.register_next_step_handler(msg, process_channel_registration)
    elif call.data == "create_post":
        if not channels:
            bot.answer_callback_query(call.id, "❌ No channels linked!", show_alert=True)
            return
        markup = types.InlineKeyboardMarkup()
        for cid, name in channels.items():
            markup.add(types.InlineKeyboardButton(name, callback_data=f"select_{cid}"))
        bot.edit_message_text("🎯 Choose channel:", chat_id, call.message.message_id, reply_markup=markup)
    elif call.data.startswith("select_"):
        USER_DATA[chat_id] = {'target_channel': call.data.replace("select_", "")}
        msg = bot.edit_message_text("🖼️ Step 1: Send photo or /skip", chat_id, call.message.message_id)
        bot.register_next_step_handler(msg, process_media_step)
    elif call.data == "publish_post":
        data = USER_DATA.get(chat_id)
        if data:
            try:
                if data.get('photo'): bot.send_photo(data['target_channel'], data['photo'], caption=data.get('text'), reply_markup=data.get('markup'), parse_mode="HTML")
                else: bot.send_message(data['target_channel'], data.get('text'), reply_markup=data.get('markup'), parse_mode="HTML")
                bot.edit_message_text("🎉 Published!", chat_id, call.message.message_id)
            except Exception as e: bot.send_message(chat_id, f"❌ Error: {e}")
        USER_DATA.pop(chat_id, None)
    elif call.data == "cancel_post":
        bot.edit_message_text("🗑️ Canceled.", chat_id, call.message.message_id)
        USER_DATA.pop(chat_id, None)

def process_channel_registration(message):
    try:
        chat = bot.get_chat(message.text if not message.forward_from_chat else message.forward_from_chat.id)
        if chat.type == 'channel':
            conn = sqlite3.connect('channels.db')
            cursor = conn.cursor()
            cursor.execute('INSERT OR REPLACE INTO channels VALUES (?, ?, ?)', (str(chat.id), chat.title, message.chat.id))
            conn.commit()
            conn.close()
            bot.send_message(message.chat.id, f"✅ Linked: {chat.title}")
        else: bot.send_message(message.chat.id, "❌ Not a channel.")
    except Exception as e: bot.send_message(message.chat.id, f"❌ Error: {e}")
    send_welcome(message)

def process_media_step(message):
    chat_id = message.chat.id
    USER_DATA[chat_id]['photo'] = message.photo[-1].file_id if message.content_type == 'photo' else None
    msg = bot.send_message(chat_id, "✏️ Step 2: Send text caption:")
    bot.register_next_step_handler(msg, process_text_step)

def process_text_step(message):
    USER_DATA[message.chat.id]['text'] = message.html_text if message.text else message.html_caption
    msg = bot.send_message(message.chat.id, "🔗 Step 3: Send buttons (Name - URL) or /skip:")
    bot.register_next_step_handler(msg, process_buttons_step)

def process_buttons_step(message):
    chat_id = message.chat.id
    markup = types.InlineKeyboardMarkup()
    if message.text != '/skip':
        for line in message.text.split('\n'):
            row = [types.InlineKeyboardButton(p.split('-')[0].strip(), url=p.split('-')[1].strip()) for p in line.split('|') if '-' in p]
            if row: markup.add(*row)
    USER_DATA[chat_id]['markup'] = markup if message.text != '/skip' else None
    
    data = USER_DATA[chat_id]
    if data['photo']: bot.send_photo(chat_id, data['photo'], caption=data['text'], reply_markup=markup, parse_mode="HTML")
    else: bot.send_message(chat_id, data['text'], reply_markup=markup, parse_mode="HTML")
    
    cm = types.InlineKeyboardMarkup()
    cm.add(types.InlineKeyboardButton("🚀 Publish", callback_data="publish_post"), types.InlineKeyboardButton("❌ Cancel", callback_data="cancel_post"))
    bot.send_message(chat_id, "Confirm publish?", reply_markup=cm)

print("🤖 Bot Online...")
bot.infinity_polling(skip_pending=True)
    
