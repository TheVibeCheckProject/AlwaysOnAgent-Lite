"""Headless Playwright script to capture and annotate Google Cloud OAuth walkthrough steps."""
import time
from pathlib import Path
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

OUTPUT_DIR = Path("static/img/walkthrough/google")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def highlight_box(image_path: Path, box: tuple, label: str = "Click here", color=(66, 133, 244)):
    """Draw a vibrant glowing highlight box and label tag on the screenshot."""
    im = Image.open(image_path).convert("RGBA")
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    x1, y1, x2, y2 = [int(v) for v in box]
    pad = 4
    x1 -= pad
    y1 -= pad
    x2 += pad
    y2 += pad

    # Draw glowing border
    for offset in range(3, 0, -1):
        alpha = int(140 / offset)
        draw.rectangle((x1 - offset, y1 - offset, x2 + offset, y2 + offset), outline=(*color, alpha), width=2)
    draw.rectangle((x1, y1, x2, y2), outline=(*color, 255), width=3)

    # Draw label badge
    badge_w = len(label) * 8 + 20
    badge_h = 24
    bx1 = max(4, x1)
    if y1 - badge_h - 6 > 0:
        by1 = y1 - badge_h - 6
    else:
        by1 = y2 + 6

    draw.rounded_rectangle((bx1, by1, bx1 + badge_w, by1 + badge_h), radius=4, fill=(*color, 245))
    draw.text((bx1 + 8, by1 + 5), label, fill=(255, 255, 255, 255))

    out = Image.alpha_composite(im, overlay).convert("RGB")
    out.save(image_path, "PNG")


def capture_google_walkthrough():
    print("Starting headless Google Cloud walkthrough capture with Playwright (channel=msedge)...")
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        # Step 1: Create a Project & Enable APIs
        print("Capturing Step 1: Create Project & Enable APIs...")
        step1_path = OUTPUT_DIR / "google_step1_enable_apis.png"
        try:
            page.goto("https://developers.google.com/workspace/guides/create-project", wait_until="networkidle", timeout=30000)
        except Exception:
            page.goto("https://developers.google.com/workspace/guides/create-project", wait_until="load", timeout=30000)
        time.sleep(2)

        btn_loc = page.locator("text=Go to Create a Project").first
        if btn_loc.count() > 0:
            btn_loc.scroll_into_view_if_needed()
            time.sleep(1)
            page.screenshot(path=str(step1_path))
            b = btn_loc.bounding_box()
            if b:
                highlight_box(step1_path, (b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]),
                              label="1. Click 'Go to Create a Project' & Enable Gmail + Calendar APIs", color=(66, 133, 244))
        else:
            page.screenshot(path=str(step1_path))
            highlight_box(step1_path, (330, 260, 750, 310), label="1. Create Cloud Project & Enable APIs", color=(66, 133, 244))

        # Step 2: Configure OAuth Consent Screen & Scopes
        print("Capturing Step 2: Configure OAuth Consent Screen & Scopes...")
        step2_path = OUTPUT_DIR / "google_step2_oauth_consent.png"
        try:
            page.goto("https://developers.google.com/workspace/guides/configure-oauth-consent", wait_until="networkidle", timeout=30000)
        except Exception:
            page.goto("https://developers.google.com/workspace/guides/configure-oauth-consent", wait_until="load", timeout=30000)
        time.sleep(2)
        page.screenshot(path=str(step2_path))

        consent_loc = page.locator("h1").first
        if consent_loc.count() > 0:
            b = consent_loc.bounding_box()
            if b:
                highlight_box(step2_path, (b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]),
                              label="2. Set External & Add Read-Only Scopes (gmail.readonly & calendar.readonly)", color=(234, 67, 53))
        else:
            highlight_box(step2_path, (330, 230, 800, 310), label="2. Set External & Add Read-Only Scopes", color=(234, 67, 53))

        # Step 3: Create Desktop Credentials
        print("Capturing Step 3: Create Desktop App Credentials...")
        step3_path = OUTPUT_DIR / "google_step3_desktop_client.png"
        try:
            page.goto("https://developers.google.com/workspace/guides/create-credentials", wait_until="networkidle", timeout=30000)
        except Exception:
            page.goto("https://developers.google.com/workspace/guides/create-credentials", wait_until="load", timeout=30000)
        time.sleep(2)

        try:
            page.locator("text=Desktop app").first.scroll_into_view_if_needed()
            time.sleep(1)
        except Exception:
            pass

        page.screenshot(path=str(step3_path))
        desktop_loc = page.locator("text=Desktop app").first
        if desktop_loc.count() > 0:
            b = desktop_loc.bounding_box()
            if b:
                highlight_box(step3_path, (b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]),
                              label="3. Application Type: Select 'Desktop app'", color=(52, 168, 83))

        # Step 4: Python quickstart guide showing Download JSON & Token storage
        print("Capturing Step 4: Download JSON credentials...")
        step4_path = OUTPUT_DIR / "google_step4_download_json.png"
        try:
            page.goto("https://developers.google.com/gmail/api/quickstart/python", wait_until="networkidle", timeout=30000)
        except Exception:
            page.goto("https://developers.google.com/gmail/api/quickstart/python", wait_until="load", timeout=30000)
        time.sleep(2)

        try:
            page.evaluate("window.scrollBy(0, 500)")
            time.sleep(1)
        except Exception:
            pass

        page.screenshot(path=str(step4_path))
        highlight_box(step4_path, (330, 200, 850, 260), label="4. Download Client Secret JSON & Plug into AlwaysOnAgent Lite", color=(251, 188, 5))

        browser.close()
        print("All Google Cloud walkthrough screenshots captured successfully!")


if __name__ == "__main__":
    capture_google_walkthrough()
