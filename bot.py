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
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
OWNER_ID = int(os.getenv("MY_TELEGRAM_USER_ID", 0))

env = Environment(loader=FileSystemLoader("templates"))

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

async def generate_review_slides(data: dict) -> list[str]:
    os.makedirs("output", exist_ok=True)
    paths = []

    templates_map = [
        ("slide_1_cover.html", "slide_1.jpg"),
        ("slide_2_synopsis.html", "slide_2.jpg"),
        ("slide_3_vibe.html", "slide_3.jpg"),
        ("slide_4_hits_misses.html", "slide_4.jpg"),
        ("slide_5_words.html", "slide_5.jpg"),
        ("slide_6_takeaways.html", "slide_6.jpg"),
        ("slide_7_quote.html", "slide_7.jpg"),
        ("slide_8_rating.html", "slide_8.jpg"),
    ]

    for tmpl, filename in templates_map:
        out_path = f"output/{filename}"
        await render_slide(tmpl, data, out_path)
        paths.append(out_path)

    return paths

async def review_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return

    query = " ".join(context.args)
    if not query:
        await update.message.reply_text("Please provide a book title! Example: /review Project Hail Mary")
        return

    status_msg = await update.message.reply_text("📖 Crafting your 8 bookish paper slides...")

    book_meta = await fetch_book_info(query)

    # Sample data payload passed into all templates
    review_data = {
        "title": book_meta["title"],
        "author": book_meta["author"],
        "cover_url": book_meta["cover_url"],
        "genre_tag": "Speculative Fiction",
        "synopsis": "A lone astronaut wakes up on a spaceship with total amnesia. He soon realizes he is humanity's last hope to save Earth from a mysterious star-eating micro-organism.",
        "vibe": "An absolute page-turner. Combines hard sci-fi problem solving with genuine humor and emotional depth.",
        "loved": ["Clever science breakdowns", "The duo's chemistry", "Fast-paced third act"],
        "meh": ["A bit exposition-heavy early on"],
        "words": [
            {"term": "Taumate", "definition": "A hypothetical technological singularity event."},
            {"term": "Astrophage", "definition": "A mysterious star-eating micro-organism."}
        ],
        "takeaways": "Cooperation across differences is humanity's greatest survival asset.",
        "quote": "Human beings have a remarkable ability to accept the abnormal and make it normal.",
        "rating": "4.8",
        "wrap_up": "Absolute page-turner from start to finish.",
        "best_read_when": "Late night with zero distractions and a cup of coffee."
    }

    slide_paths = await generate_review_slides(review_data)

    media_group = [InputMediaPhoto(open(path, "rb")) for path in slide_paths]
    await context.bot.send_media_group(chat_id=update.effective_chat.id, media=media_group)

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as zf:
        for path in slide_paths:
            zf.write(path, arcname=os.path.basename(path))
    zip_buffer.seek(0)

    await context.bot.send_document(
        chat_id=update.effective_chat.id,
        document=zip_buffer,
        filename="book_review_paper_slides.zip",
        caption="📦 Uncompressed sRGB slides ready for clean Instagram PC uploading!"
    )
    await status_msg.delete()

def main():
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("review", review_command))
    print("🤖 Bookish Review Bot is running...")
    app.run_polling()

if __name__ == "__main__":
    main()