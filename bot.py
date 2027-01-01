#!/usr/bin/env python3
"""Telegram bot for site-to-rss — GitHub-only edition.

No Azure, no channel: notifications go to Sherif's own DM with the bot.
Runs inside GitHub Actions (two workflows):
    bot-poll.yml   — every 5 min: getUpdates, handle commands.
    check-feeds.yml — three times daily 06:00 + 08:30 + 18:00 UTC
                      (= 08:00 + 10:30 + 20:00 EET):
                      regenerate feeds, post all current items to the DM.

Stdlib only — raw Telegram Bot API calls via urllib, no python-telegram-bot.

Usage:
    python3 bot.py --poll    # one getUpdates round (no long polling)
    python3 bot.py --check   # regenerate feeds + post all current items
    python3 bot.py --poll-loop  # long-poll loop (chained 6h runs,
                             # 9 Dec 2026: invoked ONLY by the dormant
                             # bot-poll-loop.yml workflow — workflow_
                             # dispatch only, no schedule — never
                             # alongside another poller on the same token)
                             # optional bound: --max-minutes 330

Env:
    TELEGRAM_BOT_TOKEN  — bot token (GitHub secret; never in code/logs)
    TELEGRAM_API_BASE_URL — trial ONLY: override the Telegram API base
                          (default https://api.telegram.org) to point
                          the loop at a local stub server; unset in
                          production
    TELEGRAM_CHAT_ID    — DM chat id to notify (GitHub secret)
    BOT_STATE_FILE      — --poll-loop ONLY: local offset-state file on
                          the host (default bot-state.local.json, never
                          git-tracked). --poll/--check always use the
                          repo bot-state.json and never read this.
    ALLOWED_CHAT_IDS    — comma-separated chat ids allowed to command the
                          bot. If unset, the first /start self-registers
                          and later /start from others is ignored.

State files (in the repo, committed by the workflows):
    sources.json    — sources (edited by /add and /remove)
    templates.json  — post templates, {title} {date} {views} {description}
                      {link} {image}
    seen.json       — guids already posted (record only: every check
                      posts all current items again),
                      + seen_at timestamps + per-target deliveries
                      + last_check / last_check_attempt
    bot-state.json  — getUpdates offset + allowed chat ids + last runs
                      + pending button-flow input (per chat)
                      + failed_updates dead-letter list + pending_cleared
                      (Actions --poll/--check ONLY; the loop never
                      writes this file directly — the chained workflow
                      syncs the local file into it, see BOT_STATE_FILE)
    bot-state.local.json — same shape, on the host only (gitignored):
                      the --poll-loop offset state. Never committed.
    adapter-requests.json — custom-adapter requests from the 🔧 button
                      (url + photo file_id + comment); Dan builds them.
"""

import json
import os
import re
import signal
import sys
import threading
import time
import html as htmlmod
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from io import BytesIO

import generate_feed as gf

# generate_feed.FeedFetchError is added by the generate_feed half of
# this fix round (raised when the list fetch itself fails); resolve it
# tolerantly so a build failure is still recorded as a source failure
# if that half hasn't landed yet in this copy.
FeedFetchError = getattr(gf, "FeedFetchError", Exception)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PAGES_BASE = os.environ.get(
    "PAGES_BASE", "https://shekomorad09.github.io/site-to-rss")

CAPTION_LIMIT = 1024    # Telegram photo caption
MESSAGE_LIMIT = 4096    # Telegram text message
PACE_SECONDS = 1.0      # pause between items in check_and_post

DEFAULT_TEMPLATE = ("📰 {title}\n📅 {date} 👁 {views}\n\n"
                    "{description}\n\n🔗 {link}")


# ------------------------------------------------------- القايمة (أزرار)
def _btn(text, data):
    return {"text": text, "callback_data": data}


MAIN_MENU = {"inline_keyboard": [
    [_btn("➕ إضافة موقع", "menu:add"),
     _btn("🔍 فحص موقع", "menu:check")],
    [_btn("🔧 محول مخصوص", "menu:adapter")],
    [_btn("📋 مصادري", "menu:list"),
     _btn("👁 معاينة", "menu:preview")],
    [_btn("📊 الحالة", "menu:status"),
     _btn("🗑 حذف مصدر", "menu:remove")],
    [_btn("❓ مساعدة", "menu:help")],
]}

CANCEL_KEYBOARD = {"inline_keyboard": [
    [_btn("❌ إلغاء", "menu:cancel")],
]}

# زرار الاختيارات الدائم (ReplyKeyboardMarkup): بيظهر تحت شريط الكتابة
# وبيفضل ثابت مرة واحدة يتبعت — مش لازم يتبعت مع كل رسالة.
CHOICES_KB = {"keyboard": [[{"text": "📋 الاختيارات"}]],
              "resize_keyboard": True, "is_persistent": True}
CHOICES_TEXT = "📋 الاختيارات"

MENU_TEXT = "القايمة الرئيسية — اختار 👇"


# ------------------------------------------------- Phase B: long polling
# Long-poll loop settings (Claude arbitration, 9 Dec 2026, point 3).
# The loop is invoked ONLY by .github/workflows/bot-poll-loop.yml, which
# is DORMANT (workflow_dispatch only, no schedule) until cutover —
# bot-poll.yml still runs one-shot --poll, and --poll/--check behaviour
# is unchanged.
POLL_LOOP_TIMEOUT = 30           # getUpdates long-poll timeout (seconds)
# Socket timeout for getUpdates MUST exceed the hold: Telegram holds an
# empty long-poll the full POLL_LOOP_TIMEOUT seconds, then returns [];
# a client timeout <= the hold fires first, so every empty round fails
# (Dec 2026 heartbeat defect). Derived from the hold actually passed,
# not a second magic number — raising the hold raises the client
# timeout with it.
POLL_CLIENT_TIMEOUT_MARGIN = 10


def getupdates_http_timeout(hold):
    """Client socket timeout for a getUpdates call with this hold.

    hold 30 -> 40, hold 0 (one-shot --poll) -> 30, hold 50 -> 60.
    """
    return max(30, hold + POLL_CLIENT_TIMEOUT_MARGIN)


POLL_LOOP_ERROR_SLEEP_SECONDS = 30  # pause after a failed fetch round


def load_json_path(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json_path(path, data):
    """Atomic write: temp file in the same directory, then os.replace —
    a crash mid-write can never leave a half-written state file behind
    (the 8 Dec 2026 incident was a torn bot-state.json)."""
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


# Where the long-poll loop keeps its offset state. The loop must never
# write the git-tracked bot-state.json, so it uses a local file on the
# host instead: BOT_STATE_FILE when set, else bot-state.local.json
# next to bot.py (gitignored, never committed).
DEFAULT_LOOP_STATE_FILENAME = "bot-state.local.json"


def resolve_loop_state_file(env=None):
    env = os.environ if env is None else env
    override = (env or {}).get("BOT_STATE_FILE") or ""
    if override.strip():
        return override.strip()
    return os.path.join(BASE_DIR, DEFAULT_LOOP_STATE_FILENAME)


# ------------------------------------------------------------------ json io
def load_json(name, default):
    return load_json_path(os.path.join(BASE_DIR, name), default)


def save_json(name, data):
    save_json_path(os.path.join(BASE_DIR, name), data)


# ------------------------------------------------------------------ Bot API
class BotAPI:
    """Minimal raw Telegram Bot API client (JSON POSTs only)."""

    def __init__(self, token):
        # Trial override (chaining, 9 Dec 2026): TELEGRAM_API_BASE_URL
        # points the client at a local stub instead of api.telegram.org,
        # so the chained-loop trial never touches the real Telegram API.
        # Unset = production behaviour, byte-identical.
        api_base = os.environ.get("TELEGRAM_API_BASE_URL", "").strip()
        if api_base:
            self.base = f"{api_base.rstrip('/')}/bot{token}"
        else:
            self.base = f"https://api.telegram.org/bot{token}"

    def call(self, method, params, http_timeout=30):
        data = json.dumps(params).encode("utf-8")
        req = Request(self.base + "/" + method, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        for attempt in (1, 2, 3):
            try:
                with urlopen(req, timeout=http_timeout) as r:
                    resp = json.loads(r.read())
            except HTTPError as e:
                body = e.read().decode("utf-8", "ignore")[:500]
                if e.code == 429 and attempt < 3:
                    # Telegram flood control: honour retry_after.
                    retry_after = 5
                    try:
                        retry_after = (json.loads(body).get("parameters")
                                       or {}).get("retry_after") or 5
                    except Exception:
                        pass
                    time.sleep(retry_after + 1)
                    continue
                raise RuntimeError(
                    f"Telegram {method} HTTP {e.code}: {body}")
            except URLError as e:
                raise RuntimeError(f"Telegram {method} failed: {e}")
            if not resp.get("ok", True):
                # HTTP 200 with ok:false — Telegram refused the call
                # (bad chat id, blocked bot, ...): never silently
                # treat it as delivered.
                desc = resp.get("description", "unknown error")
                if resp.get("error_code") == 429 and attempt < 3:
                    retry_after = ((resp.get("parameters") or {})
                                   .get("retry_after") or 5)
                    time.sleep(retry_after + 1)
                    continue
                raise RuntimeError(f"Telegram {method} failed: {desc}")
            return resp
        raise RuntimeError(f"Telegram {method} failed after 3 attempts")

    def get_updates(self, offset, timeout=0):
        return self.call("getUpdates",
                         {"offset": offset, "timeout": timeout},
                         http_timeout=getupdates_http_timeout(timeout)
                         )["result"]

    def send_message(self, chat_id, text, reply_markup=None):
        params = {"chat_id": chat_id, "text": text,
                  "disable_web_page_preview": True}
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        return self.call("sendMessage", params)

    def answer_callback_query(self, callback_query_id, text=None):
        params = {"callback_query_id": callback_query_id}
        if text:
            params["text"] = text
        return self.call("answerCallbackQuery", params)

    def send_photo(self, chat_id, photo_url, caption, reply_markup=None):
        params = {"chat_id": chat_id, "photo": photo_url,
                  "caption": caption}
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        return self.call("sendPhoto", params)

    def send_photo_file(self, chat_id, photo_bytes, caption,
                        reply_markup=None):
        """Upload a photo as a file (multipart) instead of by URL."""
        boundary = "----feedpulseboundary7d3f"
        markup_part = ""
        if reply_markup is not None:
            markup_part = (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; '
                'name="reply_markup"\r\n\r\n'
                f"{json.dumps(reply_markup, ensure_ascii=False)}\r\n")
        head = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="chat_id"\r\n\r\n'
            f"{chat_id}\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="caption"\r\n\r\n'
            f"{caption}\r\n"
            f"{markup_part}"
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
    The CDN sometimes resets the connection mid-download, so retry a
    few times before giving up. Returns None when the download or
    conversion fails.
    """
    data = None
    for attempt in (1, 2, 3):
        try:
            req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urlopen(req, timeout=30) as r:
                length = r.headers.get("Content-Length")
                try:
                    size = int(length) if length else None
                except ValueError:
                    # Malformed header: length unknown, read anyway —
                    # the 10MB post-read check below still applies.
                    # (A ValueError here used to burn all 3 attempts.)
                    size = None
                if size is not None and size > 10 * 1024 * 1024:
                    print("  ! photo too large, skipping")
                    return None
                data = r.read()
            break
        except Exception as e:
            print(f"  ! photo download failed (attempt {attempt}/3): {e}")
            if attempt == 3:
                return None
            time.sleep(1 + attempt)
    if data is None or len(data) > 10 * 1024 * 1024:
        if data is not None:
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


def send_with_photo(api, chat_id, img, caption, reply_markup=None):
    """Send a caption with its image: upload the file first (the bot
    downloads and re-encodes it), fall back to the image URL, then text.
    Returns a status string: "photo" (file upload), "url_photo" (URL
    send), "text" (item has no image — plain text is the normal path),
    or "text_fallback" (item HAS an image but both photo routes failed).
    If even the text send raises, it propagates: that is a total
    failure, not a fallback.
    reply_markup is attached only when given: None means exactly the
    old behaviour — no reply_markup is sent anywhere, so the
    check-feeds posting path (which never passes one) is unchanged."""
    kw = {} if reply_markup is None else {"reply_markup": reply_markup}
    if not img:
        api.send_message(chat_id, caption, **kw)
        return "text"
    data = photo_bytes_for(img)
    if data:
        try:
            api.send_photo_file(chat_id, data, caption, **kw)
            return "photo"
        except Exception as e:
            print(f"  ! sendPhoto upload failed ({e}), trying URL")
    try:
        api.send_photo(chat_id, img, caption, **kw)
        return "url_photo"
    except Exception as e:
        print(f"  !!! sendPhoto failed ({e}), falling back to text")
    api.send_message(chat_id, caption, **kw)
    return "text_fallback"


def post_item(api, chat_id, item, tmpl):
    """Photo + caption when there is a cover image, else a text message.
    Returns send_with_photo's status string ("photo" / "url_photo" /
    "text_fallback")."""
    img = item_text(item, "image")
    caption = fit_text(tmpl, item, CAPTION_LIMIT if img else MESSAGE_LIMIT)
    return send_with_photo(api, chat_id, img, caption)


# ------------------------------------------------------- منع التكرار
# Tracking params stripped by canonical_link (matched case-insensitively
# on the key). Everything else in the query is kept verbatim, in its
# original order — it can carry the article id (?id=16682 on comss).
TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term",
                   "utm_content", "fbclid"}


def canonical_link(url):
    """Normalize a link for item identity (recording): lowercase
    scheme+host, drop the fragment, drop a trailing slash from the
    path, and strip known tracking params (utm_*, fbclid). Nothing
    else is touched: the remaining query params keep their original
    order, the path keeps its case, and http/https stay distinct
    (no scheme merging). Returns '' for an empty URL."""
    url = (url or "").strip()
    if not url:
        return ""
    try:
        p = urlparse(url)
    except Exception:
        return url
    if not p.scheme or not p.netloc:
        return url.rstrip("/")
    query = "&".join(
        part for part in p.query.split("&")
        if part.split("=", 1)[0].lower() not in TRACKING_PARAMS)
    out = f"{p.scheme.lower()}://{p.netloc.lower()}{p.path.rstrip('/') or '/'}"
    if query:
        out += f"?{query}"
    return out


def item_keys(item):
    """Every identifier an item is known by: its feed guid (if any) and
    its canonical link. Both keys are recorded in seen when the item
    is posted — so a duplicate feed with different guids (miraxd's
    comss-N vs the comss page URLs) is still recorded under the same
    link, and a feed whose link changes is still recorded under its
    guid. Record only: seen is never consulted to skip an item."""
    keys = set()
    guid = (item.get("guid") or "").strip()
    if guid:
        keys.add(guid)
    link = canonical_link(item.get("link") or "")
    if link:
        keys.add(link)
    return keys


def delivery_id(item):
    """Stable id for one delivery attempt (seen.json "deliveries"):
    the canonical link when the item has one, else its guid."""
    link = canonical_link(item.get("link") or "")
    if link:
        return link
    return (item.get("guid") or "").strip()


# مواعيد الفحص المجدولة (UTC) — 06:00 و 08:30 و 18:00
# = 08:00 و 10:30 و 20:00 بتوقيت القاهرة. لازم تفضل متطابقة مع
# check-feeds.yml ونوافذ الإرسال في bot-poll.yml.
CHECK_TIMES_UTC = ((6, 0), (8, 30), (18, 0))


def next_check_utc(now):
    """Next scheduled check after `now` ("HH:MM" UTC, or "HH:MM غداً"
    after the last check of the day)."""
    for h, m in CHECK_TIMES_UTC:
        if (now.hour, now.minute) < (h, m):
            return f"{h:02d}:{m:02d}"
    h, m = CHECK_TIMES_UTC[0]
    return f"{h:02d}:{m:02d} غداً"


# ------------------------------------------------------------------- bot
def slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:40] or "source"


class Bot:
    def __init__(self, api, env=None, state_file=None):
        self.api = api
        self.env = env or os.environ
        self.sources = load_json("sources.json", {})
        self.templates = load_json("templates.json",
                                   {"default": DEFAULT_TEMPLATE})
        self.seen = load_json("seen.json", {"guids": [], "last_check": None})
        # seen.json v2: missing keys default to {} / None.
        self.seen.setdefault("seen_at", {})
        self.seen.setdefault("deliveries", {})
        # Phase B: state backend. state_file=None (default) = the repo
        # bot-state.json, exactly as before — the Actions --poll/--check
        # modes always use this. Only --poll-loop passes a state_file
        # (env BOT_STATE_FILE or bot-state.local.json), so the loop
        # never writes the git-tracked bot-state.json.
        self.state_file = state_file
        self.state = load_json_path(
            self._state_path(),
            {"offset": 0, "allowed_chat_ids": [],
             "last_check": None, "last_poll": None})
        self.requests = load_json("adapter-requests.json", [])
        self.check_failures = []  # source keys whose build failed (9e)
        # + "telegram-token" / "telegram-target" / "telegram" (M1):
        # delivery/config failures that must also fail the check.
        self.poll_failures = 0    # updates that raised in poll() (10)

    # -- access ------------------------------------------------------
    def allowed_ids(self):
        ids = []
        for c in self.env.get("ALLOWED_CHAT_IDS", "").split(","):
            c = c.strip()
            if not c:
                continue
            try:
                ids.append(int(c))
            except ValueError:
                print("  ! ignoring bad ALLOWED_CHAT_IDS entry (value withheld from public log)")
        if ids:
            return ids
        out = []
        for c in self.state.get("allowed_chat_ids", []):
            try:
                out.append(int(c))
            except (TypeError, ValueError):
                print("  ! ignoring bad allowed_chat_id in state (value withheld from public log)")
        return out

    def is_allowed(self, chat_id):
        return chat_id in self.allowed_ids()

    def _state_path(self):
        if self.state_file is not None:
            return self.state_file
        return os.path.join(BASE_DIR, "bot-state.json")

    def save_state(self):
        save_json_path(self._state_path(), self.state)
        save_json("sources.json", self.sources)
        save_json("templates.json", self.templates)
        save_json("seen.json", self.seen)
        save_json("adapter-requests.json", self.requests)

    def reply(self, chat_id, text, reply_markup=None):
        self.api.send_message(chat_id, text, reply_markup=reply_markup)

    # -- pending input (حالات انتظار من الأزرار) ----------------------
    def _pending(self, chat_id):
        return self.state.get("pending", {}).get(str(chat_id))

    def _set_pending(self, chat_id, kind, extra=None):
        pend = self.state.setdefault("pending", {})
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        entry = {"kind": kind, "at": now}
        if kind == "adapter":
            entry["request_id"] = f"req-{chat_id}-{now}"
            entry["url"] = ""
            entry["photo_file_id"] = ""
            entry["caption"] = ""
        if extra:
            entry.update(extra)
        pend[str(chat_id)] = entry
        self.save_state()

    def _clear_pending(self, chat_id):
        pend = self.state.get("pending", {})
        if str(chat_id) in pend:
            del pend[str(chat_id)]
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            self.state.setdefault("pending_cleared", {})[str(chat_id)] = now
            self.save_state()

    # -- commands ----------------------------------------------------
    def cmd_start(self, chat_id):
        # رسالة واحدة بتشيل reply_markup واحد بس: زرار الاختيارات الدائم
        # (ReplyKeyboardMarkup) بيتبعت في رسالة لوحده قبل رسالة القايمة،
        # عشان قايمة الأزرار (MAIN_MENU) تفضل زي ما هي.
        if not self.allowed_ids():
            self.state.setdefault("allowed_chat_ids", []).append(chat_id)
            self.save_state()
            self.reply(chat_id,
                       "أهلاً 👋 أنا بوت site-to-rss.\n"
                       "سجّلت الشات ده كشات التحكم والإشعارات.\n"
                       "اختار من القايمة 👇",
                       reply_markup=CHOICES_KB)
            self.reply(chat_id, MENU_TEXT, reply_markup=MAIN_MENU)
        elif self.is_allowed(chat_id):
            self.reply(chat_id,
                       "دوس 📋 الاختيارات في أي وقت عشان تفتح القايمة 👇",
                       reply_markup=CHOICES_KB)
            self.reply(chat_id, MENU_TEXT, reply_markup=MAIN_MENU)
        # غير مصرّح: تجاهل صامت.

    def cmd_menu(self, chat_id):
        self.reply(chat_id, MENU_TEXT, reply_markup=MAIN_MENU)

    def cmd_help(self, chat_id):
        self.reply(chat_id,
                   "أوامر البوت (أو استخدم الأزرار من /menu):\n"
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
                   "/run — حدّث الفيدات دلوقتي وابعت كل العناصر الحالية\n"
                   "/status — حالة المصادر وآخر فحص\n"
                   "/menu — قايمة الأزرار\n"
                   "/cancel — إلغاء أي خطوة انتظار (زي إرسال رابط)\n"
                   "/help — القايمة دي\n\n"
                   "الأزرار:\n"
                   "➕ إضافة موقع — بيطلب اللينك وبعدها يضيفه ويبعت "
                   "النتيجة والتجربة الفورية\n"
                   "🔍 فحص موقع — بيطلب اللينك ويقولك عنده RSS ولا لأ\n"
                   "🔧 محول مخصوص — للمواقع العنيدة: ابعت اللينك + "
                   "صورة الجزء + تعليق، والطلب بيتسجل ودان بيبني "
                   "المحول (البوت نفسه مش بيبني المحولات)\n"
                   "📋 مصادري — كل المصادر المسجلة\n"
                   "👁 معاينة — أحدث خبر بالصورة\n"
                   "📊 الحالة — حالة البوت والمصادر\n"
                   "🗑 حذف مصدر — اختار مصدر من الأزرار ويتمسح\n\n"
                   "الفحص التلقائي 3 مرات في اليوم: 08:00 و 10:30 و 20:00 "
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
        (a) A registered source with a custom adapter whose list_url
        matches the requested URL by host+path wins: its adapter knows
        the page's card, the generic reader does not (e.g. /check on
        giveawayoftheday.com must report the daily card, not the 5 nav
        links). (b) Else the adapter URL patterns (comss list.php,
        giveaway home) match with no registered source needed. (c) Else
        the RSS / generic path. Returns (items, how, feed_url,
        adapter_id); how in {"rss-feed", "rss-discovered",
        "generic-html", "custom-adapter"} and adapter_id is None
        except "comss"/"giveaway". feed_url is always the REQUESTED
        url for custom-adapter matches — never the matched source's
        list_url. Raises on fetch failure."""
        parsed = urlparse(url)
        netloc = parsed.netloc.lower()
        path = parsed.path.rstrip("/")
        for key, src in self.sources.items():
            adapter = src.get("adapter")
            if adapter not in ("comss", "giveaway"):
                continue
            try:
                sp = urlparse(src.get("list_url", ""))
            except Exception:
                continue
            if (sp.netloc.lower() == netloc
                    and sp.path.rstrip("/") == path):
                items, how = gf.fetch_items(key, src)
                return items, "custom-adapter", url, adapter
        if netloc in ("comss.ru", "www.comss.ru") and path == "/list.php":
            adapter_id = "comss"
        elif netloc == "www.giveawayoftheday.com" and path in ("/", ""):
            adapter_id = "giveaway"
        else:
            adapter_id = None
        if adapter_id:
            temp_src = {"list_url": url,
                        "base": f"{parsed.scheme}://{parsed.netloc}/",
                        "adapter": adapter_id}
            items, how = gf.fetch_items("__temp__", temp_src)
            return items, "custom-adapter", url, adapter_id
        html = gf.decode_html(gf.fetch(url))
        base = f"{parsed.scheme}://{parsed.netloc}/"
        if gf.looks_like_feed(html):
            return gf.parse_feed_xml(html, base), "rss-feed", url, None
        feed_url = gf.detect_feed_url(html, base)
        if feed_url:
            try:
                feed_html = gf.decode_html(gf.fetch(feed_url))
                found = gf.parse_feed_xml(feed_html, base)
                if found:
                    return found, "rss-discovered", feed_url, None
            except Exception:
                pass
        return gf.parse_generic_list(html, base), "generic-html", None, None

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
        if how == "custom-adapter":
            return (f"الموقع ده متسجّل عندي بمحوّل مخصوص ✅\n"
                    f"لقيت {len(items)} عنصر — أولهم: {first}")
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
        limit = CAPTION_LIMIT if img else MESSAGE_LIMIT
        body_limit = max(limit - len(header), 0)
        text = header + fit_text(self.templates["default"], item,
                                 body_limit)
        if len(text) > limit:
            text = text[:limit - 1] + "…"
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
            items, how, feed_url, adapter_id = self.check_url(url)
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
            items, how, feed_url, adapter_id = self.check_url(url)
        except Exception as e:
            self.reply(chat_id, f"مقدرتش أوصل للرابط: {e}")
            return
        if not items:
            self.reply(chat_id, self.verdict_text(items, how, feed_url))
            return
        adapter = "rss" if how in ("rss-feed", "rss-discovered") \
            else (adapter_id if adapter_id else "generic")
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
        # Seed FIRST, before the trial: the source's current items
        # (keys + seen_at) count as read now, for the record only —
        # seen no longer gates the next check (every check posts all
        # current items since 8 Dec 2026). Seeding before the trial
        # still matters: a trial failure used to leave the source
        # unseeded, and the record is what /status counts and what
        # the weekly maintenance prunes.
        # The write happens in this same poll run, so the workflow's
        # Commit changes step saves it in the repo.
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        seen_now = set(self.seen.get("guids", []))
        seen_at = self.seen.setdefault("seen_at", {})
        for it in items:
            for k in item_keys(it):
                seen_now.add(k)
                seen_at[k] = now
        self.seen["guids"] = sorted(seen_now)
        self.save_state()
        self.reply(chat_id,
                   f"تمت الإضافة ✅\n"
                   f"المفتاح: {key}\n"
                   f"الطريقة: {how}\n"
                   f"لقيت {len(items)} عنصر — أولهم: {items[0]['title']}\n"
                   f"الفيد هيظهر بعد أول فحص: {PAGES_BASE}/{key}.xml\n"
                   f"أو شغّل /run دلوقتي.\n"
                   f"سجّلت الأخبار الحالية كمقروءة ✅ — "
                   f"الفحص الجاي هيبعت كل العناصر الحالية من جديد.")
        self.reply(chat_id, self.verdict_text(items, how, feed_url))
        try:
            self.send_trial(chat_id, items[0])
        except Exception as e:
            # Trial failure must not undo the registration (it stands,
            # seeded) — just say so and move on.
            print(f"  ! trial send failed for {key}: {e}")
            self.reply(chat_id,
                       "تمت الإضافة، لكن تعذّر إرسال رسالة التجربة.")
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
        limit = CAPTION_LIMIT if img else MESSAGE_LIMIT
        body_limit = max(limit - len(header), 0)
        text = header + fit_text(self.templates["default"], item,
                                 body_limit)
        if len(text) > limit:
            text = text[:limit - 1] + "…"
        send_with_photo(self.api, chat_id, img, text,
                        reply_markup=CHOICES_KB)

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
            if ch is None:
                # XML بلا <channel> (ملف فاضي/بايظ): مش ParseError،
                # بس مفيش عناصر — جرّب المصدر اللي بعده.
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
                   f"خلص ✅ بعت {posted} بوست." if posted
                   else "خلص ✅ مفيش عناصر حالياً.")

    def cmd_status(self, chat_id):
        last = self.state.get("last_check") or "لسه مفيش فحص"
        last_attempt = (self.state.get("last_check_attempt")
                        or self.seen.get("last_check_attempt"))
        now = datetime.now(timezone.utc)
        nxt = next_check_utc(now)
        # عدّ عناصر فريدة مش روابط خام: نفس الخبر بصيغتين (بشرطة مائلة
        # أخيرة ومن غيرها) كان بيتعدّ مرتين في الـ guids.
        seen_unique = len({canonical_link(g)
                           for g in self.seen.get("guids", [])})
        lines = [
            f"المصادر: {len(self.sources)} "
            f"({', '.join(sorted(self.sources)) or '—'})\n"
            f"آخر فحص: {last}\n"
            f"الفحص الجاي: {nxt} UTC "
            f"(08:00 / 10:30 / 20:00 بتوقيت القاهرة)\n"
            f"بوستات مبعوتة قبل كده: {seen_unique}",
        ]
        if last_attempt and last_attempt != self.state.get("last_check"):
            lines.append(f"آخر محاولة فحص: {last_attempt}")
        failed = self.state.get("failed_updates") or []
        if failed:
            lines.append(f"تحديثات فاشلة مسجلة: {len(failed)}")
        self.reply(chat_id, "\n".join(lines))

    # -- pending input + adapter requests ---------------------------
    @staticmethod
    def _looks_like_url(text):
        return (text or "").startswith(("http://", "https://"))

    def _upsert_adapter_request(self, chat_id, pend):
        """Upsert the draft adapter request (by request_id) into
        adapter-requests.json. Status: collecting until url + photo
        are both present, then complete."""
        req_id = pend.get("request_id", "")
        rec = None
        for r in self.requests:
            if r.get("id") == req_id:
                rec = r
                break
        if rec is None:
            rec = {"id": req_id, "chat_id": chat_id,
                   "created_at": pend.get("at", ""), "status": "collecting",
                   "url": "", "photo_file_id": "", "caption": ""}
            self.requests.append(rec)
        rec["url"] = pend.get("url", "")
        rec["photo_file_id"] = pend.get("photo_file_id", "")
        rec["caption"] = pend.get("caption", "")
        rec["status"] = ("complete" if rec["url"] and rec["photo_file_id"]
                         else "collecting")
        self.save_state()
        return rec

    def _adapter_status_text(self, rec):
        url = rec.get("url") or "—"
        photo = "موجودة ✅" if rec.get("photo_file_id") else "لسه ناقصة"
        cap = rec.get("caption") or "—"
        lines = [
            "تم تسجيل طلب المحول المخصوص ✅",
            f"الموقع: {url}",
            f"الصورة: {photo}",
            f"التعليق: {cap}",
        ]
        if rec.get("status") == "complete":
            lines.append(
                "الطلب كامل — البوت نفسه مش بيبني المحولات، "
                "دان هيبني المحول المخصوص وهيبلّغك لما يخلص.")
        else:
            lines.append("ابعت اللي ناقص (لينك / صورة الجزء / تعليق) "
                         "عشان الطلب يكمل — أو /cancel للإلغاء.")
        return "\n".join(lines)

    def _consume_pending_text(self, chat_id, text):
        pend = self._pending(chat_id)
        if not pend:
            return
        kind = pend.get("kind")
        if kind == "add":
            parts = text.strip().split()
            if not parts or not self._looks_like_url(parts[0]):
                self.reply(chat_id,
                           "الرابط لازم يبدأ بـ http:// أو https://\n"
                           "ابعت اللينك تاني، أو /cancel للإلغاء.")
                return
            self._clear_pending(chat_id)
            self.cmd_add(chat_id, parts)
        elif kind == "check":
            tokens = text.strip().split()
            if not tokens or not self._looks_like_url(tokens[0]):
                self.reply(chat_id,
                           "الرابط لازم يبدأ بـ http:// أو https://\n"
                           "ابعت اللينك تاني، أو /cancel للإلغاء.")
                return
            self._clear_pending(chat_id)
            self.cmd_check(chat_id, [tokens[0]])
        elif kind == "adapter":
            tokens = text.strip().split()
            if tokens and self._looks_like_url(tokens[0]):
                pend["url"] = tokens[0]
                rest = " ".join(tokens[1:]).strip()
                if rest:
                    pend["caption"] = ((pend.get("caption") + " " + rest)
                                       .strip() if pend.get("caption")
                                       else rest)
            elif text.strip():
                pend["caption"] = ((pend.get("caption") + " " +
                                    text.strip()).strip()
                                   if pend.get("caption") else text.strip())
            self.save_state()
            rec = self._upsert_adapter_request(chat_id, pend)
            self.reply(chat_id, self._adapter_status_text(rec))
            if rec["status"] == "complete":
                self._clear_pending(chat_id)

    def handle_photo(self, chat_id, msg):
        """Photo update — only meaningful while an adapter request is
        pending (the 🔧 button flow). Anything else is ignored."""
        if not chat_id or not self.is_allowed(chat_id):
            return
        pend = self._pending(chat_id)
        if not pend or pend.get("kind") != "adapter":
            return
        photos = msg.get("photo") or []
        if not photos:
            return
        biggest = photos[-1]
        pend["photo_file_id"] = biggest.get("file_id", "")
        caption = (msg.get("caption") or "").strip()
        if caption:
            tokens = caption.split()
            if self._looks_like_url(tokens[0]) and not pend.get("url"):
                pend["url"] = tokens[0]
            else:
                pend["caption"] = ((pend.get("caption") + " " + caption)
                                   .strip() if pend.get("caption") else caption)
        self.save_state()
        rec = self._upsert_adapter_request(chat_id, pend)
        self.reply(chat_id, self._adapter_status_text(rec))
        if rec["status"] == "complete":
            self._clear_pending(chat_id)

    def handle_callback(self, cb):
        """Route a callback_query update: answer it (clears the
        spinner), then run the matching action. Unknown data is
        answered and ignored — never crashes the poll."""
        cb_id = cb.get("id", "")
        data = cb.get("data", "")
        msg = cb.get("message") or {}
        chat_id = ((msg.get("chat") or {}).get("id")
                   or (cb.get("from") or {}).get("id"))
        try:
            self.api.answer_callback_query(cb_id)
        except Exception as e:
            print(f"  ! answerCallbackQuery failed ({e})")
        if not chat_id or not self.is_allowed(chat_id):
            return
        if data == "menu:add":
            self._set_pending(chat_id, "add")
            self.reply(chat_id,
                       "ابعت لينك الموقع اللي عايز تضيفه.\n"
                       "(أو /cancel للإلغاء)",
                       reply_markup=CANCEL_KEYBOARD)
        elif data == "menu:check":
            self._set_pending(chat_id, "check")
            self.reply(chat_id,
                       "ابعت لينك الموقع اللي عايز تفحصه.\n"
                       "(أو /cancel للإلغاء)",
                       reply_markup=CANCEL_KEYBOARD)
        elif data == "menu:adapter":
            self._set_pending(chat_id, "adapter")
            self.reply(chat_id,
                       "اطلب محول مخصوص للمواقع العنيدة.\n"
                       "ابعت:\n"
                       "1) لينك الموقع\n"
                       "2) صورة الجزء اللي عايزله فيد\n"
                       "3) تعليق توضح فيه الجزء المطلوب\n"
                       "البوت نفسه مش بيبني المحولات — دان هيبني "
                       "المحول المخصوص وهيبلّغك لما يخلص.\n"
                       "(أو /cancel للإلغاء)",
                       reply_markup=CANCEL_KEYBOARD)
        elif data == "menu:list":
            self.cmd_list(chat_id)
        elif data == "menu:preview":
            self.cmd_preview(chat_id)
        elif data == "menu:status":
            self.cmd_status(chat_id)
        elif data == "menu:help":
            self.cmd_help(chat_id)
        elif data == "menu:main":
            self.cmd_menu(chat_id)
        elif data == "menu:cancel":
            self._clear_pending(chat_id)
            self.reply(chat_id, "اتلغى ✅")
        elif data == "menu:remove":
            if not self.sources:
                self.reply(chat_id, "مفيش مصادر مسجلة لسه.")
                return
            kb = {"inline_keyboard": [
                [_btn(src.get("name", key), f"remove:{key}")]
                for key, src in sorted(self.sources.items())]}
            kb["inline_keyboard"].append(
                [_btn("⬅️ رجوع للقايمة", "menu:main")])
            self.reply(chat_id, "اختار المصدر اللي عايز تمسحه:",
                       reply_markup=kb)
        elif data.startswith("remove:"):
            self.cmd_remove(chat_id, [data[len("remove:"):]])
        else:
            self.reply(chat_id, "زر غير معروف — اكتب /menu.")

    # -- update dispatch ---------------------------------------------
    def handle_message(self, chat_id, text):
        if not text:
            return
        if not text.startswith("/"):
            # زرار الاختيارات الدائم: بيفتح نفس قايمة /menu.
            if text.strip() == CHOICES_TEXT and self.is_allowed(chat_id):
                self._clear_pending(chat_id)
                self.cmd_menu(chat_id)
                return
            # نص عادي: استهلكه كإدخال منتظر لو فيه حالة انتظار
            # (لينك بعد زرار ➕/🔍، أو لينك/تعليق بعد زرار 🔧).
            if self.is_allowed(chat_id) and self._pending(chat_id):
                self._consume_pending_text(chat_id, text)
            return
        parts = text.strip().split()
        cmd = parts[0].split("@")[0].lower()
        args = parts[1:]
        if cmd == "/start":
            self.cmd_start(chat_id)
            return
        if not self.is_allowed(chat_id):
            return  # صامت: أوامر من غير مصرّح بيها بتتجاهل
        if cmd == "/cancel":
            self._clear_pending(chat_id)
            self.reply(chat_id, "اتلغى ✅")
            return
        # أي أمر تاني بيلغي حالة الانتظار
        self._clear_pending(chat_id)
        if cmd == "/help":
            self.cmd_help(chat_id)
        elif cmd == "/menu":
            self.cmd_menu(chat_id)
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

    # -- update dispatch ---------------------------------------------
    @staticmethod
    def _update_kind(upd):
        # Log-only classification for the per-poll fetch line: which
        # top-level update type Telegram delivered.
        if "callback_query" in upd:
            return "callback_query"
        if "message" in upd:
            return "message"
        return "other"

    # -- modes --------------------------------------------------------
    def _log_gaps(self, offset, updates):
        # Gap detector: if the first fetched id is past the offset we
        # sent, the ids in between were assigned to something this poll
        # never saw. They are "unaccounted" — never "lost": this code
        # cannot know whether another consumer acked them or Telegram
        # never delivered them. get_updates sends no allowed_updates
        # filter, so no update type is excluded on our side.
        ids = [u.get("update_id") for u in updates
               if u.get("update_id") is not None]
        if ids and min(ids) > offset:
            first = min(ids)
            gap = first - offset
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            run_id = os.environ.get("GITHUB_RUN_ID") or "local"
            print(f"poll: GAP — {gap} unaccounted ids: offset={offset} "
                  f"fetched={ids} first_fetched={first} "
                  f"missing={offset}..{first - 1} run_id={run_id} "
                  f"allowed_updates=none")
            gaps = self.state.setdefault("update_gaps", [])
            gaps.insert(0, {"missing": [offset, first - 1], "gap": gap,
                            "first_fetched": first, "at": now,
                            "run_id": run_id, "allowed_updates": None})
            del gaps[20:]
            self.save_state()

    def _handle_update(self, upd):
        """Handle one fetched update, then advance + persist the offset
        past it. Returns 1 if the update was counted, 0 if it had no
        update_id and was skipped. A dispatch failure dead-letters the
        update (failed_updates) instead of head-of-line-blocking the
        queue — shared verbatim by poll() and poll_loop()."""
        update_id = upd.get("update_id")
        if update_id is None:
            print("  !!! update without update_id, skipping")
            return 0
        try:
            if "callback_query" in upd:
                self.handle_callback(upd["callback_query"])
            else:
                msg = upd.get("message") or {}
                chat = msg.get("chat", {})
                chat_id = chat.get("id")
                if "photo" in msg:
                    self.handle_photo(chat_id, msg)
                else:
                    self.handle_message(chat_id, msg.get("text", ""))
        except Exception as e:
            # Dead-letter, DELIBERATE: a poison update must never
            # head-of-line-block the whole poll queue — the user's
            # commands would pile up behind it and the bot would
            # look dead. So the offset advances past the bad
            # update, and the failure stays visible here in the
            # logs and in bot-state.json "failed_updates" instead
            # of silently vanishing or stalling everything.
            self.poll_failures += 1
            now = datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ")
            print(f"  !!! update {update_id} FAILED "
                  f"(dead-lettered): {e}")
            failed = self.state.setdefault("failed_updates", [])
            failed.insert(0, {"update_id": update_id, "at": now,
                              "error": str(e)[:200]})
            del failed[20:]
            self.state["offset"] = update_id + 1
            self.save_state()
            return 1
        self.state["offset"] = update_id + 1
        self.save_state()
        return 1

    def poll(self):
        if self.api is None:
            print("TELEGRAM_BOT_TOKEN not set — poll skipped")
            return 0
        self.poll_failures = 0
        offset = self.state.get("offset", 0)
        updates = self.api.get_updates(offset)
        # One line per poll: the offset sent + every fetched update's
        # id/type, so "empty queue" vs "ignored update" is a log read.
        fetched = ", ".join(
            f"{u.get('update_id')}={self._update_kind(u)}"
            for u in updates)
        print(f"poll: getUpdates offset={offset} fetched {len(updates)}"
              + (f": {fetched}" if fetched else ": (none)"))
        self._log_gaps(offset, updates)
        n = 0
        for upd in updates:
            n += self._handle_update(upd)
        self.state["last_poll"] = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        self.save_state()
        print(f"poll: {n} updates handled, offset {self.state['offset']}"
              + (f", {self.poll_failures} failed (dead-lettered)"
                 if self.poll_failures else ""))
        return n

    def poll_loop(self, max_rounds=None, max_minutes=None):
        """Long-poll loop (Phase B, chained 6h runs since 9 Dec 2026).

        Loops getUpdates(timeout=30), handles each update, then
        persists the offset — the latency fix from Claude's 9 Dec 2026
        arbitration (point 3). Invoked ONLY by the dormant
        bot-poll-loop.yml workflow (workflow_dispatch, no schedule);
        bot-poll.yml still runs one-shot --poll.

        max_rounds caps the loop for tests (None = run forever).
        max_minutes caps wall-clock time (None = no bound): the chained
        workflow passes 330 so the loop exits on its own well before
        the 360-minute job timeout, leaving time for the final state
        sync + chain dispatch. max_minutes=0 stops before the first
        round. A failed fetch round is logged and retried after
        POLL_LOOP_ERROR_SLEEP_SECONDS instead of killing the loop.
        SIGTERM/SIGINT set a stop flag (main thread only): the loop
        finishes the current round — one long-poll of at most 40 s —
        and exits cleanly; the offset is already persisted after every
        handled update, so nothing is lost. Ctrl-C ends it cleanly the
        same way when no handler could be installed. Returns the
        number of updates handled.
        """
        if self.api is None:
            print("TELEGRAM_BOT_TOKEN not set — poll loop skipped")
            return 0
        self.poll_failures = 0
        total = 0
        rounds = 0
        started = time.monotonic()
        stop = {"flag": False}

        def _request_stop(signum, frame):
            print(f"poll-loop: signal {signum} received, stopping "
                  f"after the current round")
            stop["flag"] = True

        # Install the trap only in the main thread (signal.signal
        # raises ValueError elsewhere); previous handlers are restored
        # in the finally below.
        prev_handlers = {}
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGTERM, signal.SIGINT):
                try:
                    prev_handlers[sig] = signal.signal(sig, _request_stop)
                except (ValueError, OSError):
                    pass
        print(f"poll-loop: starting (timeout={POLL_LOOP_TIMEOUT}s, "
              f"client_timeout="
              f"{getupdates_http_timeout(POLL_LOOP_TIMEOUT)}s, "
              f"state={self._state_path()}"
              + (f", max_minutes={max_minutes}" if max_minutes is not None
                 else "") + ")")
        try:
            while True:
                if stop["flag"]:
                    print(f"poll-loop: stopped by signal after "
                          f"{total} updates handled")
                    return total
                if (max_minutes is not None
                        and time.monotonic() - started
                        >= max_minutes * 60):
                    print(f"poll-loop: stopping after {max_minutes} "
                          f"minute(s), {total} updates handled")
                    return total
                offset = self.state.get("offset", 0)
                try:
                    updates = self.api.get_updates(offset,
                                                   POLL_LOOP_TIMEOUT)
                except Exception as e:
                    print(f"poll-loop: getUpdates failed ({e}) — "
                          f"retrying in "
                          f"{POLL_LOOP_ERROR_SLEEP_SECONDS}s")
                    time.sleep(POLL_LOOP_ERROR_SLEEP_SECONDS)
                    continue
                fetched = ", ".join(
                    f"{u.get('update_id')}={self._update_kind(u)}"
                    for u in updates)
                print(f"poll-loop: getUpdates offset={offset} "
                      f"fetched {len(updates)}"
                      + (f": {fetched}" if fetched else ": (none)"))
                self._log_gaps(offset, updates)
                for upd in updates:
                    total += self._handle_update(upd)
                # Heartbeat (watchdog fix, Dec 2026): poll_loop() never set
                # last_poll, so the tracked value stayed frozen and the
                # watchdog fired on every tick. Stamp it on every
                # *successful* fetch round (even with zero updates) so
                # the 15-min sync commits a fresh value; a failed fetch
                # round deliberately does NOT stamp it.
                self.state["last_poll"] = datetime.now(timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ")
                self.save_state()
                rounds += 1
                if max_rounds is not None and rounds >= max_rounds:
                    print(f"poll-loop: stopping after {rounds} round(s), "
                          f"{total} updates handled")
                    return total
        except KeyboardInterrupt:
            print(f"poll-loop: interrupted after {total} updates handled")
            return total
        finally:
            for sig, prev in prev_handlers.items():
                try:
                    signal.signal(sig, prev)
                except (ValueError, OSError):
                    pass

    def _backfill_seen_at(self):
        """seen.json v2: legacy guids with no seen_at get backfilled
        with last_check (or the epoch when there is no last_check yet)."""
        seen_at = self.seen.setdefault("seen_at", {})
        fallback = self.seen.get("last_check") or "1970-01-01T00:00:00Z"
        for g in self.seen.get("guids", []):
            seen_at.setdefault(g, fallback)

    def check_and_post(self):
        """Regenerate all feeds and post ALL current items to the DM.
        No-repeat rule deleted 8 Dec 2026: seen.json is record-only —
        every check posts every current item again, even if its keys
        are already in seen. An item's keys are its guid and its
        canonical link (item_keys), both recorded in seen when posted.
        Delivery is per target chat: a chat that already got the item
        in this delivery attempt (seen["deliveries"]) is skipped, a
        failed chat is retried next run, and the item is only marked
        seen once EVERY target got it — so a failure to one chat never
        loses the item, and a success to one chat is never repeated
        within the same delivery. Returns the number of posted
        items. Never marks items seen unless they were actually
        delivered (or there is nowhere to send them to yet — then the
        check is a FATAL failure (M1): items stay unrecorded for the
        next run and last_check does not advance)."""
        self.check_failures = []
        sources = gf.load_sources()
        self.sources = sources
        targets = []
        env_chat = self.env.get("TELEGRAM_CHAT_ID", "").strip()
        if env_chat:
            try:
                targets.append(int(env_chat))
            except ValueError:
                print("  ! ignoring bad TELEGRAM_CHAT_ID (value withheld from public log)")
        for c in self.allowed_ids():
            if c not in targets:
                targets.append(c)
        can_post = self.api is not None and bool(targets)
        if self.api is None:
            # M1 (9 Dec 2026): a check with no token cannot deliver
            # anything — a completion marker must never call it a
            # success, so this is a fatal check failure, not a skip.
            self.check_failures.append("telegram-token")
            print("TELEGRAM_BOT_TOKEN not set — FATAL check failure: "
                  "feeds regenerate, posting skipped")
        elif not targets:
            # M1: same — no target chat means nothing can be delivered.
            self.check_failures.append("telegram-target")
            print("no target chat yet (no /start) — FATAL check failure: "
                  "feeds regenerate, posting skipped")
        self._backfill_seen_at()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        # seen يحوي معرّفات قديمة (روابط خام) وجديدة (معرّفات + روابط
        # موحّدة): وسّع بالصيغتين عشان التسجيل يفضل متسق — المقارنة
        # نفسها اتلغت (seen سجل فقط من 8 ديسمبر 2026).
        seen_guids = set()
        for s in self.seen.get("guids", []):
            seen_guids.add(s)
            seen_guids.add(canonical_link(s))
        seen_at = self.seen.setdefault("seen_at", {})
        deliveries = self.seen.setdefault("deliveries", {})
        posted = 0
        text_fallbacks = 0
        for key in sorted(sources):
            try:
                items = gf.build_feed(key, os.path.join(BASE_DIR, f"{key}.xml"),
                                      sources)
            except FeedFetchError as e:
                # The list fetch itself failed (or any other build
                # error): record the source and keep going — one dead
                # source must never kill the whole check.
                self.check_failures.append(key)
                print(f"[{key}] !!! build FAILED (fetch): {e}")
                continue
            except Exception as e:
                self.check_failures.append(key)
                print(f"[{key}] !!! build FAILED: {e}")
                continue
            if not items:
                continue
            tmpl_name = sources[key].get("template", "default")
            tmpl = self.templates.get(tmpl_name,
                                      self.templates.get("default",
                                                         DEFAULT_TEMPLATE))
            for it in items:
                keys = item_keys(it)
                if not can_post:
                    continue
                did = delivery_id(it)
                per_chat = deliveries.setdefault(did, {})
                for chat_id in targets:
                    if per_chat.get(str(chat_id)) == "sent":
                        continue
                    try:
                        status = post_item(self.api, chat_id, it, tmpl)
                    except Exception as e:
                        # Public log: item link + error only — never
                        # the chat id or card content.
                        print(f"  ! post failed {it['link']}: {e}")
                        # M1: a failed intended send is a check failure
                        # (nonzero exit, last_check NOT advanced) so a
                        # completion marker never calls this window
                        # done. One entry per check — the log line above
                        # carries the item detail (no chat id: public
                        # log). A text fallback
                        # that SUCCEEDS is not a failure: post_item
                        # only raises when every delivery route failed.
                        if "telegram" not in self.check_failures:
                            self.check_failures.append("telegram")
                        continue
                    if status == "text_fallback":
                        text_fallbacks += 1
                    per_chat[str(chat_id)] = "sent"
                    self.save_state()
                if all(per_chat.get(str(c)) == "sent" for c in targets):
                    seen_guids.update(keys)
                    for k in keys:
                        seen_at[k] = now
                    deliveries.pop(did, None)
                    self.save_state()
                    posted += 1
                time.sleep(PACE_SECONDS)
        self.seen["guids"] = sorted(seen_guids)
        self.seen["last_check_attempt"] = now
        self.state["last_check_attempt"] = now
        if not self.check_failures:
            self.seen["last_check"] = now
            self.state["last_check"] = now
        self.save_state()
        print(f"check: {posted} items posted; "
              f"failures: {self.check_failures or 'none'}; "
              f"text fallbacks: {text_fallbacks}")
        return posted


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "--help"
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    api = BotAPI(token) if token else None
    if mode == "--poll":
        bot = Bot(api)
        bot.poll()
        if bot.poll_failures:
            print(f"poll: {bot.poll_failures} update(s) failed "
                  f"(dead-lettered — see bot-state.json failed_updates)")
            sys.exit(1)
    elif mode == "--check":
        bot = Bot(api)
        bot.check_and_post()
        if bot.check_failures:
            print(f"check: {len(bot.check_failures)} check failure(s): "
                  f"{', '.join(bot.check_failures)}")
            sys.exit(1)
    elif mode == "--poll-loop":
        # Chained 6h loop (9 Dec 2026): invoked ONLY by the dormant
        # bot-poll-loop.yml workflow (workflow_dispatch, no schedule).
        # Local-file state only (never the git-tracked bot-state.json);
        # the workflow seeds it from bot-state.json at start and syncs
        # it back every 15 min + on exit. Optional bound:
        #   python3 bot.py --poll-loop --max-minutes 330
        max_minutes = None
        _args = sys.argv[2:]
        if "--max-minutes" in _args:
            _idx = _args.index("--max-minutes")
            try:
                max_minutes = float(_args[_idx + 1])
            except (IndexError, ValueError):
                print("poll-loop: --max-minutes needs a number")
                sys.exit(2)
            if max_minutes < 0:
                print("poll-loop: --max-minutes must be >= 0")
                sys.exit(2)
        bot = Bot(api, state_file=resolve_loop_state_file())
        bot.poll_loop(max_minutes=max_minutes)
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
