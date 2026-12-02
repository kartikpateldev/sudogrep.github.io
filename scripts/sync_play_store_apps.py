#!/usr/bin/env python3
"""
Sync Play Store Apps
--------------------
Automatically fetches all published Android applications from Google Play Store for developer SudoGrep,
downloads exact high-resolution app icons, feature graphics (1024x500), and screenshot previews,
and updates data/apps.json.
"""

import os
import sys
import re
import json
import urllib.request
from io import BytesIO
from PIL import Image
from google_play_scraper import app as fetch_app_details

DEV_PAGE_ORDER = [
    "in.sudogrep.ghosttrap",
    "in.sudogrep.savi",
    "com.sudogrep.vapefree.vape_free",
    "com.sudogrep.citizenprep",
    "in.sudogrep.kb_snap",
    "in.sudogrep.zip_connect_free",
    "in.sudogrep.zip_connect",
    "com.billreminder.bill_reminder",
    "dev.kartikpatel.fileforge",
    "com.kp.kartik.aarti"
]

SLUG_MAPPING = {
    "in.sudogrep.ghosttrap": "ghost-trap",
    "in.sudogrep.savi": "savi",
    "com.sudogrep.vapefree.vape_free": "vape-quit",
    "com.sudogrep.citizenprep": "citizenprep",
    "in.sudogrep.kb_snap": "kb-snap",
    "in.sudogrep.zip_connect_free": "zip-connect-plus",
    "in.sudogrep.zip_connect": "zip-connect",
    "com.billreminder.bill_reminder": "billbuddy",
    "dev.kartikpatel.fileforge": "file-forge",
    "com.kp.kartik.aarti": "aarti-sangrah"
}

PRESERVED_APP_CONFIGS = {
    "citizenprep": {
        "features": [
            "Civics and history practice questions",
            "Topic-by-topic practice & full timed mock tests",
            "Instant scoring and detailed answer explanations",
            "Learning progress and mistake review tracking",
            "100% offline practice access",
            "Instant guest mode with no required account setup"
        ]
    },
    "savi": {
        "features": [
            "Period & menstrual cycle tracking with cycle phases",
            "Estimated fertile window and ovulation tracking",
            "Daily symptom, mood, energy, and sleep logging",
            "Optional TTC fertility indicators (LH, BBT, cervical mucus)",
            "Clear visual cycle calendar and timeline",
            "Privacy-first design with secure guest or Google sign-in"
        ]
    },
    "vape-quit": {
        "features": [
            "Real-time smoke & vape free sobriety counter",
            "Health recovery milestone timelines",
            "Money saved calculator & wishlist rewards",
            "Craving management & distraction tools",
            "Detailed craving logs & trigger analytics",
            "100% private with local storage and cloud backup"
        ]
    },
    "kb-snap": {
        "features": [
            "Compress photos to specific target KB sizes",
            "Batch photo resizing and image scaling",
            "Aspect ratio cropping for signature and passport photos",
            "100% offline-first processing for absolute privacy",
            "No server uploads, ads, or tracking",
            "Clean, modern user interface"
        ]
    },
    "file-forge": {
        "features": [
            "Universal image, video, and audio conversion",
            "EXIF/GPS metadata viewer and editor",
            "Document compression and PDF utilities",
            "On-device OCR text extraction",
            "Offline translation and transliteration tools",
            "Quick QR code scanner and generator"
        ]
    },
    "billbuddy": {
        "features": [
            "Unified tracking of EMIs, bills, and subscriptions",
            "Smart upcoming reminders and notifications",
            "Visual calendar interface for due dates",
            "Borrow/Lend records tracker",
            "SMS payment parsing engine",
            "CSV and PDF data export"
        ]
    },
    "zip-connect": {
        "features": [
            "Hundreds of challenging node puzzles",
            "Interactive levels with escalating difficulty",
            "Minimalist visual design with smooth transitions",
            "100% offline gameplay support",
            "No intrusive tracking or ads",
            "Quick level reset and help options"
        ]
    },
    "zip-connect-plus": {
        "features": [
            "Hundreds of challenging node puzzles",
            "Interactive levels with escalating difficulty",
            "Minimalist visual design with smooth transitions",
            "100% offline gameplay support",
            "No intrusive tracking or ads"
        ]
    },
    "aarti-sangrah": {
        "features": [
            "Comprehensive local prayer list",
            "Devotional lyrics categorized logically",
            "Adjustable font sizing and reading modes",
            "Full offline access without internet",
            "Minimalistic user interface",
            "Zero tracking or permissions"
        ]
    },
    "ghost-trap": {
        "features": [
            "Territory claiming gameplay",
            "Strategic ghost avoidance",
            "World landmark discovery",
            "Progressive difficulty",
            "Speeder, Frost and Freeze power-ups",
            "Offline play",
            "Cloud save",
            "Reward system",
            "Optional in-app purchases"
        ]
    }
}


SCREENSHOT_MAX_WIDTH = 480  # cards render at 220px wide; 480px covers 2x displays


def download_and_save_image(url, save_path, size=None, max_width=None, quality=95):
    if not url:
        return False
    try:
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)'})
        with urllib.request.urlopen(req, timeout=25) as response:
            img_data = response.read()
        img = Image.open(BytesIO(img_data))
        if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
            img = img.convert('RGBA')
        else:
            img = img.convert('RGB')
        if size:
            img = img.resize(size, Image.Resampling.LANCZOS)
        elif max_width and img.width > max_width:
            new_height = round(img.height * max_width / img.width)
            img = img.resize((max_width, new_height), Image.Resampling.LANCZOS)
        img.save(save_path, 'WEBP', quality=quality, optimize=True)
        return True
    except Exception as e:
        print(f"  Warning: Failed to download image from {url}: {e}", file=sys.stderr)
        return False


def get_dev_package_ids(developer_id):
    url = f"https://play.google.com/store/apps/dev?id={developer_id}&hl=en_IN"
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)'})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            html = resp.read().decode('utf-8')
        raw_ids = re.findall(r'/store/apps/details\?id=([a-zA-Z0-9_\.]+)', html)
        ordered_ids = []
        for pid in raw_ids:
            if pid not in ordered_ids:
                ordered_ids.append(pid)
        return ordered_ids
    except Exception as e:
        print(f"Error fetching developer page for ID {developer_id}: {e}", file=sys.stderr)
        return []


def sync_play_store(dev_id="7135905913091619860", apps_json_path="data/apps.json"):
    print(f"Syncing apps from Google Play Store (Developer ID: {dev_id})...")

    # Load existing apps.json to preserve any existing custom metadata if needed
    existing_apps_dict = {}
    if os.path.exists(apps_json_path):
        try:
            with open(apps_json_path, 'r', encoding='utf-8') as f:
                existing_list = json.load(f)
                for item in existing_list:
                    existing_apps_dict[item.get("package_name")] = item
                    existing_apps_dict[item.get("slug")] = item
        except Exception as e:
            print(f"Note: Could not parse existing {apps_json_path}: {e}")

    dev_fetched_ids = get_dev_package_ids(dev_id)
    # Merge with DEV_PAGE_ORDER and SLUG_MAPPING keys while keeping order
    all_package_ids = []
    for pid in dev_fetched_ids:
        if pid in SLUG_MAPPING and pid not in all_package_ids:
            all_package_ids.append(pid)
    for pid in DEV_PAGE_ORDER:
        if pid not in all_package_ids:
            all_package_ids.append(pid)
    for pid in SLUG_MAPPING.keys():
        if pid not in all_package_ids:
            all_package_ids.append(pid)

    synced_apps = []

    for pkg_id in all_package_ids:
        print(f"\nFetching Play Store details for package: {pkg_id}")
        try:
            detail = fetch_app_details(pkg_id, lang='en', country='in')
        except Exception as e:
            print(f"  Warning: country=in failed ({e}), falling back to country=us...", file=sys.stderr)
            try:
                detail = fetch_app_details(pkg_id, lang='en', country='us')
            except Exception as e2:
                print(f"  Error fetching Play Store details for {pkg_id}: {e2}", file=sys.stderr)
                if pkg_id in existing_apps_dict:
                    synced_apps.append(existing_apps_dict[pkg_id])
                continue

        slug = SLUG_MAPPING.get(pkg_id)
        if not slug:
            raw_title = detail.get('title', pkg_id)
            slug = re.sub(r'[^a-z0-9]+', '-', raw_title.lower()).strip('-')

        print(f"  Mapped slug: '{slug}' | Title: '{detail.get('title')}'")

        app_dir = os.path.join("assets", "apps", slug)
        os.makedirs(app_dir, exist_ok=True)

        # Download App Icon (exact 512x512)
        icon_url = detail.get("icon")
        icon_path = os.path.join(app_dir, "icon.webp")
        if icon_url:
            print(f"  Downloading app icon (512x512)...")
            icon_download_url = icon_url + "=s0" if "=s" not in icon_url else icon_url
            if not download_and_save_image(icon_download_url, icon_path, size=(512, 512)):
                download_and_save_image(icon_url, icon_path, size=(512, 512))

        # Download Feature Graphic / Header Image (exact 1024x500 Play Store feature graphic)
        feature_url = detail.get("headerImage")
        feature_path = os.path.join(app_dir, "feature_graphic.webp")
        has_feature_graphic = False
        if feature_url:
            print(f"  Downloading exact 1024x500 feature graphic...")
            fg_download_url = feature_url + "=s0" if "=s" not in feature_url else feature_url
            has_feature_graphic = download_and_save_image(fg_download_url, feature_path, size=(1024, 500))
            if not has_feature_graphic:
                has_feature_graphic = download_and_save_image(feature_url + "=w1024-h500-rw", feature_path)
            if not has_feature_graphic:
                has_feature_graphic = download_and_save_image(feature_url, feature_path, size=(1024, 500))

        # Download Screenshots (up to 6)
        screenshots_urls = detail.get("screenshots", [])
        saved_screenshots = []
        screenshots_dir = os.path.join(app_dir, "screenshots")
        os.makedirs(screenshots_dir, exist_ok=True)
        for idx, shot_url in enumerate(screenshots_urls[:6]):
            shot_path = os.path.join(screenshots_dir, f"screen_{idx + 1}.webp")
            print(f"  Downloading screenshot {idx + 1}/{min(len(screenshots_urls), 6)}...")
            shot_download_url = shot_url + "=s0" if "=s" not in shot_url else shot_url
            if download_and_save_image(shot_download_url, shot_path, max_width=SCREENSHOT_MAX_WIDTH, quality=82):
                saved_screenshots.append(f"assets/apps/{slug}/screenshots/screen_{idx + 1}.webp")
            elif download_and_save_image(shot_url, shot_path, max_width=SCREENSHOT_MAX_WIDTH, quality=82):
                saved_screenshots.append(f"assets/apps/{slug}/screenshots/screen_{idx + 1}.webp")

        # Determine features
        features = []
        if slug in PRESERVED_APP_CONFIGS and "features" in PRESERVED_APP_CONFIGS[slug]:
            features = PRESERVED_APP_CONFIGS[slug]["features"]
        elif detail.get("description"):
            raw_desc = detail.get("description", "")
            bullets = re.findall(r'[\u2022\*\-]\s*(.*)', raw_desc)
            if bullets:
                features = [b.strip() for b in bullets[:6] if len(b.strip()) > 3]

        if not features:
            features = [
                "Official Google Play Store release",
                "High performance & lightweight Android optimization",
                "Designed with privacy & security first",
                "Regular updates and continuous support"
            ]

        play_store_url = detail.get("url") or f"https://play.google.com/store/apps/details?id={pkg_id}&hl=en_IN"
        if "hl=en" not in play_store_url:
            play_store_url += "&hl=en_IN"

        app_entry = {
            "name": detail.get("title"),
            "slug": slug,
            "package_name": pkg_id,
            "play_store_url": play_store_url,
            "icon": f"assets/apps/{slug}/icon.webp",
            "feature_graphic": f"assets/apps/{slug}/feature_graphic.webp" if has_feature_graphic else "",
            "short_description": detail.get("summary") or detail.get("title"),
            "description": detail.get("description") or detail.get("summary"),
            "features": features,
            "screenshots": saved_screenshots,
            "score": detail.get("score"),
            "installs": detail.get("installs"),
            "developer": detail.get("developer", "SudoGrep"),
            "status": "Live"
        }

        synced_apps.append(app_entry)

    # Save to data/apps.json
    with open(apps_json_path, 'w', encoding='utf-8') as f:
        json.dump(synced_apps, f, indent=2, ensure_ascii=False)

    print(f"\n✅ Successfully synced {len(synced_apps)} apps to {apps_json_path}")
    return synced_apps


if __name__ == "__main__":
    dev_id = "7135905913091619860"
    config_path = os.path.join("data", "config.json")
    if os.path.exists(config_path):
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                cfg = json.load(f)
                dev_id = cfg.get("PLAY_STORE_DEV_ID", dev_id)
        except Exception:
            pass

    sync_play_store(dev_id=dev_id)
