from playwright.sync_api import sync_playwright
import time, os, json

AUTH_FILE = "auth.json"

def scrape_subscriptions(n_videos=50):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)

        # ✅ Load saved login session
        if os.path.exists(AUTH_FILE):
            context = browser.new_context(storage_state=AUTH_FILE)
        else:
            context = browser.new_context()
            page = context.new_page()
            page.goto("https://www.youtube.com")
            input("Please log in manually, then press Enter...")
            context.storage_state(path=AUTH_FILE)
            print("✅ Login saved to auth.json")

        page = context.new_page()
        print("Opening Subscriptions page...")
        page.goto("https://www.youtube.com/feed/subscriptions?flow=2", wait_until="domcontentloaded")
        page.wait_for_selector("ytd-rich-item-renderer", timeout=45000)

        print("Feed loaded, scrolling...")
        last_count = 0
        scroll_pause = 2

        while True:
            page.evaluate("window.scrollBy(0, document.documentElement.scrollHeight)")
            time.sleep(scroll_pause)
            cards = page.query_selector_all("ytd-rich-item-renderer")
            print(f"Found {len(cards)} cards so far...")
            if len(cards) == last_count:
                print("No more new cards loaded. Stopping scroll.")
                break
            last_count = len(cards)

        videos, live_streams = [], []
        seen = set()

        for card in page.query_selector_all("ytd-rich-item-renderer"):
            try:
                # 🎯 Video link
                link_el = card.query_selector("a.yt-lockup-view-model__content-image, a.yt-lockup-metadata-view-model__title")
                if not link_el:
                    continue
                href = link_el.get_attribute("href") or ""
                if not href.startswith("/watch"):
                    continue
                url = "https://www.youtube.com" + href
                if url in seen:
                    continue
                seen.add(url)

                # 🎬 Title
                title_el = card.query_selector(".yt-lockup-metadata-view-model__title span, .yt-lockup-metadata-view-model__title")
                title = title_el.inner_text().strip() if title_el else "Unknown"

                # ⏱ Duration
                duration_el = card.query_selector_all(".yt-badge-shape__text")
                duration = duration_el[-1].inner_text().strip() if duration_el else "Unknown"

                # 📺 Channel
                channel_el = card.query_selector('.yt-content-metadata-view-model__metadata-row a[href*="/@"]')
                channel = channel_el.inner_text().strip() if channel_el else "Unknown"
                channel_url = channel_el.get_attribute("href") if channel_el else ""
                if channel_url.startswith("/"):
                    channel_url = "https://www.youtube.com" + channel_url

                # 👀 Views + Uploaded
                meta_rows = card.query_selector_all('.yt-content-metadata-view-model__metadata-row span[role="text"]')
                views = meta_rows[0].inner_text().strip() if len(meta_rows) > 0 else "Unknown"
                uploaded = meta_rows[1].inner_text().strip() if len(meta_rows) > 1 else "Unknown"

                # 🔴 LIVE check
                is_live = bool(card.query_selector(".yt-spec-avatar-shape__live-badge"))

                # Description extraction (JSON-LD preferred, fallback to visible snippet)
                description = ""
                try:
                    desc_json_el = card.query_selector("script[type='application/ld+json']")
                    metadata_json = {}
                    if desc_json_el:
                        metadata_json = json.loads(desc_json_el.inner_text())
                        description = (metadata_json.get("description") or "").strip()
                except Exception:
                    description = ""
                if not description:
                    for dsel in [
                        "#description-text",
                        "yt-formatted-string#description-text",
                        "#description",
                        "yt-formatted-string#description",
                        "yt-attributed-string",
                        "yt-formatted-string.metadata-snippet",
                        ".yt-lockup-metadata-view-model__description",
                    ]:
                        try:
                            el = card.query_selector(dsel)
                            if el:
                                txt = (el.inner_text() or "").strip()
                                txt = " ".join(txt.split())
                                if txt:
                                    description = txt
                                    break
                        except Exception:
                            continue

                video_data = {
                    "title": title,
                    "url": url,
                    "channel": channel,
                    "channel_url": channel_url,
                    "views": views,
                    "uploaded": uploaded,
                    "duration": duration,
                    "description": description,
                }

                if is_live:
                    live_streams.append(video_data)
                else:
                    videos.append(video_data)

                if len(videos) + len(live_streams) >= n_videos:
                    break

            except Exception:
                continue

        browser.close()
        print(f"\nFetched {len(videos)} normal videos and {len(live_streams)} live streams.\n")
        return videos, live_streams

if __name__ == "__main__":
    videos, live_streams = scrape_subscriptions(50)

    print("=== Normal Videos ===")
    for i, v in enumerate(videos, 1):
        print(f"{i}. {v['title']} | {v['url']} | {v['channel']} | {v['channel_url']} | {v['views']} | {v['uploaded']} | {v['duration']}")

    print("\n=== Live Streams ===")
    for i, v in enumerate(live_streams, 1):
        print(f"{i}. {v['title']} | {v['url']} | {v['channel']} | {v['channel_url']} | {v['views']} | {v['uploaded']} | {v['duration']}")