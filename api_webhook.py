import logging
import asyncio
import duckdb
import json
import os
from fastapi import FastAPI, Request
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
)

# --- CONFIGURATION ---
# Use environment variables in production
BOT_TOKEN = os.getenv("BOT_TOKEN", "9073480669:AAHrrFlSkfmr4PJfNF1YiJWVRDokovZS7IQ")
ADMIN_ID = 6337537908
EASTER_EGG_NUMBER = "9810769863"
EASTER_EGG_RESPONSE = "PAPA SE MAJE?!?"
DEVELOPER_TAG = "@Xtreeme_99"

SHARD_URL_TEMPLATE = "https://huggingface.co/datasets/CutehackX/hitek-data-bucket/resolve/main/final_master_shard_{last_digit}.parquet"
ALT_SHARD_URL_TEMPLATE = "https://huggingface.co/datasets/CutehackX/hitek-data-bucket/resolve/main/alt_master_shard_{last_digit}.parquet"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- FASTAPI APP ---
app = FastAPI()

# Global storage for the Telegram Application instance
# In serverless, this will be re-initialized on cold starts.
_tg_app: Application = None

# --- DUCKDB SETUP ---
# DuckDB connection is local to the function instance.
# It is safe to create it globally, but it will reset on cold start.
con = duckdb.connect()
try:
    con.execute("INSTALL httpfs;")
    con.execute("LOAD httpfs;")
    logger.info("DuckDB initialized.")
except Exception as e:
    logger.error(f"DuckDB init failed: {e}")

# --- INLINE KEYBOARDS (Unchanged from your code) ---
def get_main_menu() -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("🔍 Search Number", callback_data="action:search"),
            InlineKeyboardButton("📊 Stats", callback_data="action:stats")
        ],
        [
            InlineKeyboardButton("ℹ️ About", callback_data="action:about"),
            InlineKeyboardButton("🛠️ Admin", callback_data="action:admin")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_search_prompt_menu() -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("✅ I'm Ready", callback_data="action:ready"),
            InlineKeyboardButton("❌ Cancel", callback_data="action:home")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_result_menu(number: str, is_admin: bool = False) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("📋 Copy Number", callback_data=f"copy:{number}"),
            InlineKeyboardButton("🔄 Re-search", callback_data=f"action:resubmit:{number}")
        ]
    ]
    if is_admin:
        keyboard.append([
            InlineKeyboardButton("🔬 Raw JSON View", callback_data=f"admin:raw:{number}")
        ])
    keyboard.append([
        InlineKeyboardButton("🏠 Back to Menu", callback_data="action:home")
    ])
    return InlineKeyboardMarkup(keyboard)

# --- DATA FETCHING (Unchanged logic, but ensure it's thread-safe) ---
def fetch_number_data(number: str) -> dict:
    try:
        last_digit = number[-1]
        primary_url = SHARD_URL_TEMPLATE.format(last_digit=last_digit)
        alt_url = ALT_SHARD_URL_TEMPLATE.format(last_digit=last_digit)
        
        main_records = []
        alt_records = []

        try:
            query_main = f"""
                SELECT * FROM read_parquet('{primary_url}') WHERE mobile = '{number}'
            """
            df_main = con.execute(query_main).df()
            if not df_main.empty:
                main_records = df_main.to_dict(orient="records")
        except Exception as e:
            logger.warning(f"Main shard query failed: {e}")

        try:
            query_alt = f"""
                SELECT * FROM read_parquet('{alt_url}') WHERE alt = '{number}'
            """
            df_alt = con.execute(query_alt).df()
            if not df_alt.empty:
                alt_records = df_alt.to_dict(orient="records")
        except Exception as e:
            logger.warning(f"Alt shard query failed: {e}")

        if not main_records and not alt_records:
            return {"status": "not_found", "phone": number}
            
        return {
            "status": "success",
            "Data": {
                "Main_Records": main_records,
                "Alt_Records": alt_records
            }
        }
    except Exception as e:
        logger.error(f"Critical DuckDB error: {str(e)}")
        return {"status": "error", "message": f"Database processing error: {str(e)}"}

# --- FORMATTING (Unchanged) ---
def format_number_display(data: dict, number: str) -> str:
    if data.get("status") == "not_found":
        return (
            f"🔍 <b>Search Results for {number}</b>\n\n"
            f"❌ <b>No records found</b> in the database.\n"
            f"The number may be unregistered or not in our shards."
        )
    if data.get("status") == "error":
        return (
            f"⚠️ <b>System Error</b>\n\n"
            f"Failed to fetch data: {data.get('message')}\n"
            f"Please try again later."
        )

    main_records = data.get("Data", {}).get("Main_Records", [])
    alt_records = data.get("Data", {}).get("Alt_Records", [])
    
    html = f"📊 <b>Intelligence Report: {number}</b>\n"
    html += f"📡 <i>Source: Hitek Data Gateway</i>\n\n"
    
    if main_records:
        html += "🟢 <b>Main Records</b>\n"
        for idx, rec in enumerate(main_records, 1):
            name = rec.get("name", "N/A")
            email = rec.get("email", "N/A")
            location = rec.get("location", rec.get("city", "N/A"))
            html += f"<b>{idx}.</b> 👤 <code>{name}</code>\n"
            html += f"📧 <code>{email}</code>\n"
            html += f"📍 <code>{location}</code>\n\n"
    else:
        html += "🟢 <b>Main Records:</b> None found\n\n"

    if alt_records:
        html += "🔵 <b>Alt Records</b>\n"
        for idx, rec in enumerate(alt_records, 1):
            name = rec.get("name", "N/A")
            email = rec.get("email", "N/A")
            html += f"<b>{idx}.</b> 👤 <code>{name}</code>\n"
            html += f"📧 <code>{email}</code>\n\n"
    else:
        html += "🔵 <b>Alt Records:</b> None found\n\n"
        
    html += f"👨‍💻 <i>Dev: {DEVELOPER_TAG}</i>"
    return html

# --- HANDLERS (Refactored for Async/Webhook) ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = (
        f"👋 <b>Welcome, {user.first_name}!</b>\n\n"
        "I am <b>NumIntel Pro</b>, powered by the Shilajit.\n"
        "Analyze phone numbers for detailed intelligence reports.\n\n"
        "🔹 Send a number directly (e.g., 9810769863)\n"
        "🔹 Or use the menu below."
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=get_main_menu())

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "📖 <b>How to Use NumIntel Pro</b>\n\n"
        "1️⃣ <b>Direct Search:</b> Send a phone number (10-15 digits).\n"
        "2️⃣ <b>Inline Menu:</b> Use the buttons to navigate.\n"
        "3️⃣ <b>Admin Mode:</b> If you are the admin, click 'Admin' for raw data views.\n\n"
        "⚠️ <b>Note:</b> Data is fetched live from the Hitek Parquet Cloud Engine."
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=get_main_menu())

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id != ADMIN_ID:
        await update.message.reply_text("🔒 Access Denied. This command is restricted to the admin.")
        return
    text = (
        "🛠️ <b>Admin Dashboard</b>\n\n"
        f"✅ <b>Bot Status:</b> Online\n"
        f"👤 <b>Admin ID:</b> {ADMIN_ID}\n\n"
        "You now have access to the <b>Raw JSON View</b> button on result screens."
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=get_main_menu())

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if not text.isdigit() or not (10 <= len(text) <= 15):
        await update.message.reply_text(
            "⚠️ Please send a valid phone number (10-15 digits).\n"
            "Example: 9810769863",
            reply_markup=get_main_menu()
        )
        return
    await process_number(update, text, is_admin=(update.effective_user.id == ADMIN_ID))

async def process_number(update: Update, number: str, is_admin: bool = False):
    global _tg_app # Not strictly needed if using context.bot, but good for explicit calls
    
    if number == EASTER_EGG_NUMBER:
        await update.message.reply_text(
            f"👑 <b>SPECIAL DETECTION</b>\n\n"
            f"📞 Number: <code>{number}</code>\n\n"
            f"💬 <b>{EASTER_EGG_RESPONSE}</b>\n\n"
            f"👨‍💻 <i>Dev: {DEVELOPER_TAG}</i>",
            parse_mode=ParseMode.HTML,
            reply_markup=get_result_menu(number, is_admin)
        )
        return

    # Show loading state
    loading_msg = await update.message.reply_text(
        "⏳ Querying Hitek Data Gateway...\nPlease wait.",
        reply_markup=get_main_menu()
    )
    
    # Fetch data in a thread to avoid blocking the event loop
    data = await asyncio.to_thread(fetch_number_data, number)
    
    html_content = format_number_display(data, number)
    try:
        await loading_msg.edit_text(
            html_content,
            parse_mode=ParseMode.HTML,
            reply_markup=get_result_menu(number, is_admin)
        )
    except Exception as e:
        # Fallback if edit fails (e.g. message too old)
        await update.message.reply_text(html_content, parse_mode=ParseMode.HTML, reply_markup=get_result_menu(number, is_admin))

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user = update.effective_user
    is_admin = (user.id == ADMIN_ID)

    if data.startswith("action:home"):
        await query.edit_message_text(
            "🏠 <b>Main Menu</b>\n\nSelect an option to continue.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_main_menu()
        )
    elif data.startswith("action:search"):
        await query.edit_message_text(
            "🔍 <b>Search Mode Active</b>\n\n"
            "Please send a phone number (10-15 digits) in the chat.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_search_prompt_menu()
        )
    elif data.startswith("action:ready"):
        await query.edit_message_text(
            "✅ <b>Ready to Search</b>\n\n"
            "Send a number now.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_main_menu()
        )
    elif data.startswith("action:about"):
        await query.edit_message_text(
            "ℹ️ <b>About NumIntel Pro</b>\n\n"
            "A professional phone intelligence tool powered by FastAPI and DuckDB.\n"
            f"Developed by <b>{DEVELOPER_TAG}</b>.\n"
            "Data source: HuggingFace Parquet Cloud Engine.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_main_menu()
        )
    elif data.startswith("action:stats"):
        await query.edit_message_text(
            "📊 <b>System Stats</b>\n\n"
            "🟢 API Status: <b>Operational</b>\n"
            "🗄️ Database: <b>DuckDB (Parquet)</b>\n"
            "🚀 Uptime: <b>99.9%</b>\n\n"
            "Real-time stats require a persistent backend.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_main_menu()
        )
    elif data.startswith("action:admin"):
        if not is_admin:
            await query.edit_message_text(
                "🔒 <b>Access Denied</b>\n\n"
                "This section is restricted to the system administrator.",
                parse_mode=ParseMode.HTML,
                reply_markup=get_main_menu()
            )
        else:
            await query.edit_message_text(
                "🛠️ <b>Admin Panel</b>\n\n"
                f"✅ Bot ID: {BOT_TOKEN[:10]}...\n\n"
                "You can now use the <b>Raw JSON View</b> on any number result.",
                parse_mode=ParseMode.HTML,
                reply_markup=get_main_menu()
            )
    elif data.startswith("copy:"):
        number = data.split(":")[1]
        await query.edit_message_text(
            f"📋 <b>Number Copied</b>\n\n"
            f"📞 <code>{number}</code>\n\n"
            "You can now copy this number.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_result_menu(number, is_admin)
        )
    elif data.startswith("action:resubmit:"):
        number = data.split(":")[2]
        # Note: process_number expects an Update object. 
        # For callback queries, we need to simulate the message context or just call the logic directly.
        # Easiest way: Reply to the callback query with the result.
        await process_number_from_callback(query, number, is_admin)
    elif data.startswith("admin:raw:"):
        if not is_admin:
            await query.answer("Access Denied", show_alert=True)
            return
        number = data.split(":")[2]
        data_res = await asyncio.to_thread(fetch_number_data, number)
        raw_json = str(data_res)
        if len(raw_json) > 3000:
            raw_json = raw_json[:3000] + "\n... [TRUNCATED]"
        await query.edit_message_text(
            f"🔬 <b>Raw JSON Response</b>\n\n<pre>{raw_json}</pre>",
            parse_mode=ParseMode.HTML,
            reply_markup=get_result_menu(number, is_admin)
        )
    else:
        await query.answer("Unknown command")

async def process_number_from_callback(query, number: str, is_admin: bool):
    """Helper to process a number from a callback query."""
    # We can't easily 'edit' the callback message with a loading state and then edit again
    # without complex state management