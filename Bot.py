# telegram_drive_bot.py
# Telegram Drive Storage Bot (Telegram-only, no web UI)
# Python 3.10+
# pip install -r requirements.txt

import os
import sqlite3
import logging
from datetime import datetime

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ======================================================
# CONFIG
# ======================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")
STORAGE_CHANNEL_ID = int(os.getenv("STORAGE_CHANNEL_ID", "-1001234567890"))
OWNER_ID = int(os.getenv("OWNER_ID", "123456789"))

DB_NAME = "drive.db"
PAGE_SIZE = 8

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

# ======================================================
# DATABASE
# ======================================================

conn = sqlite3.connect(DB_NAME, check_same_thread=False)
cur = conn.cursor()

cur.execute("""
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT,
    file_type TEXT,
    file_size INTEGER,
    tg_file_id TEXT,
    channel_msg_id INTEGER,
    uploader_id INTEGER,
    created_at TEXT
)
""")

conn.commit()

# ======================================================
# HELPERS
# ======================================================

def human_size(size):
    if not size:
        return "0 B"
    power = 1024
    units = ["B", "KB", "MB", "GB", "TB"]
    n = 0
    while size >= power and n < len(units)-1:
        size /= power
        n += 1
    return f"{size:.2f} {units[n]}"

def owner_only(user_id):
    return user_id == OWNER_ID

def add_file(data):
    cur.execute("""
        INSERT INTO files (
            file_name,file_type,file_size,
            tg_file_id,channel_msg_id,
            uploader_id,created_at
        )
        VALUES (?,?,?,?,?,?,?)
    """, data)
    conn.commit()
    return cur.lastrowid

def get_file(fid):
    cur.execute("SELECT * FROM files WHERE id=?", (fid,))
    return cur.fetchone()

def search_files(q):
    cur.execute("""
        SELECT id,file_name,file_size
        FROM files
        WHERE file_name LIKE ?
        ORDER BY id DESC
        LIMIT 20
    """, (f"%{q}%",))
    return cur.fetchall()

def total_files():
    cur.execute("SELECT COUNT(*) FROM files")
    return cur.fetchone()[0]

def total_size():
    cur.execute("SELECT SUM(file_size) FROM files")
    x = cur.fetchone()[0]
    return x or 0

def get_page(page=0):
    offset = page * PAGE_SIZE
    cur.execute("""
        SELECT id,file_name,file_size
        FROM files
        ORDER BY id DESC
        LIMIT ? OFFSET ?
    """, (PAGE_SIZE, offset))
    return cur.fetchall()

def delete_file(fid):
    cur.execute("DELETE FROM files WHERE id=?", (fid,))
    conn.commit()

# ======================================================
# COMMANDS
# ======================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = """
📦 *Telegram Drive Bot*

Send any file/photo/video/audio/document to upload.

Commands:
/start - start
/help - help
/files - browse files
/search name
/get ID
/delete ID
/rename ID new_name
/stats
"""
    await update.message.reply_text(txt, parse_mode="Markdown")

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await start(update, context)

async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    files = total_files()
    size = total_size()

    await update.message.reply_text(
        f"📊 Total Files: {files}\n💾 Used Storage: {human_size(size)}"
    )

async def files_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_page(update.message.reply_text, 0)

async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        return await update.message.reply_text("Usage: /search name")

    q = " ".join(context.args)
    rows = search_files(q)

    if not rows:
        return await update.message.reply_text("No results.")

    txt = "🔍 Search Results:\n\n"
    kb = []

    for r in rows:
        fid, name, size = r
        txt += f"{fid}. {name} ({human_size(size)})\n"
        kb.append([InlineKeyboardButton(
            f"📥 {fid}", callback_data=f"get_{fid}"
        )])

    await update.message.reply_text(
        txt,
        reply_markup=InlineKeyboardMarkup(kb)
    )

async def get_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        return await update.message.reply_text("Usage: /get ID")

    fid = context.args[0]
    row = get_file(fid)

    if not row:
        return await update.message.reply_text("File not found.")

    await send_saved_file(update, row)

async def delete_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not owner_only(update.effective_user.id):
        return await update.message.reply_text("Owner only.")

    if not context.args:
        return await update.message.reply_text("Usage: /delete ID")

    fid = context.args[0]
    row = get_file(fid)

    if not row:
        return await update.message.reply_text("Not found.")

    delete_file(fid)
    await update.message.reply_text("Deleted.")

async def rename_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not owner_only(update.effective_user.id):
        return await update.message.reply_text("Owner only.")

    if len(context.args) < 2:
        return await update.message.reply_text(
            "Usage: /rename ID new_name"
        )

    fid = context.args[0]
    new_name = " ".join(context.args[1:])

    cur.execute(
        "UPDATE files SET file_name=? WHERE id=?",
        (new_name, fid)
    )
    conn.commit()

    await update.message.reply_text("Renamed.")

# ======================================================
# UPLOAD HANDLER
# ======================================================

async def upload_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message

    media = None
    file_name = "file"
    file_type = "document"
    size = 0

    if msg.document:
        media = msg.document
        file_name = media.file_name or "document"
        file_type = "document"
        size = media.file_size or 0

    elif msg.video:
        media = msg.video
        file_name = getattr(media, "file_name", None) or "video.mp4"
        file_type = "video"
        size = media.file_size or 0

    elif msg.audio:
        media = msg.audio
        file_name = getattr(media, "file_name", None) or "audio.mp3"
        file_type = "audio"
        size = media.file_size or 0

    elif msg.photo:
        media = msg.photo[-1]
        file_name = "photo.jpg"
        file_type = "photo"
        size = media.file_size or 0

    else:
        return

    sent = await msg.copy(chat_id=STORAGE_CHANNEL_ID)

    fid = add_file((
        file_name,
        file_type,
        size,
        media.file_id,
        sent.message_id,
        update.effective_user.id,
        datetime.utcnow().isoformat()
    ))

    await update.message.reply_text(
        f"✅ Uploaded\n🆔 ID: {fid}\n📄 {file_name}\n💾 {human_size(size)}"
    )

# ======================================================
# SEND STORED FILE
# ======================================================

async def send_saved_file(update, row):
    (
        dbid,
        file_name,
        file_type,
        file_size,
        tg_file_id,
        channel_msg_id,
        uploader_id,
        created_at
    ) = row

    caption = f"📄 {file_name}\n🆔 {dbid}\n💾 {human_size(file_size)}"

    if file_type == "document":
        await update.effective_chat.send_document(
            tg_file_id,
            caption=caption
        )
    elif file_type == "video":
        await update.effective_chat.send_video(
            tg_file_id,
            caption=caption
        )
    elif file_type == "audio":
        await update.effective_chat.send_audio(
            tg_file_id,
            caption=caption
        )
    elif file_type == "photo":
        await update.effective_chat.send_photo(
            tg_file_id,
            caption=caption
        )
    else:
        await update.effective_chat.send_document(
            tg_file_id,
            caption=caption
        )

# ======================================================
# PAGINATION
# ======================================================

async def send_page(reply_func, page):
    rows = get_page(page)

    if not rows:
        return await reply_func("No files.")

    txt = f"📂 Files Page {page+1}\n\n"
    kb = []

    for r in rows:
        fid, name, size = r
        txt += f"{fid}. {name} ({human_size(size)})\n"
        kb.append([
            InlineKeyboardButton(
                f"📥 {fid}",
                callback_data=f"get_{fid}"
            )
        ])

    nav = []
    if page > 0:
        nav.append(
            InlineKeyboardButton("⬅️ Prev", callback_data=f"page_{page-1}")
        )

    if len(rows) == PAGE_SIZE:
        nav.append(
            InlineKeyboardButton("➡️ Next", callback_data=f"page_{page+1}")
        )

    if nav:
        kb.append(nav)

    await reply_func(
        txt,
        reply_markup=InlineKeyboardMarkup(kb)
    )

# ======================================================
# CALLBACKS
# ======================================================

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    data = q.data

    if data.startswith("get_"):
        fid = data.split("_")[1]
        row = get_file(fid)

        if not row:
            return await q.message.reply_text("Not found.")

        await send_saved_file(update, row)

    elif data.startswith("page_"):
        page = int(data.split("_")[1])

        rows = get_page(page)

        if not rows:
            return await q.message.edit_text("No files.")

        txt = f"📂 Files Page {page+1}\n\n"
        kb = []

        for r in rows:
            fid, name, size = r
            txt += f"{fid}. {name} ({human_size(size)})\n"
            kb.append([
                InlineKeyboardButton(
                    f"📥 {fid}",
                    callback_data=f"get_{fid}"
                )
            ])

        nav = []

        if page > 0:
            nav.append(
                InlineKeyboardButton(
                    "⬅️ Prev",
                    callback_data=f"page_{page-1}"
                )
            )

        if len(rows) == PAGE_SIZE:
            nav.append(
                InlineKeyboardButton(
                    "➡️ Next",
                    callback_data=f"page_{page+1}"
                )
            )

        if nav:
            kb.append(nav)

        await q.message.edit_text(
            txt,
            reply_markup=InlineKeyboardMarkup(kb)
        )

# ======================================================
# MAIN
# ======================================================

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("files", files_cmd))
    app.add_handler(CommandHandler("search", search_cmd))
    app.add_handler(CommandHandler("get", get_cmd))
    app.add_handler(CommandHandler("delete", delete_cmd))
    app.add_handler(CommandHandler("rename", rename_cmd))

    app.add_handler(CallbackQueryHandler(callback_handler))

    app.add_handler(MessageHandler(
        filters.Document.ALL |
        filters.VIDEO |
        filters.AUDIO |
        filters.PHOTO,
        upload_file
    ))

    print("Bot Running...")
    app.run_polling()

if __name__ == "__main__":
    main()
