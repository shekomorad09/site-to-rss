#!/usr/bin/env python3
"""Telegram bot for site-to-rss — GitHub-only edition.

No Azure, no channel: notifications go to Sherif's own DM with the bot.
Runs inside GitHub Actions (two workflows):
    bot-poll.yml   — every 5 min: getUpdates, handle commands.
    check-feeds.yml — twice daily 06:00 + 18:00 UTC (= 08:00 + 20:00 EET):
                      regenerate feeds, post NEW items to the DM.

Stdlib only — raw Telegram Bot API calls via urllib, no python-telegram-bot.

Usage:
    python3 bot.py --poll    # one getUpdates round (no long polling)
    python3 bot.py --check   # regenerate feeds + post new items

Env:
    TELEGRAM_BOT_TOKEN  — bot token (GitHub secret; never in code/logs)
    TELEGRAM_CHAT_ID    — DM chat id to notify (GitHub secret)
    ALLOWED_CHAT_IDS    — comma-separated chat ids allowed to command the
                          bot. If unset, the first /start self-registers
                          and later /start from others is ignored.

State files (in the repo, committed by the workflows):
    sources.json    — sources (edited by /add and /remove)
    templates.json  — post templates, {title} {date} {views} {description}
                      {link} {image}
    seen.json       — guids already posted (so nothing is sent twice)
    bot-state.json  — getUpdates offset + allowed chat ids + last runs
"""

import json
import os
import re
import sys
import time
import html as htmlmod
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from io import BytesIO

import generate_feed as gf

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PAGES_BASE = os.environ.get(
    "PAGES_BASE", "https://shekomorad09.github.io/site-to-rss")

CAPTION_LIMIT = 1024    # Telegram photo caption
MESSAGE_LIMIT = 4096    # Telegram text message

DEFAULT_TEMPLATE = ("📰 {title}\n📅 {date} 👁 {views}\n\n"
                    "{description}\n\n🔗 {link}")


# ------------------------------------------------------------------ json io
def load_json(name, default):
    path = os.path.join(BASE_DIR, name)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(name, data):
    path = os.path.join(BASE_DIR, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


# ------------------------------------------------------------------ Bot API
class BotAPI:
    """Minimal raw Telegram Bot API client (JSON POSTs only)."""

    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}"

    def call(self, method, params):
        data = json.dumps(params).encode("utf-8")
        req = Request(self.base + "/" + method, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except HTTPError as e:
            body = e.read().decode("utf-8", "ignore")[:500]
            raise RuntimeError(f"Telegram {method} HTTP {e.code}: {body}")
        except URLError as e:
            raise RuntimeError(f"Telegram {method} failed: {e}")

    def get_updates(self, offset):
        return self.call("getUpdates",
                         {"offset": offset, "timeout": 0})["result"]

    def send_message(self, chat_id, text):
        return self.call("sendMessage",
                         {"chat_id": chat_id, "text": text,
                          "disable_web_page_preview": True})

    def send_photo(self, chat_id, photo_url, caption):
        return self.call("sendPhoto",
                         {"chat_id": chat_id, "photo": photo_url,
                          "caption": caption})

    def send_photo_file(self, chat_id, photo_bytes, caption):
        """Upload a photo as a file (multipart) instead of by URL."""
        boundary = "----feedpulseboundary7d3f"
        head = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="chat_id"\r\n\r\n'
            f"{chat_id}\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="caption"\r\n\r\n'
            f"{caption}\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="photo"; filename="cover.jpg"\r\n'
            "Content-Type: image/jpeg\r\n\r\n"
        ).encode("utf-8")
        body = head + photo_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
        req = Request(self.base + "/sendPhoto", data=body, method="POST")
        req.add_header("Content-Type",
                       f"multipart/form-data; boundary={boundary}")
        try:
            with urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except HTTPError as e:
            detail = e.read().decode("utf-8", "ignore")[:500]
            raise RuntimeError(f"Telegram sendPhoto HTTP {e.code}: {detail}")
        except URLError as e:
            raise RuntimeError(f"Telegram sendPhoto failed: {e}")


# ------------------------------------------------------------- templates
def item_text(item, field):
    if field == "description":
        return gf.clean_text(item.get("desc") or item.get("short_desc") or "")
    if field == "image":
        return item.get("image") or item.get("icon") or ""
    return str(item.get(field, "") or "")


def render_template(tmpl, item):
    out = tmpl
    for field in ("title", "date", "views", "description", "link", "image"):
        out = out.replace("{" + field + "}", item_text(item, field))
    return out


def fit_text(tmpl, item, limit):
    """Render, shrinking {description} first, then a hard cut at limit."""
    text = render_template(tmpl, item)
    if len(text) <= limit:
        return text
    desc = item_text(item, "description")
    while len(text) > limit and len(desc) > 10:
        cut = min(len(desc) - 10, len(text) - limit + 3)
        desc = desc[:len(desc) - cut].rstrip() + "…"
        item2 = dict(item)
        item2["desc"] = desc
        item2["short_desc"] = desc
        text = render_template(tmpl, item2)
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    return text


def photo_bytes_for(url, max_side=1280):
    """Download an image and return Telegram-friendly JPEG bytes.

    Telegram could not fetch the CDN URL directly
    ("failed to get HTTP URL content"), so the bot downloads the image
    itself, re-encodes it as RGB JPEG and shrinks it to fit the message.
    Returns None when the download or conversion fails.
    """
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=30) as r:
            data = r.read()
    except Exception as e:
        print(f"  ! photo download failed ({e})")
        return None
    if len(data) > 10 * 1024 * 1024:
        print("  ! photo too large, skipping")
        return None
    try:
        from PIL import Image
    except ImportError:
        return data if data[:3] == b"\xff\xd8\xff" else None
    try:
        im = Image.open(BytesIO(data)).convert("RGB")
        if max(im.size) > max_side:
            im.thumbnail((max_side, max_side), Image.LANCZOS)
        out = BytesIO()
        im.save(out, "JPEG", quality=85)
        return out.getvalue()
    except Exception as e:
        print(f"  ! photo convert failed ({e})")
        return None


def send_with_photo(api, chat_id, img, caption):
    """Send a caption with its image: upload the file first (the bot
    downloads and re-encodes it), fall back to the image URL, then text."""
    if img:
        data = photo_bytes_for(img)
        if data:
            try:
                api.send_photo_file(chat_id, data, caption)
                return True
            except Exception as e:
                print(f"  ! sendPhoto upload failed ({e}), trying URL")
        try:
            api.send_photo(chat_id, img, caption)
            return True
        except Exception as e:
            print(f"  ! sendPhoto failed ({e}), falling back to text")
    api.send_message(chat_id, caption)
    return True


def post_item(api, chat_id, item, tmpl):
    """Photo + caption when there is a cover image, else a text message."""
    img = item_text(item, "image")
    caption = fit_text(tmpl, item, CAPTION_LIMIT if img else MESSAGE_LIMIT)
    return send_with_photo(api, chat_id, img, caption)


# ------------------------------------------------------- منع التكرار
def canonical_link(url):
    """Normalize a link for dedup: lowercase scheme+host, drop the
    fragment, drop a trailing slash. The query is kept — for comss it
    carries the article id (?id=16682). Returns '' for an empty URL."""
    url = (url or "").strip()
    if not url:
        return ""
    try:
        p = urlparse(url)
    except Exception:
        return url
    if not p.scheme or not p.netloc:
        return url.rstrip("/")
    out = f"{p.scheme.lower()}://{p.netloc.lower()}{p.path.rstrip('/') or '/'}"
    if p.query:
        out += f"?{p.query}"
    return out


def item_keys(item):
    """Every identifier an item is known by: its feed guid (if any) and
    its canonical link. An item counts as already-sent if ANY key is in
    seen — so a duplicate feed with different guids (miraxd's comss-N
    vs the comss page URLs) is still caught by its link, and a feed
    whose link changes is still caught by its guid."""
    keys = set()
    guid = (item.get("guid") or "").strip()
    if guid:
        keys.add(guid)
    link = canonical_link(item.get("link") or "")
    if link:
        keys.add(link)
    return keys


# ------------------------------------------------------------------- bot
def slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:40] or "source"


class Bot:
    def __init__(self, api, env=None):
        self.api = api
        self.env = env or os.environ
        self.sources = load_json("sources.json", {})
        self.templates = load_json("templates.json",
                                   {"default": DEFAULT_TEMPLATE})
        self.seen = load_json("seen.json", {"guids": [], "last_check": None})
        self.state = load_json("bot-state.json",
                               {"offset": 0, "allowed_chat_ids": [],
                                "last_check": None, "last_poll": None})

    # -- access ------------------------------------------------------
    def allowed_ids(self):
        env_ids = [c.strip() for c in
                   self.env.get("ALLOWED_CHAT_IDS", "").split(",") if c.strip()]
        if env_ids:
            return [int(c) for c in env_ids]
        return [int(c) for c in self.state.get("allowed_chat_ids", [])]

    def is_allowed(self, chat_id):
        return chat_id in self.allowed_ids()

    def save_state(self):
        save_json("bot-state.json", self.state)
        save_json("sources.json", self.sources)
        save_json("templates.json", self.templates)
        save_json("seen.json", self.seen)

    def reply(self, chat_id, text):
        self.api.send_message(chat_id, text)

    # -- commands ----------------------------------------------------
    def cmd_start(self, chat_id):
        if not self.allowed_ids():
            self.state.setdefault("allowed_chat_ids", []).append(chat_id)
            self.save_state()
            self.reply(chat_id,
                       "أهلاً 👋 أنا بوت site-to-rss.\n"
                       "سجّلت الشات ده كشات التحكم والإشعارات.\n"
                       "اكتب /help عشان تشوف الأوامر.")
        elif self.is_allowed(chat_id):
            self.reply(chat_id,
                       "أهلاً 👋 بوت site-to-rss شغال.\n"
                       "اكتب /help عشان تشوف الأوامر.")
        # غير مصرّح: تجاهل صامت.

    def cmd_help(self, chat_id):
        self.reply(chat_id,
                   "أوامر البوت:\n"
                   "/add <رابط القسم> [اسم] — إضافة موقع جديد + فحص "
                   "تلقائي وتجربة فورية لأول خبر\n"
                   "/check <رابط> — افحص موقع من غير ما تضيفه: عنده "
                   "فيد RSS مجاني ولا لأ، وهيتحوّل إزاي\n"
                   "/list — المواقع المسجلة\n"
                   "/remove <المفتاح> — مسح موقع\n"
                   "/template — عرض القالب الحالي\n"
                   "/template <نص جديد> — تغيير قالب البوست\n"
                   "  المتغيرات: {title} {date} {views} {description} "
                   "{link} {image}\n"
                   "/preview — معاينة آخر خبر بالقالب الحالي\n"
                   "/run — حدّث الفيدات دلوقتي وابعت الجديد\n"
                   "/status — حالة المصادر وآخر فحص\n"
                   "/help — القايمة دي\n\n"
                   "الفحص التلقائي مرتين في اليوم: 08:00 و 20:00 "
                   "بتوقيت القاهرة.")

    def cmd_list(self, chat_id):
        if not self.sources:
            self.reply(chat_id, "مفيش مصادر مسجلة لسه. جرّب /add <رابط>.")
            return
        lines = [f"المصادر ({len(self.sources)}):"]
        for key, src in sorted(self.sources.items()):
            lines.append(f"• {key} — {src.get('name', key)} "
                         f"({src.get('adapter', 'generic')})\n"
                         f"  {src.get('list_url', '')}\n"
                         f"  الفيد: {PAGES_BASE}/{key}.xml")
        self.reply(chat_id, "\n".join(lines))

    # -- فحص الرابط (مشترك بين /check و /add) -------------------------
    def check_url(self, url):
        """Fetch + detect, same logic fetch_items uses.
        Returns (items, how, feed_url); how in {"rss-feed",
        "rss-discovered", "generic-html"}. Raises on fetch failure."""
        html = gf.decode_html(gf.fetch(url))
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}/"
        if gf.looks_like_feed(html):
            return gf.parse_feed_xml(html, base), "rss-feed", url
        feed_url = gf.detect_feed_url(html, base)
        if feed_url:
            try:
                feed_html = gf.decode_html(gf.fetch(feed_url))
                found = gf.parse_feed_xml(feed_html, base)
                if found:
                    return found, "rss-discovered", feed_url
            except Exception:
                pass
        return gf.parse_generic_list(html, base), "generic-html", None

    def verdict_text(self, items, how, feed_url):
        """Arabic verdict for a check: free RSS found / generic HTML /
        custom adapter needed. Never claims an RSS feed exists unless
        detection actually found one."""
        if not items:
            return ("الموقع ده محتاج محوّل مخصوص.\n"
                    "جرّبت: فيد RSS معلن (مفيش) + قارئ HTML عام "
                    "(طلع 0 عناصر).\n"
                    "ابعت الرابط لدان وهو يكتبله محوّل قراءة.")
        first = items[0]["title"]
        if how in ("rss-feed", "rss-discovered"):
            return (f"الموقع ده عنده فيد RSS/Atom مجاني ✅\n"
                    f"رابط الفيد: {feed_url}\n"
                    f"لقيت {len(items)} عنصر — أولهم: {first}")
        return (f"مفيش فيد RSS معلن — هيتحوّل بقارئ HTML العام.\n"
                f"لقيت {len(items)} عنصر — أولهم: {first}")

    def send_trial(self, chat_id, item):
        """Instant trial: newest item through the normal post path
        (title + description + link + photo), labelled as a trial so
        the user can review whether it serves the requested part.
        The item is NOT marked seen — it is a preview, not a delivery."""
        item = dict(item)
        gf.enrich_generic(item)
        header = "تجربة فورية — دي عينة من اللي هيوصلك من المصدر ده:\n\n"
        img = item.get("image") or item.get("icon") or ""
        limit = CAPTION_LIMIT - len(header) if img else MESSAGE_LIMIT
        text = header + fit_text(self.templates["default"], item, limit)
        send_with_photo(self.api, chat_id, img, text)

    def cmd_check(self, chat_id, args):
        if not args:
            self.reply(chat_id, "الاستخدام: /check <رابط>")
            return
        url = args[0]
        if not url.startswith(("http://", "https://")):
            self.reply(chat_id, "الرابط لازم يبدأ بـ http:// أو https://")
            return
        try:
            items, how, feed_url = self.check_url(url)
        except Exception as e:
            self.reply(chat_id, f"مقدرتش أوصل للرابط: {e}")
            return
        self.reply(chat_id, self.verdict_text(items, how, feed_url))

    def cmd_add(self, chat_id, args):
        if not args:
            self.reply(chat_id, "الاستخدام: /add <رابط القسم> [اسم]")
            return
        url = args[0]
        name = " ".join(args[1:]) if len(args) > 1 else ""
        if not url.startswith(("http://", "https://")):
            self.reply(chat_id, "الرابط لازم يبدأ بـ http:// أو https://")
            return
        try:
            items, how, feed_url = self.check_url(url)
        except Exception as e:
            self.reply(chat_id, f"مقدرتش أوصل للرابط: {e}")
            return
        if not items:
            self.reply(chat_id, self.verdict_text(items, how, feed_url))
            return
        adapter = "rss" if how in ("rss-feed", "rss-discovered") \
            else "generic"
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}/"
        if how == "rss-discovered":
            url = feed_url
        key = slugify(name) or slugify(parsed.netloc + parsed.path)
        n = 2
        base_key = key
        while key in self.sources:
            key = f"{base_key}-{n}"
            n += 1
        title = name or parsed.netloc
        self.sources[key] = {
            "name": title,
            "channel_title": title,
            "channel_link": url,
            "channel_desc": title,
            "language": "en",
            "list_url": url,
            "base": base,
            "adapter": adapter,
            "template": "default",
        }
        self.save_state()
        self.reply(chat_id,
                   f"تمت الإضافة ✅\n"
                   f"المفتاح: {key}\n"
                   f"الطريقة: {how}\n"
                   f"لقيت {len(items)} عنصر — أولهم: {items[0]['title']}\n"
                   f"الفيد هيظهر بعد أول فحص: {PAGES_BASE}/{key}.xml\n"
                   f"أو شغّل /run دلوقتي.\n"
                   f"بعد التجربة الفورية هسجّل الأخبار الحالية كمقروءة — "
                   f"الفحص الجاي هيبعت الجديد بس.")
        self.reply(chat_id, self.verdict_text(items, how, feed_url))
        self.send_trial(chat_id, items[0])
        # Seed: سجّل عناصر المصدر الحالية (معرّفات + روابط) كمقروءة
        # بعد التجربة — الفحص الجاي يبعت الجديد بس، من غير فيضان
        # بالـ 15 خبر الحاليين ومن غير إعادة إرسال اللي اتبعت قبل كده
        # من مصدر تاني. الكتابة دي في نفس تشغيل الـ poll، فخطوة
        # Commit changes في الووركفلو بتحفظها في الريبو.
        seen_now = set(self.seen.get("guids", []))
        for it in items:
            seen_now.update(item_keys(it))
        self.seen["guids"] = sorted(seen_now)
        self.save_state()

    def cmd_remove(self, chat_id, args):
        if not args:
            self.reply(chat_id, "الاستخدام: /remove <المفتاح> — شوف /list")
            return
        key = args[0]
        if key not in self.sources:
            self.reply(chat_id, f"مفيش مصدر بالمفتاح {key}. شوف /list")
            return
        del self.sources[key]
        self.save_state()
        self.reply(chat_id,
                   f"تم المسح ✅ {key}\n"
                   "(ملف الـ XML القديم بيفضل في الريبو، بس مش هيتحدث.)")

    def cmd_template(self, chat_id, args):
        if not args:
            self.reply(chat_id,
                       "القالب الحالي:\n" + self.templates["default"])
            return
        new = " ".join(args)
        if "{title}" not in new or "{link}" not in new:
            self.reply(chat_id,
                       "القالب لازم يكون فيه {title} و {link} على الأقل.")
            return
        self.templates["default"] = new
        self.save_state()
        self.reply(chat_id, "تم تغيير القالب ✅\nجرّب /preview تشوف شكله.")

    def cmd_preview(self, chat_id):
        item = self._newest_item()
        if not item:
            self.reply(chat_id,
                       "مفيش عناصر لسه — شغّل /run الأول.")
            return
        header = "معاينة بالقالب الحالي:\n\n"
        img = item.get("image") or ""
        limit = CAPTION_LIMIT - len(header) if img else MESSAGE_LIMIT
        text = header + fit_text(self.templates["default"], item, limit)
        send_with_photo(self.api, chat_id, img, text)

    def _newest_item(self):
        import xml.etree.ElementTree as ET
        for key in sorted(self.sources):
            path = os.path.join(BASE_DIR, f"{key}.xml")
            if not os.path.exists(path):
                continue
            try:
                ch = ET.parse(path).getroot().find("channel")
            except ET.ParseError:
                continue
            items = ch.findall("item")
            if not items:
                continue
            it = items[0]
            desc_html = it.findtext("description") or ""
            m = re.search(r'<img src="([^"]+)"', desc_html)
            return {
                "title": it.findtext("title") or "",
                "link": it.findtext("link") or "",
                "date": (it.findtext("pubDate") or "")[:16],
                "views": "",
                "short_desc": gf.clean_text(desc_html),
                "desc": gf.clean_text(desc_html),
                "image": m.group(1) if m else "",
            }
        return None

    def cmd_run(self, chat_id):
        self.reply(chat_id, "بحدّث الفيدات دلوقتي…")
        posted = self.check_and_post()
        self.reply(chat_id,
                   f"خلص ✅ بعت {posted} بوست جديد." if posted
                   else "خلص ✅ مفيش جديد.")

    def cmd_status(self, chat_id):
        last = self.state.get("last_check") or "لسه مفيش فحص"
        now = datetime.now(timezone.utc)
        nxt = "06:00" if now.hour < 6 else ("18:00" if now.hour < 18
                                            else "06:00 غداً")
        self.reply(chat_id,
                   f"المصادر: {len(self.sources)} "
                   f"({', '.join(sorted(self.sources)) or '—'})\n"
                   f"آخر فحص: {last}\n"
                   f"الفحص الجاي: {nxt} UTC "
                   f"(08:00 / 20:00 بتوقيت القاهرة)\n"
                   f"بوستات مبعوتة قبل كده: "
                   f"{len(self.seen.get('guids', []))}")

    # -- update dispatch ---------------------------------------------
    def handle_message(self, chat_id, text):
        if not text or not text.startswith("/"):
            return
        parts = text.strip().split()
        cmd = parts[0].split("@")[0].lower()
        args = parts[1:]
        if cmd == "/start":
            self.cmd_start(chat_id)
            return
        if not self.is_allowed(chat_id):
            return  # صامت: أوامر من غير مصرّح بيها بتتجاهل
        if cmd == "/help":
            self.cmd_help(chat_id)
        elif cmd == "/list":
            self.cmd_list(chat_id)
        elif cmd == "/add":
            self.cmd_add(chat_id, args)
        elif cmd == "/check":
            self.cmd_check(chat_id, args)
        elif cmd == "/remove":
            self.cmd_remove(chat_id, args)
        elif cmd == "/template":
            self.cmd_template(chat_id, args)
        elif cmd == "/preview":
            self.cmd_preview(chat_id)
        elif cmd == "/run":
            self.cmd_run(chat_id)
        elif cmd == "/status":
            self.cmd_status(chat_id)
        else:
            self.reply(chat_id, "أمر مش معروف — اكتب /help.")

    # -- modes --------------------------------------------------------
    def poll(self):
        if self.api is None:
            print("TELEGRAM_BOT_TOKEN not set — poll skipped")
            return 0
        updates = self.api.get_updates(self.state.get("offset", 0))
        n = 0
        for upd in updates:
            self.state["offset"] = upd["update_id"] + 1
            msg = upd.get("message") or {}
            chat = msg.get("chat", {})
            self.handle_message(chat.get("id"), msg.get("text", ""))
            n += 1
        self.state["last_poll"] = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        self.save_state()
        print(f"poll: {n} updates handled, offset {self.state['offset']}")
        return n

    def check_and_post(self):
        """Regenerate all feeds, post items whose guid is not in seen.json.
        An item counts as already-sent if its guid OR its canonical link
        is in seen — so a second feed of the same content with different
        guids (miraxd's comss-N vs the comss page URLs) posts nothing.
        Returns the number of posted items. Never marks items seen unless
        they were actually delivered (or there is nowhere to send them to
        yet — then they stay unseen for the next run)."""
        sources = gf.load_sources()
        self.sources = sources
        targets = []
        env_chat = self.env.get("TELEGRAM_CHAT_ID", "").strip()
        if env_chat:
            targets.append(int(env_chat))
        for c in self.allowed_ids():
            if c not in targets:
                targets.append(c)
        can_post = self.api is not None and bool(targets)
        if self.api is None:
            print("TELEGRAM_BOT_TOKEN not set — feeds regenerate, "
                  "posting skipped")
        elif not targets:
            print("no target chat yet (no /start) — feeds regenerate, "
                  "posting skipped")
        posted = 0
        # seen يحوي معرّفات قديمة (روابط خام) وجديدة (معرّفات + روابط
        # موحّدة): قارن بالصيغتين عشان القديم يفضل يتطابق.
        seen_guids = set()
        for s in self.seen.get("guids", []):
            seen_guids.add(s)
            seen_guids.add(canonical_link(s))
        for key in sorted(sources):
            try:
                items = gf.build_feed(key, os.path.join(BASE_DIR, f"{key}.xml"),
                                      sources)
            except Exception as e:
                print(f"[{key}] build FAILED: {e}")
                continue
            if not items:
                continue
            tmpl_name = sources[key].get("template", "default")
            tmpl = self.templates.get(tmpl_name,
                                      self.templates.get("default",
                                                         DEFAULT_TEMPLATE))
            for it in items:
                keys = item_keys(it)
                if keys & seen_guids:
                    continue
                if not can_post:
                    continue
                try:
                    for chat_id in targets:
                        post_item(self.api, chat_id, it, tmpl)
                    seen_guids.update(keys)
                    posted += 1
                except Exception as e:
                    print(f"  ! post failed {it['link']}: {e}")
        self.seen["guids"] = sorted(seen_guids)
        self.seen["last_check"] = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        self.state["last_check"] = self.seen["last_check"]
        self.save_state()
        print(f"check: {posted} new items posted")
        return posted


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "--help"
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    api = BotAPI(token) if token else None
    bot = Bot(api)
    if mode == "--poll":
        bot.poll()
    elif mode == "--check":
        bot.check_and_post()
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
