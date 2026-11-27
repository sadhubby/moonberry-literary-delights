import os
import asyncio
import zipfile
import io
import requests
from dotenv import load_dotenv
from jinja2 import Environment, FileSystemLoader
from playwright.async_api import async_playwright
from PIL import Image, ImageCms
from telegram import Update, InputMediaPhoto
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    filters,
    ContextTypes,
)

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
OWNER_ID = int(os.getenv("MY_TELEGRAM_USER_ID", 0))

env = Environment(loader=FileSystemLoader("templates"))

SYNOPSIS, VIBE, HITS_MISSES, WORDS, TAKEAWAYS, QUOTE, RATING, WRAP_UP = range(8)

async def fetch_book_info(title_query: str):
    try:
        url = f"https://openlibrary.org/search.json?q={requests.utils.quote(title_query)}"
        res = requests.get(url).json()
        if res.get("docs"):
            doc = res["docs"][0]
            title = doc.get("title", title_query)
            author = doc.get("author_name", ["Unknown Author"])[0]
            cover_id = doc.get("cover_i")
            cover_url = f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg" if cover_id else ""
            return {"title": title, "author": author, "cover_url": cover_url}
    except Exception as e:
        print(f"API Error: {e}")
    return {"title": title_query, "author": "Unknown", "cover_url": ""}

async def render_slide(template_name: str, context: dict, output_path: str):
    template = env.get_template(template_name)
    html_content = template.render(context)

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1080})
        await page.set_content(html_content)
        await page.wait_for_timeout(1000)
        screenshot_bytes = await page.screenshot(type="png")
        await browser.close()

    img = Image.open(io.BytesIO(screenshot_bytes)).convert("RGB")
    srgb_profile = ImageCms.createProfile("sRGB")
    icc_bytes = ImageCms.ImageCmsProfile(srgb_profile).tobytes()
    img.save(output_path, format="JPEG", quality=95, icc_profile=icc_bytes)

# --- Conversation Steps ---

async def start_review(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return ConversationHandler.END

    query = " ".join(context.args)
    if not query:
        await update.message.reply_text("Please provide a book title! Example: `/review Project Hail Mary`", parse_mode="Markdown")
        return ConversationHandler.END

    status = await update.message.reply_text("🔍 Fetching book metadata from Open Library...")
    book_meta = await fetch_book_info(query)
    
    context.user_data["title"] = book_meta["title"]
    context.user_data["author"] = book_meta["author"]
    context.user_data["cover_url"] = book_meta["cover_url"]

    await status.delete()
    await update.message.reply_text(
        f"📖 **Slide 1/8 (Cover):** Found *{book_meta['title']}* by {book_meta['author']}.\n\n"
        "Now, send me the **Synopsis / Premise** for Slide 2:",
        parse_mode="Markdown"
    )
    return SYNOPSIS

async def collect_synopsis(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["synopsis"] = update.message.text
    await update.message.reply_text("✨ **Slide 3/8:** Send me your thoughts on the **Vibe & Pacing**:", parse_mode="Markdown")
    return VIBE

async def collect_vibe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["vibe"] = update.message.text
    await update.message.reply_text(
        "⚖️ **Slide 4/8:** Send your **Loved & Meh** entries.\n"
        "Format them like this (separated by `--`):\n\n"
        "- loved entry 1\n- loved entry 2\n--\n- meh entry 1\n- meh entry 2",
        parse_mode="Markdown"
    )
    return HITS_MISSES

async def collect_hits_misses(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if "--" in text:
        parts = text.split("--")
        context.user_data["loved"] = parts[0].strip()
        context.user_data["meh"] = parts[1].strip() if len(parts) > 1 else ""
    else:
        context.user_data["loved"] = text
        context.user_data["meh"] = ""

    await update.message.reply_text("📚 **Slide 5/8:** Send any **New Words Learned** or definitions:", parse_mode="Markdown")
    return WORDS

async def collect_words(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["words"] = update.message.text
    await update.message.reply_text("💡 **Slide 6/8:** Send your **Key Takeaways**:", parse_mode="Markdown")
    return TAKEAWAYS

async def collect_takeaways(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["takeaways"] = update.message.text
    await update.message.reply_text("💬 **Slide 7/8:** Send your **Favorite Quote** from the book:", parse_mode="Markdown")
    return QUOTE

async def collect_quote(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["quote"] = update.message.text
    await update.message.reply_text("⭐ **Slide 8/8 (Rating):** Send your **Star Rating** (e.g. 4.8):", parse_mode="Markdown")
    return RATING

async def collect_rating(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["rating"] = update.message.text
    await update.message.reply_text("📝 Finally, send a short **Final Wrap-up / Verdict** sentence:", parse_mode="Markdown")
    return WRAP_UP

async def finish_and_generate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["wrap_up"] = update.message.text
    data = context.user_data

    status_msg = await update.message.reply_text("🎨 Rendering your 8 grainy bookish slides with corner flowers...")

    os.makedirs("output", exist_ok=True)
    paths = []

    templates_map = [
        ("slide_1_cover.html", "slide_1.jpg", data),
        ("slide_2_synopsis.html", "slide_2.jpg", {"synopsis": data["synopsis"]}),
        ("slide_3_vibe.html", "slide_3.jpg", {"vibe": data["vibe"]}),
        ("slide_4_hits_misses.html", "slide_4.jpg", {"loved": data["loved"], "meh": data["meh"]}),
        ("slide_5_words.html", "slide_5.jpg", {"words": data["words"]}),
        ("slide_6_takeaways.html", "slide_6.jpg", {"takeaways": data["takeaways"]}),
        ("slide_7_quote.html", "slide_7.jpg", {"quote": data["quote"]}),
        ("slide_8_rating.html", "slide_8.jpg", {"rating": data["rating"], "wrap_up": data["wrap_up"]}),
    ]

    for tmpl, filename, payload in templates_map:
        out_path = f"output/{filename}"
        await render_slide(tmpl, payload, out_path)
        paths.append(out_path)

    media_group = [InputMediaPhoto(open(path, "rb")) for path in paths]
    await context.bot.send_media_group(chat_id=update.effective_chat.id, media=media_group)

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as zf:
        for path in paths:
            zf.write(path, arcname=os.path.basename(path))
    zip_buffer.seek(0)

    await context.bot.send_document(
        chat_id=update.effective_chat.id,
        document=zip_buffer,
        filename="book_review_paper_slides.zip",
        caption="📦 All 8 grainy paper-textured sRGB slides with corner flowers ready for Instagram!"
    )
    await status_msg.delete()
    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ Review generation cancelled.")
    return ConversationHandler.END

async def run_bot():
    app = ApplicationBuilder().token(TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("review", start_review)],
        states={
            SYNOPSIS: [MessageHandler(filters.TEXT & ~filters.COMMAND, collect_synopsis)],
            VIBE: [MessageHandler(filters.TEXT & ~filters.COMMAND, collect_vibe)],
            HITS_MISSES: [MessageHandler(filters.TEXT & ~filters.COMMAND, collect_hits_misses)],
            WORDS: [MessageHandler(filters.TEXT & ~filters.COMMAND, collect_words)],
            TAKEAWAYS: [MessageHandler(filters.TEXT & ~filters.COMMAND, collect_takeaways)],
            QUOTE: [MessageHandler(filters.TEXT & ~filters.COMMAND, collect_quote)],
            RATING: [MessageHandler(filters.TEXT & ~filters.COMMAND, collect_rating)],
            WRAP_UP: [MessageHandler(filters.TEXT & ~filters.COMMAND, finish_and_generate)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(conv_handler)
    print("🤖 Interactive Bookish Review Bot is running...")

    await app.initialize()
    await app.start()
    await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)

    stop_signal = asyncio.Future()
    try:
        await stop_signal
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()

def main():
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        print("\n🤖 Bot stopped gracefully.")

if __name__ == "__main__":
    main()