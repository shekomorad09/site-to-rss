#!/usr/bin/env python3
"""Local tests for the Telegram-bot edition of site-to-rss.

Runs in an isolated temp copy of the project (never touches the real
sources.json / seen.json / bot-state.json). No real Telegram token:
all Bot API calls go through a FakeAPI that records them.

SRC is the directory containing this file (pathlib), so the suite
measures the tree it lives in and runs from a fresh clone — never
from a hardcoded developer path. State fixtures are PRISTINE
(written fresh into TMP): the repo's live bot-state.json already
contains allowed_chat_ids, which would break /start self-registration
tests, and the live seen.json would pollute seen tests.

Tests:
  T1  py_compile on generate_feed.py and bot.py
  T2  refactored comss regen == current comss-club.xml (ignoring
      lastBuildDate) — same recent items (day filter, 9 Dec 2026):
      frozen today 2026-12-08 keeps the 2 items from 8 Dec + the 3
      from 7 Dec, titles/links/descriptions in fixture order
  T3  generic parser on saved comss list page -> same 15 items
  T4  RSS/Atom autodetect + parse (sample feeds + <link> discovery)
  T5  bot commands with mocked API (/start register + ignore others,
      /list, /add success, /add failure -> needs custom adapter,
      /template show/set/validation, /preview, /remove, /status)
  T6  template rendering + 1024-char caption / 4096-char message caps
  T7  check_and_post: every check posts all current items (seen is
      record-only since 8 Dec 2026), seen.json updated, second run
      re-posts all 5 (frozen today 2026-12-08: 2 from 8 Dec + 3
      from 7 Dec)
  T8  photo_bytes_for downloads + converts a real cover to JPEG <=1280
  T9  /check verdicts: direct feed, discovered feed, generic page,
      zero items, missing URL
  T10 /add sends verdict + instant trial; zero-item /add sends no trial
  T11 prune_seen keeps newest 200 with structure preserved (dict,
      flat list, per-source dict, under-limit) + README Status update;
      prune_guids with seen_at keeps the NEWEST 200 by timestamp
      (missing = epoch) and prune_seen prunes v2 dicts consistently
  T12 seen is record-only now (no-repeat rule deleted 8 Dec 2026):
      item_keys still = guid + canonical link, /add still seeds current
      items BEFORE the trial, but every check re-posts all current
      items — seeded or already-seen; live miraxd case: only the 2
      recent (7 Dec) items post against comss-club seen URLs, and
      both get recorded
  T13 giveaway adapter: parse the daily card fixture into exactly 1
      item (title/link/date/image/price), fetch_items routes the
      giveaway adapter, repeat fetch returns the same card and a
      check re-posts it, a different day's card has distinct keys
  T14 inline-button menu: /start + /menu show the 8-button keyboard;
      callbacks route (list/preview/status/help/remove with source
      buttons); add/check pending input persisted in bot-state.json
      and consumed by the next text message; /cancel and any other
      command clear pending; 🔧 adapter request records url + photo
      file_id in adapter-requests.json; unknown callback answered
      safely; poll loop handles callback_query + photo updates;
      gap logger (T14o): min fetched id past offset logs
      "poll: GAP — N unaccounted ids" + records update_gaps (last 20)
  T15 fixes for the 8 Dec 2026 incident (run 48024284390 lost its
      push to a rebase conflict on bot-state.json, so 2 posted items
      were never marked seen): poll() survives one failing update
      without losing the offset AND dead-letters it in failed_updates;
      photo_bytes_for retries a reset connection and refuses >10MB
      before reading; /check prefers a registered custom adapter
      (4-tuple incl. adapter_id); next_check_utc knows the 08:30
      check; merge-state.py keeps the newest field from either side
      (incl. last_check_attempt, int-only offset); the 8 Dec seen
      repair records both items; the three workflows have SEPARATE
      concurrency groups (bot-poll / check-feeds /
      weekly-maintenance), cancel-in-progress false, `if: always()`
      on every Commit step, and the stated timeouts
  T16 regression tests for the fix round (see the T16 section):
      rebase merges (bot-state pending wins, seen union + seen_at max
      + deliveries union, unrelated-file upstream path), poll
      dead-letter + main() exit 1, crash-after-first-item re-posts
      both on the next run, per-target delivery no-duplicate,
      same-host section adapter,
      custom-adapter /add stays custom, trial failure still seeds,
      >200 GUIDs newest-by-seen_at end to end, empty feed vs fetch
      failure, Telegram 429 retry, text_fallback / text statuses,
      max-length trial within cap, pending_cleared + failed_updates
      cap, atomic save_json, build_feed validates before writing,
      normalize_date rejects bad dates, watchdog YAML, /status unique
      count, check_url 4-tuples
  T17 watchdog + push-state + workflow structure (see the T17 section)
  T18 day filter (9 Dec 2026, frozen today 2026-12-09): today kept,
      yesterday kept, 2 days ago dropped, future-dated dropped,
      undated dropped; the miraxd mirror entry is gone from
      sources.json; Cairo-boundary check (00:30 Cairo = 22:30 UTC
      the day before still counts as the Cairo day)
  T19 choices UI (Phase A3): one persistent ReplyKeyboardMarkup button
      "📋 الاختيارات" (CHOICES_KB) sent by /start and /preview;
      tapping its text routes to the same menu as /menu; inline
      buttons stay as the menu content; send_with_photo's optional
      reply_markup never changes check-feeds posting (None = old
      behaviour exactly)
  T20 long-poll loop, local-file state, answer-first (Phase B): poll_loop()
      loops getUpdates(timeout=30), handles each update via the same
      _handle_update() as one-shot poll(), persists the offset after
      every update, and stops after max_rounds; a failed fetch round
      is logged + retried, never fatal; handle_callback answers FIRST
      (already in place since 5fd2829 — proved here, not re-changed):
      the answer is recorded before dispatch even when dispatch
      raises, and an answer error never blocks dispatch; loop state
      lives in a local file (BOT_STATE_FILE or bot-state.local.json)
      and never touches the git-tracked bot-state.json, while the
      default Bot still uses bot-state.json and one-shot poll() still
      calls get_updates(offset) with no timeout; bot-poll.yml was
      deleted at cutover (9 Dec 2026) — no workflow runs one-shot
      --poll anymore. The loop itself
      is invoked only by the dormant bot-poll-loop.yml workflow (T22).
  T21 stale-tap tolerance (Phase 4, tests only — NO production change):
      handle_callback already swallows ANY answerCallbackQuery failure
      (try/except since 5fd2829, proved by T20d) and dispatches
      anyway, so a stale "query is too old" only loses the
      spinner/toast, never the action. Locked in here: the exact
      production failure shape (BotAPI.call's RuntimeError for an
      ok:false 400) still dispatches, a non-stale answer failure
      (network-style) is tolerated the same way, the normal path
      (answer recorded, then dispatch) is unchanged, and the
      check-feeds path (post_item / --check) never touches
      handle_callback or answer_callback_query.
  T22 chained 6h poll loop (9 Dec 2026): poll_loop(max_minutes=…) stops
      on the wall-clock bound (0 = before the first round; a faked
      clock proves a 1-minute bound stops after ~60 s of rounds);
      SIGTERM sets a stop flag and the loop exits cleanly after the
      current round with handlers restored; BotAPI honours a
      TELEGRAM_API_BASE_URL override against the repo's own stub
      server (loopback only) and defaults to api.telegram.org when
      unset; the loop workflow is dormant (workflow_dispatch only, no
      schedule/push/cron), one concurrency group, 360-minute job
      timeout, 330-minute default bound; the chain script dispatches
      the next run with the budget decremented (stub gh), skips when
      another run is pending or the budget is 0, and fails loudly
      after 3 failed dispatches; the sync script persists the local
      offset into the tracked bot-state.json through a local bare git
      remote and is a no-op in trial mode; the run script seeds the
      local state from the tracked file on a live start and keeps the
      trial run fully isolated from the tracked state.
  T23 watchdog fix (10 Dec 2026): poll_loop() stamps last_poll after
      every successful fetch round (even empty ones) so the 15-min sync
      commits a fresh value; failed fetch rounds and max_minutes=0 never
      stamp; the loop still never writes the tracked file directly.
      poll-watchdog.yml step 1 re-points at bot-poll-loop.yml with a
      fresh fast-path, an unfiltered client-side-filtered runs list, an
      active-run guard with a >400-min wedged-runner escape, a 10-min
      handoff grace, and a 3-attempt rescue dispatch (live/330/-1);
      the step-1 decision logic is tested by running the YAML's own run
      block with a stubbed gh (same convention as T22f).
  T25 always-merge pre-step in push-state.sh (12 Dec 2026 duplicates
      defect): before committing, push-state.sh fetches origin/main
      and merges bot-state.json / seen.json field-wise with it, so the
      poll loop's stale local copy (synced every 15 min) can never
      fast-forward over a check-feeds push and regress last_check /
      seen guids on the second sync; symmetric max(offset) / newest
      last_poll case; a stale overwrite merging back to exactly
      origin is a nothing-to-commit no-op; a fetch failure exits
      non-zero before committing. Local bare remotes only.
  T26 FeedPulse hardening (1 Jan 2027): seen pruning bound enforced
      after the merge union (origin cannot resurrect pruned guids),
      COMSS 20116/22179/23381 anti-reappearance, pending-delivery
      protection, KEEP sync, public-log print guard.
"""
import json
import os
import py_compile
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from urllib.error import URLError

# SRC = the tree this file lives in — never a hardcoded developer path.
SRC = str(Path(__file__).resolve().parent)
TMP = tempfile.mkdtemp(prefix="rss-test-")
print(f"SRC={SRC}")
print(f"TMP={TMP}")
for f in ("bot.py", "generate_feed.py", "maintenance.py", "README.md",
          "sources.json", "templates.json",
          "comss-club.xml", "comss-club-dec.html", "miraxd-club.xml",
          "giveaway-day.html"):
    shutil.copy(os.path.join(SRC, f), os.path.join(TMP, f))
# PRISTINE state (never the repo's live files): live bot-state.json
# already contains allowed_chat_ids [97100210], which would break
# /start self-registration, and live seen.json would pollute seen tests.
with open(os.path.join(TMP, "bot-state.json"), "w",
          encoding="utf-8") as fh:
    json.dump({"offset": 0, "allowed_chat_ids": [], "last_check": None,
               "last_poll": None}, fh)
with open(os.path.join(TMP, "seen.json"), "w", encoding="utf-8") as fh:
    json.dump({"guids": [], "last_check": None}, fh)
sys.path.insert(0, TMP)
import generate_feed as gf  # noqa: E402
import bot as botmod  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


# Hermetic COMSS routing, installed BEFORE T2 (T17h): the COMSS list
# page comes from the saved fixture (comss-club-dec.html); every other
# comss.ru URL (article pages) fails fast instead of hitting the
# network — the enrichers already treat that as "keep the list-page
# data". Installed here because T2 regenerates the feed before the
# example.com fake_fetch below is defined; that later fake_fetch
# chains to this wrapper through real_fetch, so the routing holds for
# the whole suite. Nothing in the suite may depend on the live site.
_COMSS_LIST_URL = json.load(
    open(os.path.join(TMP, "sources.json"), encoding="utf-8")
)["comss-club"]["list_url"]
_COMSS_FIXTURE_HTML = open(
    os.path.join(TMP, "comss-club-dec.html"), "rb").read()
_real_fetch0 = gf.fetch


def _hermetic_fetch(url, timeout=30):
    if "comss.ru" in url:
        if url == _COMSS_LIST_URL:
            return _COMSS_FIXTURE_HTML
        raise URLError("hermetic: no network for article pages")
    return _real_fetch0(url, timeout)


gf.fetch = _hermetic_fetch
# Hermetic HEAD (T17h): enclosure lengths come from a live CDN HEAD
# in production; in tests they are a fixed stub (T2 normalises the
# length away anyway) so no test waits on the network.
gf.head_info = lambda url, timeout=15: ("1234", "image/jpeg")


# ------------------------------------------------------------------ T1
try:
    py_compile.compile(os.path.join(TMP, "generate_feed.py"), doraise=True)
    py_compile.compile(os.path.join(TMP, "bot.py"), doraise=True)
    py_compile.compile(os.path.join(TMP, "maintenance.py"), doraise=True)
    check("T1 py_compile", True)
except Exception as e:
    check("T1 py_compile", False, str(e))

# ------------------------------------------------------------------ T2
# Day filter (9 Dec 2026): regen keeps only today + yesterday. The
# fixture spans 2026-12-02..08, so frozen today 2026-12-08 keeps the
# 2 items from 8 Dec + the 3 from 7 Dec = 5, in fixture order.
T2_TODAY = date(2026, 12, 8)
orig = open(os.path.join(TMP, "comss-club.xml"), encoding="utf-8").read()
sources = gf.load_sources(os.path.join(TMP, "sources.json"))
regen_path = os.path.join(TMP, "comss-regen.xml")
items = gf.build_feed("comss-club", regen_path, sources, today=T2_TODAY)
regen = open(regen_path, encoding="utf-8").read()
# Hermetic oracle (T17h): the SAVED list-page fixture, parsed with the
# same parser build_feed uses — not the shipped comss-club.xml. The
# two saved fixtures were captured at different times and disagree on
# item order (the XML starts with Power Automate, the HTML with Wise
# Care 365), so byte-identity against the XML is a live property, not
# a hermetic one; what the hermetic test proves is that regen from the
# fixture reproduces the fixture's own recent items, in order, as
# valid XML. The day filter applies to the oracle too: only the 5
# items dated 2026-12-08 or 2026-12-07 survive.
fixture_html = open(os.path.join(TMP, "comss-club-dec.html"),
                    encoding="cp1251").read()
fixture_items = gf.parse_comss_list(fixture_html, "https://www.comss.ru/")
fixture_recent = gf.filter_recent_items(fixture_items, today=T2_TODAY)


def strip_builddate(xml):
    xml = re.sub(r"<lastBuildDate>.*?</lastBuildDate>",
                 "<lastBuildDate>X</lastBuildDate>", xml)
    # عدّادات المشاهدات حيّة وبتزيد على الموقع — مش جزء من المحتوى
    xml = re.sub(r"<p>👁 [\d\s]+</p>", "<p>👁 X</p>", xml)
    # طول الـ enclosure بييجي من HEAD للـ CDN — ممكن يرجع 0 لو الطلب
    # فشل لحظياً، فمش جزء من محتوى المولّد
    return re.sub(r'<enclosure ([^>]*?)length="\d+"',
                  r'<enclosure \1length="X"', xml)


check("T2a regen 5 recent items (2 from 8 Dec + 3 from 7 Dec)",
      len(items) == 5, f"got {len(items)}")
check("T2b regen XML valid, 5 items, same titles/links as the HTML fixture",
      ET.fromstring(regen) is not None
      and len(ET.parse(regen_path).getroot().find("channel")
              .findall("item")) == 5
      and [i["title"] for i in items]
      == [i["title"] for i in fixture_recent]
      and [i["link"] for i in items]
      == [i["link"] for i in fixture_recent],
      f"first: {items[0]['title'][:40] if items else '-'}")
t_orig = [i["title"] for i in fixture_recent]
t_regen = [i.findtext("title") for i in
           ET.parse(regen_path).getroot().find("channel").findall("item")]
check("T2c same titles in order as the HTML fixture", t_orig == t_regen,
      f"first: {t_regen[0][:40] if t_regen else '-'}")
l_orig = [i["link"] for i in fixture_recent]
l_regen = [i.findtext("link") for i in
           ET.parse(regen_path).getroot().find("channel").findall("item")]
check("T2d same links in order as the HTML fixture", l_orig == l_regen)

# ------------------------------------------------------------------ T3
html = open(os.path.join(TMP, "comss-club-dec.html"),
            encoding="cp1251").read()
gen_items = gf.parse_generic_list(html, "https://www.comss.ru/")
comss_items = gf.parse_comss_list(html, "https://www.comss.ru/")
check("T3a generic parser finds 15 items", len(gen_items) == 15,
      f"got {len(gen_items)}")
check("T3b generic titles == comss titles",
      [i["title"] for i in gen_items] ==
      [i["title"] for i in comss_items])
check("T3c generic links == comss links",
      [i["link"] for i in gen_items] ==
      [i["link"] for i in comss_items])

# ------------------------------------------------------------------ T4
# Day filter (9 Dec 2026): parse_feed_xml keeps only today +
# yesterday. The sample feed is dated 2026-12-06/07, so frozen today
# 2026-12-07 keeps both items. The same freeze is installed as the
# hermetic Cairo clock (gf.cairo_today) for the bot-driven paths
# below (/check in T9 parses feeds through check_url, which takes no
# today argument — the frozen clock is the only hermetic route there).
# Generic-HTML paths are unfiltered, so T5/T10 are unaffected.
T4_TODAY = date(2026, 12, 7)
_REAL_CAIRO_TODAY = gf.cairo_today


def _freeze_cairo(day):
    gf.cairo_today = lambda now=None: day


_freeze_cairo(T4_TODAY)
rss_sample = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test</title>
<item><title>First Post</title><link>https://example.com/1</link>
<pubDate>Mon, 07 Dec 2026 08:00:00 GMT</pubDate>
<description>Body one</description></item>
<item><title>Second Post</title><link>https://example.com/2</link>
<pubDate>Sun, 06 Dec 2026 08:00:00 GMT</pubDate>
<description>Body two</description>
<enclosure url="https://example.com/img.jpg" type="image/jpeg" length="123"/>
</item></channel></rss>"""
feed_items = gf.parse_feed_xml(rss_sample, "https://example.com/",
                               today=T4_TODAY)
check("T4a parse RSS sample: 2 items",
      len(feed_items) == 2, f"got {len(feed_items)}")
check("T4b RSS title/link/date/image",
      feed_items[1]["title"] == "Second Post"
      and feed_items[1]["link"] == "https://example.com/2"
      and feed_items[1]["date"] == "2026-12-06"
      and feed_items[1]["image"] == "https://example.com/img.jpg",
      str(feed_items[1]))
atom_sample = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title>
<entry><title>Atom Post</title>
<link rel="alternate" href="https://example.com/a1"/>
<updated>2026-12-07T08:00:00Z</updated>
<summary>Atom body</summary></entry></feed>"""
atom_items = gf.parse_feed_xml(atom_sample, "https://example.com/",
                               today=T4_TODAY)
check("T4c parse Atom sample",
      len(atom_items) == 1 and atom_items[0]["title"] == "Atom Post"
      and atom_items[0]["link"] == "https://example.com/a1"
      and atom_items[0]["date"] == "2026-12-07", str(atom_items))
disc_html = ('<html><head><link rel="alternate" '
             'type="application/rss+xml" href="/feed.xml" /></head></html>')
check("T4d detect_feed_url from <link>",
      gf.detect_feed_url(disc_html, "https://example.com/") ==
      "https://example.com/feed.xml")
check("T4e looks_like_feed",
      gf.looks_like_feed(rss_sample) and not gf.looks_like_feed(html))

# ------------------------------------------------------------------ T5
ARTICLE_HTML = b"""<html><body>
<article><h2><a href="https://news.example.com/p1">Alpha News One</a></h2>
<time datetime="2026-12-07">Dec 7</time><p>First story body.</p>
<img src="https://nonexistent.invalid/i1.jpg"></article>
<article><h2><a href="https://news.example.com/p2">Beta News Two</a></h2>
<time datetime="2026-12-06">Dec 6</time><p>Second story body.</p></article>
<article><h2><a href="https://news.example.com/p3">Gamma News Three</a></h2>
<p>Third story body.</p></article>
</body></html>"""
EMPTY_HTML = b"<html><body><p>Nothing here, no links at all.</p></body></html>"
# صفحة فيها <link> لفيد RSS + الفيد نفسه (لاختبار /check)
DISCOVER_HTML = (b'<html><head><link rel="alternate" '
                 b'type="application/rss+xml" '
                 b'href="https://feed.example.com/feed.xml" />'
                 b'</head><body><p>Site with a feed.</p></body></html>')


class FakeAPI:
    def __init__(self):
        self.sent = []

    def get_updates(self, offset, timeout=0):
        return []

    def send_message(self, chat_id, text, reply_markup=None):
        # reply_markup recorded only when present, so plain messages
        # keep the old 3-tuple shape ("message", chat, text).
        if reply_markup is None:
            self.sent.append(("message", chat_id, text))
        else:
            self.sent.append(("message", chat_id, text, reply_markup))
        return {"ok": True}

    def answer_callback_query(self, callback_query_id, text=None):
        self.sent.append(("callback", callback_query_id, text))
        return {"ok": True}

    def send_photo(self, chat_id, photo_url, caption, reply_markup=None):
        # reply_markup recorded only when present, mirroring send_message.
        if reply_markup is None:
            self.sent.append(("photo", chat_id, photo_url, caption))
        else:
            self.sent.append(("photo", chat_id, photo_url, caption,
                              reply_markup))
        return {"ok": True}

    def send_photo_file(self, chat_id, photo_bytes, caption,
                        reply_markup=None):
        if reply_markup is None:
            self.sent.append(("photo_file", chat_id, photo_bytes, caption))
        else:
            self.sent.append(("photo_file", chat_id, photo_bytes, caption,
                              reply_markup))
        return {"ok": True}


real_fetch = gf.fetch
# Hermetic fetch (T17h): the COMSS list page comes from the saved
# fixture (comss-club-dec.html); every other comss.ru URL (article
# pages) fails fast instead of hitting the network — the enrichers
# already treat that as "keep the list-page data". Nothing in the
# suite may depend on the live site at run time.
_COMSS_LIST_URL = json.load(
    open(os.path.join(TMP, "sources.json"), encoding="utf-8")
)["comss-club"]["list_url"]
_COMSS_FIXTURE_HTML = open(
    os.path.join(TMP, "comss-club-dec.html"), "rb").read()


def fake_fetch(url, timeout=30):
    if "empty.example.com" in url:
        return EMPTY_HTML
    if "discover.example.com" in url:
        return DISCOVER_HTML
    if "feed.example.com" in url:
        return rss_sample.encode("utf-8")
    if "news.example.com" in url:
        return ARTICLE_HTML
    if "comss.ru" in url:
        if url == _COMSS_LIST_URL:
            return _COMSS_FIXTURE_HTML
        raise URLError("hermetic: no network for article pages")
    return real_fetch(url, timeout)


gf.fetch = fake_fetch
# Hermetic HEAD (T17h): enclosure lengths come from a live CDN HEAD
# in production; in tests they are a fixed stub (T2 normalises the
# length away anyway) so no test waits on the network.
gf.head_info = lambda url, timeout=15: ("1234", "image/jpeg")
# Hermetic cover photo (T17h): the bot downloads cover images in
# production; in tests every download returns one locally generated
# JPEG, so /preview and check_and_post never touch the network.
# Tests that exercise the REAL downloader (T8a/T8b, T15b) call
# _REAL_PBF directly.
from PIL import Image as _PILImage
from io import BytesIO as _PILBytesIO
_hermetic_buf = _PILBytesIO()
_PILImage.new("RGB", (64, 64), "red").save(
    _hermetic_buf, "JPEG", quality=85)
_HERMETIC_JPEG = _hermetic_buf.getvalue()
_REAL_PBF = botmod.photo_bytes_for
botmod.photo_bytes_for = lambda url, max_side=1280: _HERMETIC_JPEG

api = FakeAPI()
b = botmod.Bot(api, env={})
# عنوان أحدث عنصر في الفيكسچر — /preview و /check بيبعتوه، فالاختبار
# يقارن بيه بدل عنوان ثابت بيتغير كل ما الموقع ينشر خبر جديد.
newest_title = (ET.parse(os.path.join(TMP, "comss-club.xml")).getroot()
                .find("channel").findall("item")[0].findtext("title"))


def last_reply():
    msgs = [s for s in api.sent if s[0] == "message"]
    return msgs[-1][2] if msgs else ""


b.handle_message(111, "/start")
check("T5a first /start self-registers",
      111 in b.state.get("allowed_chat_ids", []),
      f"allowed={b.state.get('allowed_chat_ids')}")
n_before = len(api.sent)
b.handle_message(222, "/start")
check("T5b second user /start ignored (no reply)",
      len(api.sent) == n_before)
b.handle_message(111, "/list")
check("T5c /list shows comss-club", "comss-club" in last_reply())
b.handle_message(111, "/add https://news.example.com/ News Example")
srcs = json.load(open(os.path.join(TMP, "sources.json"), encoding="utf-8"))
check("T5d /add success adds source",
      "news-example" in srcs and srcs["news-example"]["adapter"] == "generic",
      last_reply()[:80])
check("T5e /add reply reports 3 items", "3" in last_reply()
      and "Alpha News One" in last_reply(), last_reply()[:120])
b.handle_message(111, "/add https://empty.example.com/")
check("T5f /add failure says custom adapter needed",
      "محوّل مخصوص" in last_reply(), last_reply()[:80])
b.handle_message(111, "/template")
check("T5g /template shows current",
      "{title}" in last_reply() and "{link}" in last_reply())
b.handle_message(111, "/template hello world")
check("T5h /template rejects missing placeholders",
      "{title}" in last_reply() and "{link}" in last_reply())
b.handle_message(111, "/template ⭐ {title} — {link}")
check("T5i /template set ok", "تم تغيير" in last_reply())
b.handle_message(111, "/preview")
check("T5j /preview sends newest item as uploaded photo with cover",
      api.sent[-1][0] == "photo_file"
      and api.sent[-1][2][:3] == b"\xff\xd8\xff"
      and newest_title in api.sent[-1][3],
      str(api.sent[-1])[:120])
b.handle_message(111, "/template 📰 {title}\n📅 {date} 👁 {views}\n\n"
                "{description}\n\n🔗 {link}")
b.handle_message(111, "/remove news-example")
srcs = json.load(open(os.path.join(TMP, "sources.json"), encoding="utf-8"))
check("T5k /remove deletes source", "news-example" not in srcs)
b.handle_message(111, "/status")
check("T5l /status mentions sources + next check",
      "المصادر" in last_reply() and "الفحص الجاي" in last_reply())
b.handle_message(111, "/bogus")
check("T5m unknown command -> help hint", "/help" in last_reply())
b.handle_message(111, "just some text")
check("T5n non-command text ignored",
      api.sent[-1][2] == last_reply())  # no new reply added by T5n itself

# ------------------------------------------------------------------ T9
b.handle_message(111, "/check https://feed.example.com/feed.xml")
check("T9a /check direct feed URL: free RSS found with URL",
      "RSS/Atom مجاني" in last_reply()
      and "https://feed.example.com/feed.xml" in last_reply()
      and "First Post" in last_reply(), last_reply()[:120])
b.handle_message(111, "/check https://discover.example.com/")
check("T9b /check discovered feed: free RSS found with URL",
      "RSS/Atom مجاني" in last_reply()
      and "https://feed.example.com/feed.xml" in last_reply()
      and "First Post" in last_reply(), last_reply()[:120])
b.handle_message(111, "/check https://news.example.com/")
check("T9c /check generic page: no RSS, 3 items",
      "مفيش فيد RSS" in last_reply() and "3" in last_reply()
      and "Alpha News One" in last_reply(), last_reply()[:120])
b.handle_message(111, "/check https://empty.example.com/")
check("T9d /check zero items: custom adapter needed",
      "محوّل مخصوص" in last_reply(), last_reply()[:80])
b.handle_message(111, "/check")
check("T9e /check without URL: usage",
      "الاستخدام" in last_reply())

# ------------------------------------------------------------------ T10
n_sends = len(api.sent)
b.handle_message(111, "/add https://news.example.com/ Trial Source")
trial_sends = api.sent[n_sends:]
trial_msgs = [s for s in trial_sends if s[0] == "message"]
trial_photos = [s for s in trial_sends if s[0] in ("photo", "photo_file")]
srcs = json.load(open(os.path.join(TMP, "sources.json"), encoding="utf-8"))
check("T10a /add registers trial source",
      "trial-source" in srcs
      and srcs["trial-source"]["adapter"] == "generic")
check("T10b /add sends verdict message",
      any("مفيش فيد RSS" in m[2] for m in trial_msgs),
      str([m[2][:60] for m in trial_msgs]))
check("T10c /add sends instant trial of newest item",
      any("تجربة فورية" in p[-1] and "Alpha News One" in p[-1]
          for p in trial_photos),
      str([p[-1][:80] for p in trial_photos]))
b.handle_message(111, "/remove trial-source")
n2 = len(api.sent)
b.handle_message(111, "/add https://empty.example.com/")
zero_sends = api.sent[n2:]
check("T10d /add with 0 items sends verdict, no trial",
      any("محوّل مخصوص" in s[2] for s in zero_sends
          if s[0] == "message")
      and not any(s[0] in ("photo", "photo_file") for s in zero_sends))

# ------------------------------------------------------------------ T6
long_item = {"title": "Long Test", "link": "https://example.com/long",
             "date": "2026-12-07", "views": "999",
             "desc": "x" * 3000, "short_desc": "x" * 3000,
             "image": "https://example.com/cover.jpg"}
tmpl = json.load(open(os.path.join(TMP, "templates.json"),
                      encoding="utf-8"))["default"]
cap = botmod.fit_text(tmpl, long_item, botmod.CAPTION_LIMIT)
check("T6a caption truncated to <=1024",
      len(cap) <= 1024 and "…" in cap, f"len={len(cap)}")
msg = botmod.fit_text(tmpl, long_item, botmod.MESSAGE_LIMIT)
check("T6b message truncated to <=4096",
      len(msg) <= 4096, f"len={len(msg)}")
rendered = botmod.render_template(tmpl, {"title": "T", "date": "2026-12-07",
                                         "views": "5", "desc": "D",
                                         "short_desc": "D",
                                         "link": "https://e.com/1",
                                         "image": "https://e.com/i.jpg"})
check("T6c all placeholders replaced",
      "T" in rendered and "2026-12-07" in rendered and "5" in rendered
      and "D" in rendered and "https://e.com/1" in rendered
      and "{" not in rendered, rendered[:80])

# ------------------------------------------------------------------ T7
# الفحص هنا معزول على comss-club بس: ملف المصادر المحلي بيكبر مع الوقت
# (giveaway-day وغيره)، فبنثبّت نسخة فيها comss-club بس عشان العدّ
# يفضل دقيق — وباقي المصادر ليها اختباراتها الخاصة (T13).
_tmp_srcs = json.load(open(os.path.join(TMP, "sources.json"),
                           encoding="utf-8"))
json.dump({"comss-club": _tmp_srcs["comss-club"]},
          open(os.path.join(TMP, "sources.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2, sort_keys=True)
api2 = FakeAPI()
b2 = botmod.Bot(api2, env={"TELEGRAM_CHAT_ID": "111"})
# seen محدد صراحة من فيكسچر الـ HTML (T2): كل الروابط ما عدا الأول
# (الأحدث) — مينفعش نفترض محتوى الملف، لأن /add في T5/T10 بيسيّد
# عناصر جديدة. لازم تكون روابط الـ HTML مش الـ XML، لأن التجديد
# الـ hermetic بيبني من الـ HTML — لو البذرة من الـ XML، الاتحاد
# بين المجموعتين (روابط مختلفة) بيكبّر العدد عن 15.
# الفحص دلوقتي بيبعت الـ 5 الحديثة بس (اليوم + أمس بتاريخ القاهرة
# المجمّد 2026-12-08: 2 من 8 ديسمبر + 3 من 7 ديسمبر) رغم إن 14
# متسجلة (seen سجل فقط).
fixture_guids = [i["link"] for i in fixture_items]
b2.seen["guids"] = fixture_guids[1:]
botmod.save_json("seen.json", b2.seen)
_freeze_cairo(T2_TODAY)
posted = b2.check_and_post()
check("T7a check posts all 5 recent items despite 14 recorded",
      posted == 5, f"posted={posted}")
photos = [s for s in api2.sent if s[0] == "photo_file"]
# The newest title here comes from the HTML fixture (T2's oracle),
# not the shipped XML — hermetic regen follows the fixture's order.
check("T7b all 5 posted via uploaded photo file (JPEG, with title)",
      len(photos) == 5 and all(p[2][:3] == b"\xff\xd8\xff"
                                for p in photos)
      and any(fixture_items[0]["title"] in p[3] for p in photos),
      f"photos={len(photos)}")
seen_after = json.load(open(os.path.join(TMP, "seen.json"),
                            encoding="utf-8"))["guids"]
# 14 seeded + the newest link (first of the 5 posted) = 15 guids.
check("T7c seen.json back to 15 guids", len(seen_after) == 15,
      f"got {len(seen_after)}")
posted2 = b2.check_and_post()
check("T7d second check re-posts all 5", posted2 == 5,
      f"posted={posted2}")

# ------------------------------------------------------------------ T8
# Hermetic (T17h): the REAL downloader (_REAL_PBF — the suite stubs
# photo_bytes_for elsewhere) is exercised against a locally generated
# 2000x1500 JPEG served as a data: URL, so no CDN fetch is needed.
# The download+convert path is identical: urlopen reads the bytes,
# PIL re-encodes and shrinks to <=1280.
from io import BytesIO as _BytesIO
import base64 as _base64
from PIL import Image as _Image
_big_buf = _BytesIO()
_Image.new("RGB", (2000, 1500), "blue").save(
    _big_buf, "JPEG", quality=90)
cover = ("data:image/jpeg;base64,"
         + _base64.b64encode(_big_buf.getvalue()).decode("ascii"))
data = _REAL_PBF(cover)
ok = data is not None and data[:3] == b"\xff\xd8\xff"
if ok:
    ok = max(_Image.open(_BytesIO(data)).size) <= 1280
check("T8a photo_bytes_for downloads + converts cover to JPEG <=1280",
      ok, f"bytes={len(data) if data else 0}")
check("T8b photo_bytes_for returns None for an unreachable URL",
      _REAL_PBF("https://nonexistent.invalid/x.jpg") is None)

# ------------------------------------------------------------------ T11
import maintenance as maint  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

big = {"guids": [f"https://example.com/{i}" for i in range(250)],
       "last_check": "2026-01-01T00:00:00Z"}
new_big, rem_big = maint.prune_seen(big)
check("T11a prune dict keeps newest 200, preserves last_check",
      len(new_big["guids"]) == 200
      and new_big["guids"][0] == "https://example.com/50"
      and new_big["guids"][-1] == "https://example.com/249"
      and new_big["last_check"] == "2026-01-01T00:00:00Z"
      and rem_big == 50, f"removed={rem_big}")
flat = [f"https://example.com/{i}" for i in range(250)]
new_flat, rem_flat = maint.prune_seen(flat)
check("T11b prune flat list keeps newest 200",
      len(new_flat) == 200 and new_flat[0].endswith("/50")
      and rem_flat == 50)
per = {"a": [f"https://example.com/{i}" for i in range(250)],
       "b": ["x", "y"]}
new_per, rem_per = maint.prune_seen(per)
check("T11c prune per-source dict prunes each list",
      len(new_per["a"]) == 200 and new_per["b"] == ["x", "y"]
      and rem_per == 50)
small = {"guids": ["u1", "u2"], "last_check": None}
new_small, rem_small = maint.prune_seen(small)
check("T11d under-limit unchanged",
      new_small == small and rem_small == 0)
check("T11e count_seen across structures",
      maint.count_seen(big) == 250 and maint.count_seen(flat) == 250
      and maint.count_seen(per) == 252)
plain_path = os.path.join(TMP, "README-plain.md")
open(plain_path, "w", encoding="utf-8").write("# title\n\nSome text.\n")
maint.update_readme_status(
    plain_path, 2, 10,
    when=datetime(2026, 12, 7, 7, 0, tzinfo=timezone.utc))
plain = open(plain_path, encoding="utf-8").read()
check("T11f README Status appended when missing",
      plain.startswith("# title") and "## Status" in plain
      and "2026-12-07 07:00 UTC" in plain
      and "المصادر المسجلة: 2" in plain and "(seen): 10" in plain,
      plain[:160])
readme_path = os.path.join(TMP, "README.md")
maint.update_readme_status(
    readme_path, 5, 199,
    when=datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc))
text2 = open(readme_path, encoding="utf-8").read()
check("T11g README Status updated in place, once only",
      text2.count("\n## Status\n") == 1
      and "2026-12-14 07:00 UTC" in text2
      and "المصادر المسجلة: 5" in text2
      and "2026-12-07" not in text2
      and "## إزاي بيشتغل لوحده" in text2)
# (ح) prune_guids بـ seen_at: الـ 200 الأحدث حسب التايمستامب، مش حسب
# ترتيب القايمة ولا الترتيب الأبجدي — معرّف أبجدياً مبكّر لكنه الأحدث
# لازم يفضل، والأقدم (حتى لو أبجدياً متأخر) يتحذف.
_guids_251 = [f"g-{i:03d}" for i in range(250)] + ["aaa-first"]
_seen_at_251 = {f"g-{i:03d}":
                f"2026-12-08T{i // 60:02d}:{i % 60:02d}:00Z"
                for i in range(250)}
_seen_at_251["aaa-first"] = "2026-12-09T00:00:00Z"
_kept_251 = maint.prune_guids(_guids_251, _seen_at_251, keep=200)
check("T11h prune_guids(seen_at) keeps 200 NEWEST incl. alpha-early one",
      len(_kept_251) == 200 and _kept_251 == sorted(_kept_251)
      and "aaa-first" in _kept_251
      and "g-050" not in _kept_251 and "g-051" in _kept_251
      and "g-249" in _kept_251,
      f"kept={len(_kept_251)} first={_kept_251[:2]}")
# (ط) prune_seen على dict من صيغة v2: guids + seen_at + deliveries
# بيتقصّوا مع بعض باستمرار — المحذوف من guids يتحذف من الاتنين.
_v2 = {"guids": list(_guids_251), "seen_at": dict(_seen_at_251),
       "deliveries": {"g-000": {"111": "sent"},
                      "aaa-first": {"111": "sent"},
                      "g-100": {"111": "sent"}},
       "last_check": "2026-12-08T00:00:00Z"}
_new_v2, _rem_v2 = maint.prune_seen(_v2)
check("T11i prune_seen v2: newest 200 + pending-delivery guid kept, "
      "deliveries preserved whole",
      _rem_v2 == 50 and len(_new_v2["guids"]) == 201
      and "aaa-first" in _new_v2["guids"]
      and "g-000" in _new_v2["guids"]
      and set(_new_v2["seen_at"]) == set(_new_v2["guids"])
      and "g-000" in _new_v2["deliveries"]
      and "aaa-first" in _new_v2["deliveries"]
      and "g-100" in _new_v2["deliveries"]
      and _new_v2["last_check"] == "2026-12-08T00:00:00Z",
      f"removed={_rem_v2}")
# (ي) legacy من غير seen_at خالص: بيفضل سلوك الذيل القديم.
_legacy = maint.prune_guids([f"u{i}" for i in range(250)])
check("T11j prune_guids without seen_at keeps the tail (legacy)",
      len(_legacy) == 200 and _legacy[0] == "u50"
      and _legacy[-1] == "u249")

# ------------------------------------------------------------------ T12
# قاعدة عدم التكرار اتحذفت (8 ديسمبر 2026): seen بقى سجل فقط — كل
# فحص بيبعت كل العناصر الحالية حتى لو متسجلة. item_keys (معرّف +
# رابط موحّد) لسه هوية العنصر للتسجيل، و /add لسه بيسجّل عناصر
# المصدر الحالية قبل التجربة الفورية (seed-first: لو التجربة فشلت،
# التسجيل يفضل قائم — شوف T16i).
check("T12a canonical_link normalizes scheme/host/fragment/slash",
      botmod.canonical_link("https://EXAMPLE.com/p/1#frag") ==
      "https://example.com/p/1"
      and botmod.canonical_link("https://example.com/p/1/") ==
      "https://example.com/p/1"
      and botmod.canonical_link(
          "https://www.comss.ru/page.php?id=16682") ==
      "https://www.comss.ru/page.php?id=16682"
      and botmod.canonical_link("") == "")
check("T12a2 canonical_link strips tracking params, keeps order/case",
      botmod.canonical_link(
          "https://example.com/P?A=1&utm_source=x&B=2") ==
      "https://example.com/P?A=1&B=2"
      and botmod.canonical_link(
          "https://example.com/p?utm_medium=a&fbclid=zzz&id=5") ==
      "https://example.com/p?id=5"
      and botmod.canonical_link(
          "https://example.com/p?utm_campaign=c&utm_term=t"
          "&utm_content=n") == "https://example.com/p")
check("T12a3 canonical_link keeps http/https distinct, path case",
      botmod.canonical_link("http://example.com/p") !=
      botmod.canonical_link("https://example.com/p")
      and botmod.canonical_link("HTTPS://Example.COM/P/") ==
      "https://example.com/P")
check("T12b item_keys = guid + canonical link (or link only)",
      botmod.item_keys({"guid": "comss-16682",
                        "link": "https://www.comss.ru/page.php?id=16682"}) ==
      {"comss-16682", "https://www.comss.ru/page.php?id=16682"}
      and botmod.item_keys({"link": "https://example.com/1"}) ==
      {"https://example.com/1"})

# الحالة الحيّة: فيد miraxd-max (15 عنصراً، منها 2 حديثان بتاريخ
# 7 ديسمبر — الباقي أقدم من أمس) مقابل seen.json في الريبو وقت
# التنفيذ (17 رابط comss) — كل الروابط مبعوتة أصلاً، ولا معرّف
# واحد (comss-N) موجود في seen: مطابقة المعرّف وحدها تفوّت الـ 15.
REPO_SEEN = {f"https://www.comss.ru/page.php?id={i}" for i in (
    10781, 12868, 13921, 15503, 15769, 16158, 16682, 18193, 21885,
    22183, 23141, 23226, 5230, 5232, 6791, 6922, 7968)}
miraxd_text = open(os.path.join(TMP, "miraxd-club.xml"),
                   encoding="utf-8").read()
# Day filter (9 Dec 2026): frozen today 2026-12-08 keeps only the
# 2 items dated 2026-12-07 (yesterday); the 13 older ones drop.
miraxd_items = gf.parse_feed_xml(miraxd_text,
                                 "https://miraxd-max.github.io/",
                                 today=T2_TODAY)
# الحالة الحيّة: كل الروابط في seen أصلاً — الفحص دلوقتي
# بيبعت الـ 2 الحديثين برضه (مفيش استبعاد)، وبيسجّل مفاتيحهم.
_srcs_mx = json.load(open(os.path.join(TMP, "sources.json"),
                          encoding="utf-8"))
_srcs_mx["miraxd"] = {"adapter": "rss",
                      "list_url": "https://miraxd-max.github.io/feed.xml",
                      "base": "https://miraxd-max.github.io/",
                      "template": "default"}
json.dump(_srcs_mx, open(os.path.join(TMP, "sources.json"), "w",
                         encoding="utf-8"), ensure_ascii=False)
botmod.save_json("seen.json", {"guids": sorted(REPO_SEEN),
                               "last_check": None})


def _fake_build_mx(key, out_path, sources=None):
    return [dict(it) for it in miraxd_items] if key == "miraxd" else []


_orig_build_mx = gf.build_feed
_orig_pbf_mx = botmod.photo_bytes_for
gf.build_feed = _fake_build_mx
botmod.photo_bytes_for = lambda url, max_side=1280: None
try:
    api_mx = FakeAPI()
    b_mx = botmod.Bot(api_mx, env={"TELEGRAM_CHAT_ID": "111"})
    posted_mx = b_mx.check_and_post()
    _seen_mx = json.load(open(os.path.join(TMP, "seen.json"),
                              encoding="utf-8"))["guids"]
finally:
    gf.build_feed = _orig_build_mx
    botmod.photo_bytes_for = _orig_pbf_mx
check("T12c live miraxd feed: only the 2 recent (7 Dec) post despite seen links",
      len(miraxd_items) == 2 and posted_mx == 2,
      f"items={len(miraxd_items)} posted={posted_mx}")
check("T12d check records every miraxd key (guid + link)",
      all(k in _seen_mx for it in miraxd_items
          for k in botmod.item_keys(it)),
      f"seen={len(_seen_mx)}")

# (أ) عنصر بمعرّف جديد ورابط مبعوت أصلاً -> بيتبعت برضه (مفيش استبعاد)
botmod.save_json("seen.json", {"guids":
      ["https://www.comss.ru/page.php?id=16682"], "last_check": None})
_srcs = json.load(open(os.path.join(TMP, "sources.json"),
                       encoding="utf-8"))
_srcs["dup-source"] = {"adapter": "rss",
                       "list_url": "https://dup.example.com/feed.xml",
                       "base": "https://dup.example.com/",
                       "template": "default"}
json.dump(_srcs, open(os.path.join(TMP, "sources.json"), "w",
                      encoding="utf-8"), ensure_ascii=False)
dup_item = {"title": "MiniTool Video Converter",
            "link": "https://www.comss.ru/page.php?id=16682",
            "guid": "comss-16682", "date": "2026-12-07", "views": "",
            "short_desc": "dup", "desc": "dup", "image": ""}
_orig_build_feed = gf.build_feed


def _fake_build_dup(key, out_path, sources=None):
    return [dict(dup_item)] if key == "dup-source" else []


gf.build_feed = _fake_build_dup
api3 = FakeAPI()
b3 = botmod.Bot(api3, env={"TELEGRAM_CHAT_ID": "111"})
posted_dup = b3.check_and_post()
check("T12e new guid + already-seen link is posted anyway",
      posted_dup == 1 and len(api3.sent) == 1,
      f"posted={posted_dup} sent={len(api3.sent)}")
gf.build_feed = _orig_build_feed

# (ب/ج) /add بيسجّل (seed) قبل التجربة، والفحص اللي بعده بيبعت
# كل العناصر المسجلة من جديد (3)، ومع خبر جديد فعلاً بيبعت 4
api4 = FakeAPI()
b4 = botmod.Bot(api4, env={})
n4 = len(api4.sent)
b4.handle_message(111, "/add https://news.example.com/ Seed Source")
adds = api4.sent[n4:]
trial_ok = any(s[0] in ("photo", "photo_file")
               and "تجربة فورية" in s[-1]
               and "Alpha News One" in s[-1] for s in adds)
check("T12f /add trial still sends newest item first",
      trial_ok, str([s[-1][:60] for s in adds if s[0] != "message"]))
seen_after_add = json.load(open(os.path.join(TMP, "seen.json"),
                                encoding="utf-8"))["guids"]
check("T12g /add seeds the source's current items (links)",
      all(f"https://news.example.com/p{i}" in seen_after_add
          for i in (1, 2, 3)),
      f"seen={len(seen_after_add)}")
seed_items = [{"title": f"News {i}",
               "link": f"https://news.example.com/p{i}",
               "date": "2026-12-07", "views": "", "short_desc": "x",
               "desc": "x", "image": ""} for i in (1, 2, 3)]


def _fake_build_seed(key, out_path, sources=None):
    return [dict(it) for it in seed_items] if key == "seed-source" else []


gf.build_feed = _fake_build_seed
b4b = botmod.Bot(FakeAPI(), env={"TELEGRAM_CHAT_ID": "111"})
posted_seed = b4b.check_and_post()
check("T12h check right after /add re-posts all 3 seeded items",
      posted_seed == 3, f"posted={posted_seed}")
new_item = {"title": "Delta News Four",
            "link": "https://news.example.com/p4", "guid": "news-4",
            "date": "2026-12-07", "views": "", "short_desc": "Fourth.",
            "desc": "Fourth.", "image": ""}


def _fake_build_seed_new(key, out_path, sources=None):
    if key == "seed-source":
        return [dict(it) for it in seed_items] + [dict(new_item)]
    return []


gf.build_feed = _fake_build_seed_new
api5 = FakeAPI()
b5 = botmod.Bot(api5, env={"TELEGRAM_CHAT_ID": "111"})
posted_new = b5.check_and_post()
check("T12i check with a new item posts all 4 (3 seeded + 1 new)",
      posted_new == 4
      and any("Delta News Four" in s[-1] for s in api5.sent),
      f"posted={posted_new}")
gf.build_feed = _orig_build_feed

# ------------------------------------------------------------------ T13
# محوّل giveaway: بطاقة عرض اليوم الواحدة في giveawayoftheday.com
# (الفيكسچر بلوك البطاقة نفسه من الصفحة الحيّة، 7 ديسمبر 2026).
GIVEAWAY_HTML = open(os.path.join(TMP, "giveaway-day.html"),
                     encoding="utf-8").read()
g_items = gf.parse_giveaway_list(
    GIVEAWAY_HTML, "https://www.giveawayoftheday.com/")
check("T13a giveaway parse: exactly 1 item", len(g_items) == 1,
      f"got {len(g_items)}")
g0 = g_items[0] if g_items else {}
check("T13b giveaway title/link/date/image",
      g0.get("title") == "MiniTool Video Converter 6.1"
      and g0.get("link") == "https://www.giveawayoftheday.com/"
      "minitool-video-converter-6-1/"
      and g0.get("date") == "2026-12-07"
      and g0.get("image") == "https://giveawayoftheday.com/"
      "wp-content/uploads/2026/06/d525c393d1728bff6fc9628c78ae6c10.png",
      str(g0))
check("T13c giveaway desc has card text + price",
      "Convert audio & video files within minutes." in g0.get("desc", "")
      and "$39.99" in g0.get("desc", "")
      and "free today" in g0.get("desc", ""),
      g0.get("desc", "")[:120])
check("T13d no giveaway card: 0 items",
      gf.parse_giveaway_list(
          "<html><body><p>no card here</p></body></html>",
          "https://www.giveawayoftheday.com/") == [])
_prev_fetch = gf.fetch


def _fetch_giveaway(url, timeout=30):
    if "giveawayoftheday.com" in url:
        return GIVEAWAY_HTML.encode("utf-8")
    return _prev_fetch(url, timeout)


gf.fetch = _fetch_giveaway
gw_src = {"adapter": "giveaway",
          "list_url": "https://www.giveawayoftheday.com/",
          "base": "https://www.giveawayoftheday.com/"}
gw_items, gw_how = gf.fetch_items("giveaway-day", gw_src)
check("T13e fetch_items routes giveaway adapter, 1 item",
      gw_how == "giveaway" and len(gw_items) == 1
      and gw_items[0]["title"] == "MiniTool Video Converter 6.1",
      f"how={gw_how} n={len(gw_items)}")
gf.fetch = _prev_fetch
seen_gw = set(botmod.item_keys(gw_items[0]))
gw_again = gf.parse_giveaway_list(
    GIVEAWAY_HTML, "https://www.giveawayoftheday.com/")
check("T13f repeat fetch of same card: same 1 item, same keys",
      len(gw_again) == 1
      and botmod.item_keys(gw_again[0]) == seen_gw,
      f"n={len(gw_again)}")
# ...وفحص حقيقي بيبعت البطاقة من جديد رغم إنها متسجلة (seen سجل فقط).
_srcs_gw = json.load(open(os.path.join(TMP, "sources.json"),
                          encoding="utf-8"))
_srcs_gw["giveaway-day"] = {"adapter": "giveaway",
                            "list_url": "https://www.giveawayoftheday.com/",
                            "base": "https://www.giveawayoftheday.com/",
                            "template": "default"}
json.dump(_srcs_gw, open(os.path.join(TMP, "sources.json"), "w",
                         encoding="utf-8"), ensure_ascii=False)
botmod.save_json("seen.json", {"guids": sorted(seen_gw),
                               "last_check": None})
_orig_build_gw = gf.build_feed
_orig_pbf_gw = botmod.photo_bytes_for


def _fake_build_gw(key, out_path, sources=None):
    return [dict(it) for it in gw_items] if key == "giveaway-day" else []


gf.build_feed = _fake_build_gw
botmod.photo_bytes_for = lambda url, max_side=1280: None
try:
    api_gw = FakeAPI()
    b_gw = botmod.Bot(api_gw, env={"TELEGRAM_CHAT_ID": "111"})
    posted_gw = b_gw.check_and_post()
finally:
    gf.build_feed = _orig_build_gw
    botmod.photo_bytes_for = _orig_pbf_gw
check("T13f2 check re-posts the already-seen giveaway card",
      posted_gw == 1
      and any("MiniTool Video Converter 6.1" in s[-1]
              for s in api_gw.sent),
      f"posted={posted_gw}")
next_html = (GIVEAWAY_HTML
             .replace("MiniTool Video Converter 6.1", "Another App 2.0")
             .replace("minitool-video-converter-6-1", "another-app-2-0")
             .replace("December 7, 2026", "December 8, 2026"))
next_items = gf.parse_giveaway_list(
    next_html, "https://www.giveawayoftheday.com/")
check("T13g different day card: 1 item with distinct keys",
      len(next_items) == 1
      and not (botmod.item_keys(next_items[0]) & seen_gw)
      and next_items[0]["date"] == "2026-12-08"
      and next_items[0]["title"] == "Another App 2.0"
      and next_items[0]["link"] == "https://www.giveawayoftheday.com/"
      "another-app-2-0/",
      str(next_items[0] if next_items else None))

# ------------------------------------------------------------------ T14
# قايمة الأزرار: /start و /menu بيبعتوا الكيبورد، والـ callbacks
# بتوصل لمنطق الأوامر الموجود؛ والإدخال المنتظر (لينك بعد ➕/🔍،
# ولينك+صورة+تعليق بعد 🔧) بيتحفظ في bot-state.json فبيعدّي بين
# تشغيلات الـ poll.


def _cb(cb_id, data, chat=111):
    return {"id": cb_id, "data": data, "from": {"id": chat},
            "message": {"chat": {"id": chat}, "message_id": 9}}


def _menu_data(msg_tuple):
    kb = msg_tuple[3] if len(msg_tuple) > 3 else None
    kb = kb or {}
    return [b["callback_data"] for row in kb.get("inline_keyboard", [])
            for b in row]


def _msgs(api_obj):
    return [s for s in api_obj.sent if s[0] == "message"]


MENU_ALL = {"menu:add", "menu:check", "menu:adapter", "menu:list",
            "menu:preview", "menu:status", "menu:remove", "menu:help"}

b.handle_message(111, "/start")
check("T14a /start shows the 8-button menu keyboard",
      set(_menu_data(_msgs(api)[-1])) == MENU_ALL,
      str(_menu_data(_msgs(api)[-1])))
b.handle_message(111, "/menu")
check("T14b /menu shows the same keyboard",
      set(_menu_data(_msgs(api)[-1])) == MENU_ALL)

b.handle_callback(_cb("c-list", "menu:list"))
check("T14c1 menu:list routes to /list + callback answered",
      "المصادر" in last_reply()
      and ("callback", "c-list", None) in api.sent)
b.handle_callback(_cb("c-prev", "menu:preview"))
# T7's hermetic regen rewrote TMP/comss-club.xml from the HTML
# fixture, so the newest item is the regen's first item — read it
# fresh instead of the shipped-XML title (newest_title).
_t14_title = (ET.parse(os.path.join(TMP, "comss-club.xml")).getroot()
              .find("channel").findall("item")[0].findtext("title"))
check("T14c2 menu:preview sends newest item as photo",
      api.sent[-1][0] == "photo_file"
      and _t14_title in api.sent[-1][3])
b.handle_callback(_cb("c-status", "menu:status"))
check("T14c3 menu:status routes to /status",
      "المصادر" in last_reply() and "الفحص الجاي" in last_reply())
b.handle_callback(_cb("c-help", "menu:help"))
check("T14c4 menu:help routes to /help",
      "/add" in last_reply() and "محول مخصوص" in last_reply())

# (د) ➕: انتظار لينك، وبعدين رسالة نصية بالرابط بتشغّل /add كاملاً
b.handle_callback(_cb("c-add", "menu:add"))
pend = b.state.get("pending", {}).get("111", {})
check("T14d1 menu:add sets pending + asks for the link",
      pend.get("kind") == "add" and "ابعت لينك" in last_reply())
n_add = len(api.sent)
b.handle_message(111, "https://news.example.com/ Pending News")
add_sends = api.sent[n_add:]
srcs = json.load(open(os.path.join(TMP, "sources.json"), encoding="utf-8"))
check("T14d2 pending URL runs /add (registers + verdict + trial)",
      "pending-news" in srcs
      and any("مفيش فيد RSS" in s[2] for s in add_sends
              if s[0] == "message")
      and any(s[0] in ("photo", "photo_file")
              and "تجربة فورية" in s[-1]
              and "Alpha News One" in s[-1] for s in add_sends),
      str([s[2][:50] if s[0] == "message" else s[0]
           for s in add_sends]))
check("T14d3 pending cleared after the add runs",
      b.state.get("pending", {}).get("111") is None)
b.handle_message(111, "/remove pending-news")

# (هـ) 🔍: الانتظار بيتحفظ في bot-state.json وبيعدّي إعادة تحميل
b.handle_callback(_cb("c-check", "menu:check"))
disk_state = json.load(open(os.path.join(TMP, "bot-state.json"),
                            encoding="utf-8"))
check("T14e1 menu:check pending persisted in bot-state.json",
      disk_state.get("pending", {}).get("111", {}).get("kind") == "check")
api_reload = FakeAPI()
b_reload = botmod.Bot(api_reload, env={})
check("T14e2 pending survives a fresh Bot instance (next poll run)",
      b_reload._pending(111) is not None
      and b_reload._pending(111).get("kind") == "check")
b_reload.handle_message(111, "https://news.example.com/")
check("T14e3 pending URL runs /check verdict",
      any("مفيش فيد RSS" in s[2] and "Alpha News One" in s[2]
          for s in api_reload.sent if s[0] == "message"))
check("T14e4 pending cleared after the check runs",
      b_reload.state.get("pending", {}).get("111") is None)

# (و) الإلغاء: /cancel وأي أمر تاني بيلغوا الانتظار
b.handle_callback(_cb("c-add2", "menu:add"))
b.handle_message(111, "/cancel")
check("T14f1 /cancel clears pending",
      b.state.get("pending", {}).get("111") is None
      and "اتلغى" in last_reply())
b.handle_callback(_cb("c-add3", "menu:add"))
b.handle_message(111, "/list")
check("T14f2 another command clears pending + runs normally",
      b.state.get("pending", {}).get("111") is None
      and "المصادر" in last_reply())
b.handle_callback(_cb("c-cancel", "menu:cancel"))
check("T14f3 cancel button answers + confirms",
      ("callback", "c-cancel", None) in api.sent
      and "اتلغى" in last_reply())

# (ز) 🔧: طلب محول مخصوص — لينك نصي + صورة، بيتسجل في
# adapter-requests.json، والرد بيقول بصراحة إن البوت مش بيبني المحولات
b.handle_callback(_cb("c-ad", "menu:adapter"))
check("T14g1 menu:adapter sets pending + honest prompt",
      b._pending(111) is not None
      and b._pending(111).get("kind") == "adapter"
      and "محول مخصوص" in last_reply()
      and "مش بيبني المحولات" in last_reply())
b.handle_message(111, "https://stubborn.example.com/")
reqs = json.load(open(os.path.join(TMP, "adapter-requests.json"),
                      encoding="utf-8"))
rec = reqs[-1] if reqs else {}
check("T14g2 URL text records the request (collecting, photo missing)",
      rec.get("url") == "https://stubborn.example.com/"
      and rec.get("photo_file_id") == ""
      and rec.get("status") == "collecting"
      and "لسه ناقصة" in last_reply())
b.handle_photo(111, {"photo": [{"file_id": "small1"},
                               {"file_id": "big99"}],
                      "caption": "الكارت اللي فوق"})
reqs = json.load(open(os.path.join(TMP, "adapter-requests.json"),
                      encoding="utf-8"))
rec = reqs[-1] if reqs else {}
check("T14g3 photo (largest size) completes the request",
      rec.get("photo_file_id") == "big99"
      and "الكارت اللي فوق" in (rec.get("caption") or "")
      and rec.get("status") == "complete"
      and "الطلب كامل" in last_reply()
      and "مش بيبني المحولات" in last_reply())
check("T14g4 pending cleared once the request is complete",
      b.state.get("pending", {}).get("111") is None)

# (ح) 🗑: زرار الحذف بيعرض المصادر كأزرار، والضغط على مصدر بيمسحه
# بنفس سلوك /remove الحالي (من غير تأكيد إضافي).
b.handle_message(111, "/add https://news.example.com/ Remove Me")
b.handle_callback(_cb("c-rm", "menu:remove"))
rm_kb = _msgs(api)[-1][3] or {}
check("T14h1 menu:remove lists sources as buttons",
      "remove:remove-me" in _menu_data(_msgs(api)[-1])
      and "اختار المصدر" in _msgs(api)[-1][2])
b.handle_callback(_cb("c-rm2", "remove:remove-me"))
srcs = json.load(open(os.path.join(TMP, "sources.json"), encoding="utf-8"))
check("T14h2 tapping a source button removes it like /remove",
      "remove-me" not in srcs and "تم المسح" in last_reply())

# (ط) callback غريب + شات غير مصرّح: إجابة آمنة من غير كراش
n_unk = len(api.sent)
b.handle_callback(_cb("c-unk", "menu:nope"))
check("T14i unknown callback answered safely, no crash",
      ("callback", "c-unk", None) in api.sent
      and "زر غير معروف" in last_reply()
      and len(api.sent) == n_unk + 2)
n_222 = len(api.sent)
b.handle_callback(_cb("c-222", "menu:list", chat=222))
check("T14j callback from non-allowed chat: answered, ignored",
      ("callback", "c-222", None) in api.sent
      and not any(s[0] == "message" and s[1] == 222
                  for s in api.sent[n_222:]))

# (ي) /help بيوثّق القايمة والأزرار
b.handle_message(111, "/help")
check("T14k /help documents the menu + buttons",
      "/menu" in last_reply() and "/cancel" in last_reply()
      and "🔧" in last_reply() and "محول مخصوص" in last_reply())

# (ك) حلقة الـ poll نفسها بتتعامل مع callback_query وتحديثات الصور
api_cb = FakeAPI()
api_cb.updates = [
    {"update_id": 9001, "callback_query": _cb("pc1", "menu:status")},
    {"update_id": 9002, "message": {"chat": {"id": 111}, "text": "/menu"}},
]
api_cb.get_updates = lambda offset: api_cb.updates
b_cb = botmod.Bot(api_cb, env={})
n_poll = b_cb.poll()
check("T14l poll loop handles callback + text updates, offset advances",
      n_poll == 2 and b_cb.state["offset"] == 9003
      and ("callback", "pc1", None) in api_cb.sent
      and any("الفحص الجاي" in s[2] for s in api_cb.sent
              if s[0] == "message")
      and set(_menu_data(_msgs(api_cb)[-1])) == MENU_ALL)

# (م) سطر لوج واحد لكل poll بيسجّل الـ offset المرسل ومعرّف/نوع كل
# تحديث اتجاب — عشان "القايمة فاضية" تبان من "تحديث اتجاهل".
import contextlib as _ctxlib
import io as _io14m
api_log = FakeAPI()
api_log.updates = [
    {"update_id": 9201, "callback_query": _cb("pl1", "menu:status")},
    {"update_id": 9202, "message": {"chat": {"id": 111}, "text": "/menu"}},
    {"update_id": 9203, "edited_message": {"chat": {"id": 111}}},
]
api_log.get_updates = lambda offset: api_log.updates
b_log = botmod.Bot(api_log, env={})
_off_log = b_log.state.get("offset", 0)
_log_buf = _io14m.StringIO()
with _ctxlib.redirect_stdout(_log_buf):
    n_log = b_log.poll()
_log_out = _log_buf.getvalue()
check("T14m poll logs offset sent + each fetched update id/type",
      n_log == 3 and b_log.state["offset"] == 9204
      and f"offset={_off_log}" in _log_out
      and "9201=callback_query" in _log_out
      and "9202=message" in _log_out
      and "9203=other" in _log_out,
      _log_out.strip().splitlines()[0] if _log_out.strip() else "")
api_empty = FakeAPI()
api_empty.get_updates = lambda offset: []
b_empty = botmod.Bot(api_empty, env={})
_off_empty = b_empty.state.get("offset", 0)
_empty_buf = _io14m.StringIO()
with _ctxlib.redirect_stdout(_empty_buf):
    n_empty = b_empty.poll()
_empty_out = _empty_buf.getvalue()
check("T14n empty poll logs offset sent + fetched 0",
      n_empty == 0
      and f"offset={_off_empty}" in _empty_out
      and "fetched 0" in _empty_out,
      _empty_out.strip().splitlines()[0] if _empty_out.strip() else "")

# (س) مسجّل الفجوات: أول معرّف اتجاب أبعد من الـ offset المرسل يعني
# معرّفات "غير محسوبة" بينهما — بتتسجّل في bot-state.json تحت
# update_gaps (آخر 20) وبتتطبع كسطر poll: GAP. "غير محسوبة" مش "ضايعة".
_os_gap = os.environ.get("GITHUB_RUN_ID")
os.environ["GITHUB_RUN_ID"] = "test-run-1"
try:
    api_gap = FakeAPI()
    api_gap.updates = [
        {"update_id": 1003,
         "message": {"chat": {"id": 111}, "text": "/menu"}},
        {"update_id": 1004,
         "message": {"chat": {"id": 111}, "text": "/list"}},
    ]
    api_gap.get_updates = lambda offset: api_gap.updates
    b_gap = botmod.Bot(api_gap, env={})
    b_gap.state["offset"] = 1000
    b_gap.state.pop("update_gaps", None)
    _gap_buf = _io14m.StringIO()
    with _ctxlib.redirect_stdout(_gap_buf):
        n_gap = b_gap.poll()
    _gap_out = _gap_buf.getvalue()
    _gap_entry = (b_gap.state.get("update_gaps") or [{}])[0]
    check("T14o1 gap detected: GAP logged + update_gaps entry recorded",
          n_gap == 2 and b_gap.state["offset"] == 1005
          and "poll: GAP" in _gap_out
          and "3 unaccounted" in _gap_out
          and "offset=1000" in _gap_out
          and "missing=1000..1002" in _gap_out
          and "run_id=test-run-1" in _gap_out
          and "allowed_updates=none" in _gap_out
          and _gap_entry.get("missing") == [1000, 1002]
          and _gap_entry.get("gap") == 3
          and _gap_entry.get("first_fetched") == 1003
          and _gap_entry.get("run_id") == "test-run-1"
          and _gap_entry.get("allowed_updates") is None
          and "at" in _gap_entry,
          _gap_out.strip().splitlines()[1]
          if len(_gap_out.strip().splitlines()) > 1 else _gap_out)

    # لا فجوة: أول معرّف == الـ offset بالظبط — مفيش سطر GAP ولا إدخال جديد.
    api_nogap = FakeAPI()
    api_nogap.updates = [
        {"update_id": 2000,
         "message": {"chat": {"id": 111}, "text": "/menu"}},
        {"update_id": 2001,
         "message": {"chat": {"id": 111}, "text": "/list"}},
    ]
    api_nogap.get_updates = lambda offset: api_nogap.updates
    b_nogap = botmod.Bot(api_nogap, env={})
    b_nogap.state["offset"] = 2000
    b_nogap.state.pop("update_gaps", None)
    _nogap_buf = _io14m.StringIO()
    with _ctxlib.redirect_stdout(_nogap_buf):
        n_nogap = b_nogap.poll()
    _nogap_out = _nogap_buf.getvalue()
    check("T14o2 consecutive ids: no GAP line, no update_gaps entry",
          n_nogap == 2 and b_nogap.state["offset"] == 2002
          and "GAP" not in _nogap_out
          and not b_nogap.state.get("update_gaps"),
          _nogap_out.strip().splitlines()[0]
          if _nogap_out.strip() else "")

    # جلب فاضي: مفيش تحديثات أصلاً — مفيش فجوة ولا إدخال.
    api_gap0 = FakeAPI()
    api_gap0.get_updates = lambda offset: []
    b_gap0 = botmod.Bot(api_gap0, env={})
    b_gap0.state["offset"] = 3000
    b_gap0.state.pop("update_gaps", None)
    _gap0_buf = _io14m.StringIO()
    with _ctxlib.redirect_stdout(_gap0_buf):
        n_gap0 = b_gap0.poll()
    _gap0_out = _gap0_buf.getvalue()
    check("T14o3 empty fetch: no GAP line, no update_gaps entry",
          n_gap0 == 0 and "GAP" not in _gap0_out
          and not b_gap0.state.get("update_gaps"),
          _gap0_out.strip().splitlines()[0]
          if _gap0_out.strip() else "")

    # آخر 20 إدخال بس: 20 إدخال قديم + فجوة جديدة = 20، والأحدث أول واحد.
    api_cap = FakeAPI()
    api_cap.updates = [
        {"update_id": 5001,
         "message": {"chat": {"id": 111}, "text": "/menu"}},
    ]
    api_cap.get_updates = lambda offset: api_cap.updates
    b_cap = botmod.Bot(api_cap, env={})
    b_cap.state["offset"] = 5000
    b_cap.state["update_gaps"] = [
        {"missing": [i, i], "gap": 1, "first_fetched": i + 1,
         "at": "2026-12-09T00:00:00Z", "run_id": "old",
         "allowed_updates": None} for i in range(20)]
    _cap_buf = _io14m.StringIO()
    with _ctxlib.redirect_stdout(_cap_buf):
        b_cap.poll()
    _cap_gaps = b_cap.state.get("update_gaps", [])
    check("T14o4 update_gaps keeps last 20, newest first",
          len(_cap_gaps) == 20
          and _cap_gaps[0].get("missing") == [5000, 5000]
          and _cap_gaps[-1].get("missing") == [18, 18])
finally:
    if _os_gap is None:
        os.environ.pop("GITHUB_RUN_ID", None)
    else:
        os.environ["GITHUB_RUN_ID"] = _os_gap

# ------------------------------------------------------------------ T15
# إصلاحات حادثة 8 ديسمبر 2026 (تشغيل 48024284390 ضيّع الدفع بسبب
# rebase conflict على bot-state.json، فالعنصران اللي اتبعتوا ما
# اتسجّلوش كمقروءة).
import io as _io
from PIL import Image as _PILImage

# T15a: تحديث واحد بايظ مينفعش يوقّف باقي التحديثات ولا يضيّع الـ offset —
# بيتسجّل dead-letter في failed_updates و الـ offset بيعدّي من فوقه.
api_f = FakeAPI()
api_f.updates = [
    {"update_id": 9101, "message": {"chat": {"id": 111}, "text": "/menu"}},
    {"update_id": 9102, "message": {"chat": {"id": 111}, "text": "/boom"}},
    {"update_id": 9103, "message": {"chat": {"id": 111}, "text": "/list"}},
]
api_f.get_updates = lambda offset: api_f.updates
b_f = botmod.Bot(api_f, env={})
_orig_hm = b_f.handle_message


def _boom_hm(chat_id, text):
    if text == "/boom":
        raise ValueError("boom")
    return _orig_hm(chat_id, text)


b_f.handle_message = _boom_hm
n_f = b_f.poll()
b_f.handle_message = _orig_hm
disk_off = json.load(open(os.path.join(TMP, "bot-state.json"),
                          encoding="utf-8"))
check("T15a poll survives one failing update, offset saved, rest handled",
      n_f == 3 and b_f.state["offset"] == 9104 and disk_off.get("offset") == 9104
      and any("المصادر" in s[2] for s in api_f.sent if s[0] == "message"),
      f"n={n_f} offset={b_f.state['offset']}")
check("T15a2 failing update dead-lettered in failed_updates on disk",
      b_f.poll_failures == 1
      and any(e.get("update_id") == 9102
              for e in disk_off.get("failed_updates", []))
      and disk_off.get("failed_updates", [{}])[0].get("update_id") == 9102,
      str(disk_off.get("failed_updates")))

# T15b: إعادة محاولة تحميل الصورة عند انقطاع الاتصال + رفض الضخم قبل القراءة
_jpeg = _io.BytesIO()
_PILImage.new("RGB", (40, 30), "red").save(_jpeg, "JPEG")
_jpeg_bytes = _jpeg.getvalue()


class _FakeResp:
    def __init__(self, data, length=None):
        self._data = data
        self._length = length
        self.read_called = False

    @property
    def headers(self):
        class _H:
            def __init__(self, length):
                self._length = length

            def get(self, k, default=None):
                if k == "Content-Length" and self._length is not None:
                    return str(self._length)
                return default
        return _H(self._length)

    def read(self):
        self.read_called = True
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_calls = {"n": 0}


def _flaky_urlopen(req, timeout=30):
    _calls["n"] += 1
    if _calls["n"] <= 2:
        raise URLError("simulated reset")
    return _FakeResp(_jpeg_bytes)


_orig_urlopen = botmod.urlopen
botmod.urlopen = _flaky_urlopen
_data = _REAL_PBF("https://cdn.example.com/cover.jpg")
botmod.urlopen = _orig_urlopen
check("T15b1 photo_bytes_for retries a reset connection (3rd try works)",
      _data is not None and _data[:3] == b"\xff\xd8\xff"
      and _calls["n"] == 3, f"calls={_calls['n']}")
_big = _FakeResp(b"x", length=99999999)
botmod.urlopen = lambda req, timeout=30: _big
_data2 = _REAL_PBF("https://cdn.example.com/big.jpg")
botmod.urlopen = _orig_urlopen
check("T15b2 photo_bytes_for refuses >10MB before reading the body",
      _data2 is None and not _big.read_called)

# T15c: /check بيفضّل المحوّل المخصوص المسجّل على القارئ العام —
# check_url بترجع 4-tuple (items, how, feed_url, adapter_id).
_prev_fetch2 = gf.fetch


def _fetch_gw2(url, timeout=30):
    if "giveawayoftheday.com" in url:
        return GIVEAWAY_HTML.encode("utf-8")
    return _prev_fetch2(url, timeout)


gf.fetch = _fetch_gw2
b.sources["giveaway-day"] = {
    "adapter": "giveaway",
    "list_url": "https://www.giveawayoftheday.com/",
    "base": "https://www.giveawayoftheday.com/",
}
items_c, how_c, feed_c, adapter_c = b.check_url(
    "https://www.giveawayoftheday.com/")
check("T15c1 check_url prefers the registered giveaway adapter",
      how_c == "custom-adapter" and len(items_c) == 1
      and items_c[0]["title"] == "MiniTool Video Converter 6.1"
      and adapter_c == "giveaway"
      and feed_c == "https://www.giveawayoftheday.com/",
      f"how={how_c} n={len(items_c)} adapter={adapter_c}")
b.handle_message(111, "/check https://www.giveawayoftheday.com/")
check("T15c2 /check on giveaway reports the daily card, not nav links",
      "محوّل مخصوص" in last_reply()
      and "MiniTool Video Converter 6.1" in last_reply(),
      last_reply()[:100])
gf.fetch = _prev_fetch2

# T15d: مواعيد الفحص التلاتة في /status
from datetime import datetime as _dt
check("T15d next_check_utc knows 06:00 / 08:30 / 18:00",
      botmod.next_check_utc(_dt(2026, 12, 8, 5, 0, tzinfo=timezone.utc))
      == "06:00"
      and botmod.next_check_utc(_dt(2026, 12, 8, 7, 0,
                                     tzinfo=timezone.utc)) == "08:30"
      and botmod.next_check_utc(_dt(2026, 12, 8, 8, 15,
                                     tzinfo=timezone.utc)) == "08:30"
      and botmod.next_check_utc(_dt(2026, 12, 8, 9, 0,
                                     tzinfo=timezone.utc)) == "18:00"
      and botmod.next_check_utc(_dt(2026, 12, 8, 17, 59,
                                     tzinfo=timezone.utc)) == "18:00"
      and botmod.next_check_utc(_dt(2026, 12, 8, 19, 0,
                                     tzinfo=timezone.utc)) == "06:00 غداً")

# T15e: دمج bot-state.json بيحتفظ بأحدث قيمة من الطرفين — بما فيها
# last_check_attempt — والـ offset بياخد max الأعداد الصحيحة بس.
import subprocess as _sp
_merge = os.path.join(SRC, ".github", "scripts", "merge-state.py")
_o = os.path.join(TMP, "merge-ours.json")
_t = os.path.join(TMP, "merge-theirs.json")
_m = os.path.join(TMP, "merge-out.json")
json.dump({"allowed_chat_ids": [111],
           "last_check": "2026-12-08T08:56:42Z",
           "last_poll": "2026-12-08T08:50:00Z",
           "last_check_attempt": "2026-12-08T08:56:00Z",
           "offset": 100,
           "pending": {"111": {"kind": "add"}}},
          open(_o, "w", encoding="utf-8"))
json.dump({"allowed_chat_ids": [111, 222],
           "last_check": "2026-12-08T06:56:37Z",
           "last_poll": "2026-12-08T08:56:09Z",
           "last_check_attempt": "2026-12-08T06:56:00Z",
           "offset": 105},
          open(_t, "w", encoding="utf-8"))
_r = _sp.run([sys.executable, _merge, _o, _t, _m],
             capture_output=True, text=True)
_merged = json.load(open(_m, encoding="utf-8"))
check("T15e1 merge-state keeps newest field from either side",
      _r.returncode == 0
      and _merged["last_check"] == "2026-12-08T08:56:42Z"
      and _merged["last_poll"] == "2026-12-08T08:56:09Z"
      and _merged["last_check_attempt"] == "2026-12-08T08:56:00Z"
      and _merged["offset"] == 105
      and _merged["allowed_chat_ids"] == [111, 222]
      and _merged["pending"] == {"111": {"kind": "add"}},
      str(_merged))
_r2 = _sp.run([sys.executable, _merge, _t, _o, _m],
              capture_output=True, text=True)
_merged2 = json.load(open(_m, encoding="utf-8"))
check("T15e2 merge-state is symmetric (poll-vs-check either way)",
      _r2.returncode == 0
      and _merged2["last_check"] == "2026-12-08T08:56:42Z"
      and _merged2["last_poll"] == "2026-12-08T08:56:09Z"
      and _merged2["last_check_attempt"] == "2026-12-08T08:56:00Z"
      and _merged2["offset"] == 105, str(_merged2))
# T15e3: offset ناقص من طرف — قيمة الطرف التاني بتفضل (مش 0 ومش None).
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("merge_state_mod", _merge)
_merge_mod = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_merge_mod)
_m3 = _merge_mod.merge({"last_check": "2026-12-08T08:00:00Z"},
                       {"last_check": "2026-12-08T07:00:00Z",
                        "offset": 42})
check("T15e3 merge-state keeps theirs offset when ours has none",
      _m3.get("offset") == 42
      and _m3.get("last_check") == "2026-12-08T08:00:00Z", str(_m3))

# T15f: إصلاح seen.json بتاع 8 ديسمبر — العنصران متسجّلان في السجل،
# والجديد لسه مش متسجّل (التسجيل نفسه صحيح؛ بس السجل مبقاش بيمنع
# الإرسال — الفحص هيبعت العنصرين تاني برضه).
_live_seen = {f"https://www.comss.ru/page.php?id={i}" for i in (
    10781, 12868, 13921, 15503, 15769, 16158, 16682, 18193, 18682,
    21885, 22183, 23141, 23226, 5230, 5232, 6791, 6922, 7968)}
_repaired = _live_seen | {
    "https://www.giveawayoftheday.com/minitool-video-converter-6-1",
    "https://www.giveawayoftheday.com/minitool-video-converter-6-1/",
    "https://www.comss.ru/page.php?id=23312",
    "https://www.giveawayoftheday.com/coolmuster-pdf-to-word-converter-2-3-3-3/",
}
# زي check_and_post بالظبط: كل مفتاح مخزّن بيتوسّع بصيغته الموحّدة
_repaired_exp = _repaired | {botmod.canonical_link(s) for s in _repaired}
_ab = {"link": "https://www.comss.ru/page.php?id=23312"}
_cm = {"guid": "https://www.giveawayoftheday.com/"
               "coolmuster-pdf-to-word-converter-2-3-3-3/",
       "link": "https://www.giveawayoftheday.com/"
               "coolmuster-pdf-to-word-converter-2-3-3-3/"}
_new = {"link": "https://www.comss.ru/page.php?id=99999",
        "guid": "comss-99999"}
check("T15f repair: both 8-Dec items recorded in seen, new id not yet",
      bool(botmod.item_keys(_ab) & _repaired_exp)
      and bool(botmod.item_keys(_cm) & _repaired_exp)
      and not (botmod.item_keys(_new) & _repaired_exp)
      and len(_repaired) == 22, f"repaired={len(_repaired)}")

# T15g (محدَّث — bot-poll.yml اتحذف في الـ cutover 9 ديسمبر 2026):
# كل ووركفلو باقي ليه مجموعة concurrency الخاصة بيه، cancel-in-progress
# false، وكل خطوة Commit فيها `if: always()` وبتستخدم push-state.sh،
# مع timeouts المعلنة. (النسخة القديمة كانت بتفترض مجموعة واحدة
# مشتركة — ده كان سبب إلغاء فحص إعادة الإرسال 48028727889.)
import yaml as _yaml
_wf = {}
for _name in ("check-feeds.yml", "weekly-maintenance.yml"):
    _p = os.path.join(SRC, ".github", "workflows", _name)
    _raw = open(_p, encoding="utf-8").read()
    _wf[_name] = (_yaml.safe_load(_raw), _raw)
# bot-poll.yml نفسه اتحذف؛ والـ poller الوحيد الباقي هو
# bot-poll-loop.yml (بنية مختلفة — مغطاة في T22e)، والـ watchdog
# اتصلح في إصلاح ديسمبر 2026 فبيشير لـ bot-poll-loop.yml؛
# bot-poll-loop.yml بيذكر الملف المحذوف في تعليق الترويسة بس
# (قبل jobs:).
_wf_all_raw = {}
for _fn in sorted(os.listdir(os.path.join(SRC, ".github", "workflows"))):
    if _fn.endswith(".yml"):
        _wf_all_raw[_fn] = open(os.path.join(
            SRC, ".github", "workflows", _fn), encoding="utf-8").read()
check("T15g0 bot-poll.yml deleted; only bot-poll-loop.yml (header "
      "comment) still names it",
      not os.path.exists(os.path.join(
          SRC, ".github", "workflows", "bot-poll.yml"))
      and sorted(n for n, raw in _wf_all_raw.items()
                 if "bot-poll.yml" in raw)
      == ["bot-poll-loop.yml"]
      and "run-poll-loop.sh" in _wf_all_raw["bot-poll-loop.yml"])


def _job_steps(wf_data, job):
    return wf_data.get("jobs", {}).get(job, {}).get("steps", [])


def _commit_step(wf_data, job):
    for s in _job_steps(wf_data, job):
        if s.get("name") == "Commit changes":
            return s
    return {}


check("T15g1 workflows have SEPARATE concurrency groups, never cancelled",
      {_wf[n][0].get("concurrency", {}).get("group") for n in _wf}
      == {"check-feeds", "weekly-maintenance"}
      and all(d.get("concurrency", {}).get("cancel-in-progress") is False
              for d, _ in _wf.values()),
      str({n: d.get("concurrency") for n, (d, _) in _wf.items()}))
_cf = _wf["check-feeds.yml"][0]
_on = _cf.get(True, _cf.get("on", {}))
_crons = [s.get("cron") for s in _on.get("schedule", [])]
check("T15g2 check-feeds has 06:00 + 08:30 + 18:00 UTC crons",
      set(_crons) == {"0 6 * * *", "30 8 * * *", "0 18 * * *"},
      str(_crons))
_window_sh = open(os.path.join(SRC, ".github", "scripts", "window.sh"),
                  encoding="utf-8").read()
_dc_raw = open(os.path.join(SRC, ".github", "scripts",
                            "dispatch-check.sh"),
               encoding="utf-8").read()
# T15g3 (محدَّث — المنطق اتنقل من YAML لسكربت، وبعدين الـ caller
# نفسه اتحذف مع bot-poll.yml): نوافذ الفحص التلاتة ومفاتيحها
# (-06/-08/-18) معرّفة في window.sh؛ وdispatch-check.sh لسه موجود
# على القرص وبيستخدم window.sh (يتيم من غير caller — الـ catch-up
# بتاع النوافذ الفايتة بقى في watchdog-recover.sh). السلوك نفسه
# بيتختبر تنفيذياً في T17، مش بنص ثابت.
check("T15g3 windows 06:00/08:30/18:00 map to -06/-08/-18 in window.sh; orphaned dispatch-check.sh still sources window.sh",
      "06:0[0-9] | 06:1[0-4]" in _window_sh
      and "08:3[0-9] | 08:4[0-4]" in _window_sh
      and "18:0[0-9] | 18:1[0-4]" in _window_sh
      and '"-06"' in _window_sh and '"-08"' in _window_sh
      and '"-18"' in _window_sh
      and "window.sh" in _dc_raw
      and "last-check-dispatch" not in _window_sh)
check("T15g4 every Commit step: if always() + push-state.sh, no skip",
      all(_commit_step(d, j).get("if") == "always()"
          and "push-state.sh" in _commit_step(d, j).get("run", "")
          for (d, _), j in zip(_wf.values(),
                               ("check", "maintenance")))
      and all("skipping push" not in raw for _, raw in _wf.values()))
check("T15g5 workflow timeouts: check 15 / maintenance 10",
      _wf["check-feeds.yml"][0]["jobs"]["check"].get(
          "timeout-minutes") == 15
      and _wf["weekly-maintenance.yml"][0]["jobs"]["maintenance"].get(
          "timeout-minutes") == 10)
_readme = open(os.path.join(SRC, "README.md"), encoding="utf-8").read()
check("T15g6 README documents 3 checks (06:00/08:30/18:00 UTC)",
      "06:00" in _readme and "08:30" in _readme and "18:00" in _readme
      and "3 مرات" in _readme)

# ------------------------------------------------------------------ T16
# Regression tests for the fix round. Each test sets up its own
# pristine TMP state first (helpers below) so it never depends on
# what earlier tests left in sources.json / seen.json / bot-state.json.
def _write_json(name, data):
    with open(os.path.join(TMP, name), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)


def _reset_state(sources=None, seen=None, state=None):
    if sources is not None:
        _write_json("sources.json", sources)
    _write_json("seen.json", seen if seen is not None
                else {"guids": [], "last_check": None})
    _write_json("bot-state.json", state if state is not None
                else {"offset": 0, "allowed_chat_ids": [],
                      "last_check": None, "last_poll": None})


botmod.PACE_SECONDS = 0  # check_and_post pacing off inside the tests

# (a) rebase conflict in bot-state.json — run-specific pending wins
_a_o = os.path.join(TMP, "a-ours.json")
_a_t = os.path.join(TMP, "a-theirs.json")
_a_m = os.path.join(TMP, "a-out.json")
json.dump({"allowed_chat_ids": [111],
           "last_check": "2026-12-08T08:56:42Z",
           "last_poll": "2026-12-08T08:50:00Z",
           "last_check_attempt": "2026-12-08T08:56:00Z",
           "offset": 100,
           "pending": {"111": {"kind": "add",
                               "at": "2026-12-08T10:00:00Z"}}},
          open(_a_o, "w", encoding="utf-8"))
json.dump({"allowed_chat_ids": [111, 222],
           "last_check": "2026-12-08T06:56:37Z",
           "last_poll": "2026-12-08T08:56:09Z",
           "last_check_attempt": "2026-12-08T06:56:00Z",
           "offset": 105,
           "pending": {"111": {"kind": "check",
                               "at": "2026-12-08T09:00:00Z"}}},
          open(_a_t, "w", encoding="utf-8"))
_r_a = _sp.run([sys.executable, _merge, _a_o, _a_t, _a_m],
               capture_output=True, text=True)
_m_a = json.load(open(_a_m, encoding="utf-8"))
check("T16a rebase bot-state: run-specific pending (newest at) wins",
      _r_a.returncode == 0
      and _m_a.get("pending", {}).get("111", {}).get("kind") == "add"
      and _m_a["last_check"] == "2026-12-08T08:56:42Z"
      and _m_a["last_poll"] == "2026-12-08T08:56:09Z"
      and _m_a["last_check_attempt"] == "2026-12-08T08:56:00Z"
      and _m_a["offset"] == 105
      and _m_a["allowed_chat_ids"] == [111, 222]
      and not os.path.exists(_a_m + ".tmp"), str(_m_a))

# (b) rebase conflict in seen.json — both GUID sets survive
_merge_seen = os.path.join(SRC, ".github", "scripts", "merge-seen.py")
_b_o = os.path.join(TMP, "b-ours.json")
_b_t = os.path.join(TMP, "b-theirs.json")
_b_m = os.path.join(TMP, "b-out.json")
json.dump({"guids": ["a", "b"],
           "seen_at": {"a": "2026-12-08T08:00:00Z",
                       "b": "2026-12-08T09:00:00Z"},
           "deliveries": {"d1": {"111": "sent"}},
           "last_check": "2026-12-08T08:00:00Z"},
          open(_b_o, "w", encoding="utf-8"))
json.dump({"guids": ["b", "c"],
           "seen_at": {"b": "2026-12-08T07:00:00Z"},
           "deliveries": {"d1": {"222": "sent"}, "d2": {"111": "sent"}},
           "last_check": "2026-12-08T09:00:00Z"},
          open(_b_t, "w", encoding="utf-8"))
_r_b = _sp.run([sys.executable, _merge_seen, _b_o, _b_t, _b_m],
               capture_output=True, text=True)
_m_b = json.load(open(_b_m, encoding="utf-8"))
check("T16b rebase seen: both GUID sets survive + seen_at max + "
      "deliveries union",
      _r_b.returncode == 0
      and _m_b["guids"] == ["a", "b", "c"]
      and _m_b["seen_at"]["b"] == "2026-12-08T09:00:00Z"
      and _m_b["seen_at"]["c"] == "1970-01-01T00:00:00Z"
      and _m_b["deliveries"]["d1"] == {"111": "sent", "222": "sent"}
      and _m_b["deliveries"]["d2"] == {"111": "sent"}
      and _m_b["last_check"] == "2026-12-08T09:00:00Z"
      and not os.path.exists(_b_m + ".tmp"), str(_m_b))

# (c) conflict in an unrelated JSON state file — no silent loss:
# bot-state/seen get merged, everything else keeps UPSTREAM (:2:)
# with a loud warning per file; the loop reads lines, not words.
_push = open(os.path.join(SRC, ".github", "scripts", "push-state.sh"),
             encoding="utf-8").read()
check("T16c unrelated-file conflict: upstream kept + loud warning",
      "git show :3:bot-state.json" in _push
      and "git show :2:bot-state.json" in _push
      and "git show :3:seen.json" in _push
      and "git show :2:seen.json" in _push
      and "merge-seen.py" in _push
      and "git checkout --ours" in _push
      and "::warning::push-state:" in _push
      and "keeping upstream version" in _push
      and "while IFS= read -r f" in _push, _push[:200])

# (d) poll handler raises -> dead-letter, offset advances, next update
# still handled; main() --poll exits 1 when any update failed.
_reset_state(state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": None, "last_poll": None})
api_d = FakeAPI()
api_d.updates = [
    {"update_id": 9201, "message": {"chat": {"id": 111}, "text": "/menu"}},
    {"update_id": 9202, "message": {"chat": {"id": 111}, "text": "/boom"}},
    {"update_id": 9203, "message": {"chat": {"id": 111}, "text": "/list"}},
]
api_d.get_updates = lambda offset: api_d.updates
b_d = botmod.Bot(api_d, env={})
_orig_hm_d = b_d.handle_message


def _boom_d(chat_id, text):
    if text == "/boom":
        raise RuntimeError("boom in handler")
    return _orig_hm_d(chat_id, text)


b_d.handle_message = _boom_d
n_d = b_d.poll()
b_d.handle_message = _orig_hm_d
_disk_d = json.load(open(os.path.join(TMP, "bot-state.json"),
                         encoding="utf-8"))
check("T16d1 poll raises: failed_updates recorded, offset advances, "
      "next update handled",
      n_d == 3 and b_d.poll_failures == 1 and b_d.state["offset"] == 9204
      and _disk_d.get("offset") == 9204
      and any(e.get("update_id") == 9202
              for e in _disk_d.get("failed_updates", []))
      and any("المصادر" in s[2] for s in api_d.sent if s[0] == "message"),
      f"n={n_d} failures={b_d.poll_failures} "
      f"failed={_disk_d.get('failed_updates')}")
_reset_state(state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": None, "last_poll": None})
api_d2 = FakeAPI()
api_d2.updates = [
    {"update_id": 9211, "message": {"chat": {"id": 111}, "text": "/boom"}},
]
api_d2.get_updates = lambda offset: api_d2.updates
_orig_botapi = botmod.BotAPI
_orig_hm_cls = botmod.Bot.handle_message
_orig_argv = sys.argv
_had_token = "TELEGRAM_BOT_TOKEN" in os.environ
_orig_token = os.environ.get("TELEGRAM_BOT_TOKEN")


def _boom_cls(self, chat_id, text):
    if text == "/boom":
        raise RuntimeError("boom in handler")
    return _orig_hm_cls(self, chat_id, text)


botmod.BotAPI = lambda token: api_d2
botmod.Bot.handle_message = _boom_cls
os.environ["TELEGRAM_BOT_TOKEN"] = "test-token"
sys.argv = ["bot.py", "--poll"]
try:
    botmod.main()
    _code_d2 = "no-exit"
except SystemExit as _e_d2:
    _code_d2 = _e_d2.code
finally:
    botmod.BotAPI = _orig_botapi
    botmod.Bot.handle_message = _orig_hm_cls
    sys.argv = _orig_argv
    if _had_token:
        os.environ["TELEGRAM_BOT_TOKEN"] = _orig_token
    else:
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
_disk_d2 = json.load(open(os.path.join(TMP, "bot-state.json"),
                          encoding="utf-8"))
check("T16d2 main() --poll exits 1 when an update failed",
      _code_d2 == 1
      and any(e.get("update_id") == 9211
              for e in _disk_d2.get("failed_updates", [])),
      f"code={_code_d2} failed={_disk_d2.get('failed_updates')}")

# (e) process dies after one posted item -> the item stays recorded in
# seen, but the next run re-posts it anyway (seen is record-only now)
# along with the unposted one.
_E_SRC = {"e-src": {"adapter": "generic",
                    "list_url": "https://example.com/",
                    "base": "https://example.com/",
                    "channel_title": "E", "channel_link": "https://example.com/",
                    "channel_desc": "E", "language": "en",
                    "template": "default"}}
_e_items = [
    {"title": "Item One", "link": "https://example.com/item-one",
     "guid": "item-1", "date": "2026-12-07", "views": "",
     "short_desc": "one", "desc": "one", "image": ""},
    {"title": "Item Two", "link": "https://example.com/item-two",
     "guid": "item-2", "date": "2026-12-07", "views": "",
     "short_desc": "two", "desc": "two", "image": ""},
]


class _CrashOnItemAPI(FakeAPI):
    def __init__(self, crash_substr):
        super().__init__()
        self.crash_substr = crash_substr

    def send_message(self, chat_id, text, reply_markup=None):
        if self.crash_substr in text:
            raise RuntimeError("simulated crash posting item 2")
        return super().send_message(chat_id, text, reply_markup)


_reset_state(sources=_E_SRC)
_orig_build_e = gf.build_feed


def _build_e(key, out_path, sources=None):
    return [dict(it) for it in _e_items] if key == "e-src" else []


gf.build_feed = _build_e
try:
    api_e1 = _CrashOnItemAPI("Item Two")
    b_e1 = botmod.Bot(api_e1, env={"TELEGRAM_CHAT_ID": "111"})
    posted_e1 = b_e1.check_and_post()
    _seen_e1 = json.load(open(os.path.join(TMP, "seen.json"),
                              encoding="utf-8"))
    _canon_e1 = {botmod.canonical_link(g)
                 for g in _seen_e1.get("guids", [])}
    api_e2 = FakeAPI()
    b_e2 = botmod.Bot(api_e2, env={"TELEGRAM_CHAT_ID": "111"})
    posted_e2 = b_e2.check_and_post()
    _texts_e2 = [s[2] for s in api_e2.sent if s[0] == "message"]
finally:
    gf.build_feed = _orig_build_e
check("T16e crash after item 1: item 1 persisted (recorded); next run "
      "re-posts both items",
      posted_e1 == 1 and posted_e2 == 2
      and "https://example.com/item-one" in _canon_e1
      and "https://example.com/item-two" not in _canon_e1
      and len(_texts_e2) == 2
      and any("Item One" in t for t in _texts_e2)
      and any("Item Two" in t for t in _texts_e2),
      f"posted1={posted_e1} posted2={posted_e2} sent2={_texts_e2}")

# (f) first target succeeds, second fails -> first target gets NO
# duplicate on the next run; only the failed target is retried.
_F_SRC = {"f-src": {"adapter": "generic",
                    "list_url": "https://example.com/",
                    "base": "https://example.com/",
                    "channel_title": "F", "channel_link": "https://example.com/",
                    "channel_desc": "F", "language": "en",
                    "template": "default"}}
_f_item = {"title": "Only Item", "link": "https://example.com/only-one",
           "guid": "only-1", "date": "2026-12-07", "views": "",
           "short_desc": "only", "desc": "only", "image": ""}


class _ChatFailAPI(FakeAPI):
    def __init__(self, fail_chat):
        super().__init__()
        self.fail_chat = fail_chat

    def send_message(self, chat_id, text, reply_markup=None):
        if chat_id == self.fail_chat:
            raise RuntimeError("target 222 unreachable")
        return super().send_message(chat_id, text, reply_markup)


_reset_state(sources=_F_SRC)
_orig_build_f = gf.build_feed


def _build_f(key, out_path, sources=None):
    return [dict(_f_item)] if key == "f-src" else []


gf.build_feed = _build_f
try:
    api_f1 = _ChatFailAPI(222)
    b_f1 = botmod.Bot(api_f1, env={"TELEGRAM_CHAT_ID": "111",
                                   "ALLOWED_CHAT_IDS": "111,222"})
    posted_f1 = b_f1.check_and_post()
    _seen_f1 = json.load(open(os.path.join(TMP, "seen.json"),
                              encoding="utf-8"))
    _canon_f1 = {botmod.canonical_link(g)
                 for g in _seen_f1.get("guids", [])}
    api_f2 = FakeAPI()
    b_f2 = botmod.Bot(api_f2, env={"TELEGRAM_CHAT_ID": "111",
                                   "ALLOWED_CHAT_IDS": "111,222"})
    posted_f2 = b_f2.check_and_post()
    _sent_f2 = [(s[1], s[2]) for s in api_f2.sent if s[0] == "message"]
    _seen_f2 = json.load(open(os.path.join(TMP, "seen.json"),
                              encoding="utf-8"))
finally:
    gf.build_feed = _orig_build_f
check("T16f first target ok, second fails: no duplicate to first, "
      "retry only to second",
      posted_f1 == 0 and posted_f2 == 1
      and len([s for s in api_f1.sent if s[0] == "message"]) == 1
      and _seen_f1.get("deliveries", {}).get(
          "https://example.com/only-one") == {"111": "sent"}
      and "https://example.com/only-one" not in _canon_f1
      and _sent_f2 == [(222, api_f2.sent[0][2])]
      and "https://example.com/only-one" in
      {botmod.canonical_link(g) for g in _seen_f2.get("guids", [])}
      and "https://example.com/only-one" not in
      _seen_f2.get("deliveries", {}),
      f"posted1={posted_f1} posted2={posted_f2} sent2={_sent_f2}")

# (g) add another section on the same host -> the section-specific
# adapter is selected (comss list.php?c=soft -> adapter comss) and
# the REQUESTED list_url is preserved (not the club URL).
# Day filter (9 Dec 2026): frozen today 2026-12-08 keeps the 5
# recent fixture items (2 from 8 Dec + 3 from 7 Dec), not all 15.
_freeze_cairo(T2_TODAY)
COMSS_SRC = {"adapter": "comss", "base": "https://www.comss.ru/",
             "channel_title": "COMSS", "channel_link": "https://www.comss.ru/list.php?c=club",
             "channel_desc": "COMSS", "language": "ru",
             "list_url": "https://www.comss.ru/list.php?c=club",
             "name": "COMSS", "template": "default"}
_reset_state(sources={"comss-club": COMSS_SRC})
_dec_bytes = open(os.path.join(TMP, "comss-club-dec.html"), "rb").read()
_prev_fetch_g = gf.fetch


def _fetch_g(url, timeout=30):
    if "list.php" in url:
        return _dec_bytes
    return b"<html><head></head><body></body></html>"


gf.fetch = _fetch_g
_orig_pbf_g = botmod.photo_bytes_for
botmod.photo_bytes_for = lambda url, max_side=1280: None
try:
    api_g = FakeAPI()
    b_g = botmod.Bot(api_g, env={})
    b_g.handle_message(111, "/start")
    _g_items, _g_how, _g_feed, _g_ad = b_g.check_url(
        "https://www.comss.ru/list.php?c=soft")
    b_g.handle_message(
        111, "/add https://www.comss.ru/list.php?c=soft Soft Section")
    _srcs_g = json.load(open(os.path.join(TMP, "sources.json"),
                             encoding="utf-8"))
finally:
    gf.fetch = _prev_fetch_g
    botmod.photo_bytes_for = _orig_pbf_g
check("T16g same-host section: comss adapter + requested list_url kept",
      len(_g_items) == 5 and _g_how == "custom-adapter"
      and _g_ad == "comss"
      and _g_feed == "https://www.comss.ru/list.php?c=soft"
      and _srcs_g.get("soft-section", {}).get("adapter") == "comss"
      and _srcs_g.get("soft-section", {}).get("list_url") ==
      "https://www.comss.ru/list.php?c=soft",
      f"how={_g_how} adapter={_g_ad} src={_srcs_g.get('soft-section')}")

# (h) custom-adapter /add -> the registered adapter stays custom
# (giveaway homepage keeps adapter "giveaway", requested list_url).
GW_SRC = {"adapter": "giveaway",
          "list_url": "https://www.giveawayoftheday.com/",
          "base": "https://www.giveawayoftheday.com/",
          "channel_title": "G",
          "channel_link": "https://www.giveawayoftheday.com/",
          "channel_desc": "G", "language": "en", "template": "default"}
_reset_state(sources={"giveaway-day": GW_SRC})
_prev_fetch_h = gf.fetch


def _fetch_h(url, timeout=30):
    if "giveawayoftheday.com" in url:
        return GIVEAWAY_HTML.encode("utf-8")
    return _prev_fetch_h(url, timeout)


gf.fetch = _fetch_h
_orig_pbf_h = botmod.photo_bytes_for
botmod.photo_bytes_for = lambda url, max_side=1280: None
try:
    api_h = FakeAPI()
    b_h = botmod.Bot(api_h, env={})
    b_h.handle_message(111, "/start")
    _h_items, _h_how, _h_feed, _h_ad = b_h.check_url(
        "https://www.giveawayoftheday.com/")
    b_h.handle_message(
        111, "/add https://www.giveawayoftheday.com/ Giveaway Test")
    _srcs_h = json.load(open(os.path.join(TMP, "sources.json"),
                             encoding="utf-8"))
finally:
    gf.fetch = _prev_fetch_h
    botmod.photo_bytes_for = _orig_pbf_h
check("T16h custom-adapter /add stays custom (giveaway)",
      len(_h_items) == 1 and _h_how == "custom-adapter"
      and _h_ad == "giveaway"
      and _h_feed == "https://www.giveawayoftheday.com/"
      and _srcs_h.get("giveaway-test", {}).get("adapter") == "giveaway"
      and _srcs_h.get("giveaway-test", {}).get("list_url") ==
      "https://www.giveawayoftheday.com/",
      f"how={_h_how} adapter={_h_ad} src={_srcs_h.get('giveaway-test')}")

# (i) trial delivery fails -> source stays registered AND existing
# items are seeded (seeding happens BEFORE the trial now).
class _TrialFailAPI(FakeAPI):
    def send_photo(self, chat_id, photo_url, caption):
        raise RuntimeError("photo route down")

    def send_photo_file(self, chat_id, photo_bytes, caption):
        raise RuntimeError("photo upload down")

    def send_message(self, chat_id, text, reply_markup=None):
        if text.startswith("تجربة فورية"):
            raise RuntimeError("trial text down")
        return super().send_message(chat_id, text, reply_markup)


_reset_state(sources={})
_orig_pbf_i = botmod.photo_bytes_for
botmod.photo_bytes_for = lambda url, max_side=1280: None
try:
    api_i = _TrialFailAPI()
    b_i = botmod.Bot(api_i, env={})
    b_i.handle_message(111, "/start")
    b_i.handle_message(111, "/add https://news.example.com/ Trial Fail")
    _srcs_i = json.load(open(os.path.join(TMP, "sources.json"),
                             encoding="utf-8"))
    _seen_i = json.load(open(os.path.join(TMP, "seen.json"),
                             encoding="utf-8"))["guids"]
    _msgs_i = [s[2] for s in api_i.sent if s[0] == "message"]
finally:
    botmod.photo_bytes_for = _orig_pbf_i
check("T16i trial failure: source stays registered + items seeded",
      "trial-fail" in _srcs_i
      and _srcs_i["trial-fail"]["adapter"] == "generic"
      and all(f"https://news.example.com/p{n}" in _seen_i
              for n in (1, 2, 3))
      and any("تعذّر إرسال رسالة التجربة" in m for m in _msgs_i),
      f"src={'trial-fail' in _srcs_i} seen={len(_seen_i)} "
      f"last={_msgs_i[-1][:60] if _msgs_i else '-'}")

# (j) >200 GUIDs end to end via maintenance.main(): the 200 NEWEST
# by seen_at survive, including the alphabetically-early newest one.
_reset_state(sources={})
_v2j = {"guids": list(_guids_251), "seen_at": dict(_seen_at_251),
        "deliveries": {"g-000": {"111": "sent"},
                       "aaa-first": {"111": "sent"}},
        "last_check": "2026-12-08T00:00:00Z"}
_write_json("seen.json", _v2j)
maint.main()
_after_j = json.load(open(os.path.join(TMP, "seen.json"),
                          encoding="utf-8"))
check("T16j maintenance.main prunes >200 to 200 newest by seen_at "
      "(+ pending-delivery guid g-000 protected)",
      len(_after_j["guids"]) == 201
      and "aaa-first" in _after_j["guids"]
      and "g-000" in _after_j["guids"]
      and "g-050" not in _after_j["guids"]
      and "g-051" in _after_j["guids"]
      and set(_after_j["seen_at"]) == set(_after_j["guids"])
      and _after_j["deliveries"] == {"g-000": {"111": "sent"},
                                     "aaa-first": {"111": "sent"}}
      and not os.path.exists(os.path.join(TMP, "seen.json.tmp")),
      f"kept={len(_after_j['guids'])}")

# (k) empty feed vs fetch failure, at the build_feed level.
_K_SRCS = {"k-src": {"adapter": "generic",
                     "list_url": "https://k.example.com/",
                     "base": "https://k.example.com/",
                     "channel_title": "K",
                     "channel_link": "https://k.example.com/",
                     "channel_desc": "K", "language": "en",
                     "template": "default"}}
_k_out = os.path.join(TMP, "k-src.xml")
open(_k_out, "w", encoding="utf-8").write("OLD-CONTENT")
from urllib.error import URLError as _URLError  # noqa: E402
_prev_fetch_k = gf.fetch
gf.fetch = lambda url, timeout=30: (_ for _ in ()).throw(
    _URLError("boom"))
try:
    gf.build_feed("k-src", _k_out, _K_SRCS)
    _k_raised = None
except gf.FeedFetchError:
    _k_raised = "FeedFetchError"
except Exception as _e_k:
    _k_raised = type(_e_k).__name__
finally:
    gf.fetch = _prev_fetch_k
check("T16k1 build_feed raises FeedFetchError on fetch failure, "
      "old XML kept",
      _k_raised == "FeedFetchError"
      and open(_k_out, encoding="utf-8").read() == "OLD-CONTENT",
      f"raised={_k_raised}")
gf.fetch = lambda url, timeout=30: (
    b"<html><body><p>nothing here</p></body></html>")
try:
    _k_empty = gf.build_feed("k-src", _k_out, _K_SRCS)
finally:
    gf.fetch = _prev_fetch_k
check("T16k2 genuine empty feed returns [] and keeps old XML",
      _k_empty == []
      and open(_k_out, encoding="utf-8").read() == "OLD-CONTENT",
      f"returned={_k_empty}")

# (l) Telegram 429 -> retry honours retry_after; ok:false is an error.
from urllib.error import HTTPError as _HTTPError  # noqa: E402


def _make_fake_time(log):
    class _FT:
        @staticmethod
        def sleep(s):
            log.append(s)
    return _FT()


class _Resp429:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_calls_429 = {"n": 0}
_sleeps_429 = []


def _urlopen_429(req, timeout=30):
    _calls_429["n"] += 1
    if _calls_429["n"] == 1:
        body = json.dumps(
            {"ok": False, "error_code": 429,
             "description": "Too Many Requests",
             "parameters": {"retry_after": 2}}).encode("utf-8")
        raise _HTTPError("https://api.telegram.org/botx/sendMessage",
                         429, "Too Many Requests", {}, _io.BytesIO(body))
    return _Resp429(b'{"ok": true, "result": {"message_id": 1}}')


_real_time_l = botmod.time
_orig_urlopen_l = botmod.urlopen
botmod.urlopen = _urlopen_429
botmod.time = _make_fake_time(_sleeps_429)
try:
    _res_429 = botmod.BotAPI("dummy").call(
        "sendMessage", {"chat_id": 1, "text": "hi"})
finally:
    botmod.urlopen = _orig_urlopen_l
    botmod.time = _real_time_l
check("T16l1 Telegram 429 retries honouring retry_after",
      _calls_429["n"] == 2 and _sleeps_429 == [3]
      and _res_429.get("ok") is True,
      f"calls={_calls_429['n']} sleeps={_sleeps_429}")
botmod.urlopen = lambda req, timeout=30: _Resp429(
    b'{"ok": false, "error_code": 403, '
    b'"description": "Forbidden: bot was blocked"}')
try:
    botmod.BotAPI("dummy").call("sendMessage", {"chat_id": 1, "text": "hi"})
    _l2 = "no-raise"
except RuntimeError as _e_l2:
    _l2 = str(_e_l2)
finally:
    botmod.urlopen = _orig_urlopen_l
check("T16l2 HTTP 200 ok:false raises (never treated as delivered)",
      "bot was blocked" in _l2, _l2[:80])
_calls_4293 = {"n": 0}
_sleeps_4293 = []


def _urlopen_4293(req, timeout=30):
    _calls_4293["n"] += 1
    body = json.dumps(
        {"ok": False, "error_code": 429,
         "description": "Too Many Requests",
         "parameters": {"retry_after": 1}}).encode("utf-8")
    raise _HTTPError("https://api.telegram.org/botx/sendMessage",
                     429, "Too Many Requests", {}, _io.BytesIO(body))


botmod.urlopen = _urlopen_4293
botmod.time = _make_fake_time(_sleeps_4293)
try:
    botmod.BotAPI("dummy").call("sendMessage", {"chat_id": 1, "text": "hi"})
    _l3 = "no-raise"
except RuntimeError as _e_l3:
    _l3 = str(_e_l3)
finally:
    botmod.urlopen = _orig_urlopen_l
    botmod.time = _real_time_l
check("T16l3 429 on all 3 attempts raises after 2 backoffs",
      _calls_4293["n"] == 3 and _sleeps_4293 == [2, 2]
      and "HTTP 429" in _l3,
      f"calls={_calls_4293['n']} sleeps={_sleeps_4293}")

# (m) photo upload fails -> "text_fallback"; imageless -> "text".
class _FailPhotoAPI(FakeAPI):
    def send_photo(self, chat_id, photo_url, caption):
        raise RuntimeError("sendPhoto down")

    def send_photo_file(self, chat_id, photo_bytes, caption):
        raise RuntimeError("upload down")


api_m1 = FakeAPI()
check("T16m1 imageless item -> 'text' (normal path)",
      botmod.send_with_photo(api_m1, 111, "", "hello") == "text"
      and api_m1.sent == [("message", 111, "hello")])
_orig_pbf_m = botmod.photo_bytes_for
botmod.photo_bytes_for = lambda url, max_side=1280: None
api_m2 = FakeAPI()
_st_m2 = botmod.send_with_photo(api_m2, 111, "https://example.com/i.jpg",
                                "cap")
botmod.photo_bytes_for = lambda url, max_side=1280: b"\xff\xd8\xffFAKEJPEG"
api_m3 = _FailPhotoAPI()
try:
    _st_m3 = botmod.send_with_photo(api_m3, 111,
                                    "https://example.com/i.jpg", "cap3")
finally:
    botmod.photo_bytes_for = _orig_pbf_m
check("T16m2 photo_bytes None + URL send works -> 'url_photo'",
      _st_m2 == "url_photo" and api_m2.sent[0][0] == "photo")
check("T16m3 both photo routes fail -> 'text_fallback' with text sent",
      _st_m3 == "text_fallback" and ("message", 111, "cap3") in api_m3.sent,
      f"status={_st_m3} sent={api_m3.sent}")

# (n) maximum-length trial message -> final text within the Telegram cap.
_orig_pbf_n = botmod.photo_bytes_for
botmod.photo_bytes_for = lambda url, max_side=1280: None
try:
    api_n = FakeAPI()
    b_n = botmod.Bot(api_n, env={})
    _long = {"title": "Long", "link": "https://news.example.com/p1",
             "date": "2026-12-07", "views": "",
             "desc": "y" * 5000, "short_desc": "y" * 5000,
             "image": "https://nonexistent.invalid/i.jpg"}
    b_n.send_trial(111, _long)
    _cap_n = [s for s in api_n.sent if s[0] == "photo"]
    _long2 = dict(_long)
    _long2["image"] = ""
    b_n.send_trial(111, _long2)
    _msg_n = [s for s in api_n.sent if s[0] == "message"]
finally:
    botmod.photo_bytes_for = _orig_pbf_n
check("T16n1 max-length trial with image stays within 1024 caption cap",
      len(_cap_n) == 1 and len(_cap_n[0][3]) <= 1024
      and _cap_n[0][3].startswith("تجربة فورية"),
      f"len={len(_cap_n[0][3]) if _cap_n else 0}")
check("T16n2 max-length trial without image stays within 4096 cap",
      len(_msg_n) == 1 and len(_msg_n[0][2]) <= 4096
      and _msg_n[0][2].startswith("تجربة فورية"),
      f"len={len(_msg_n[0][2]) if _msg_n else 0}")

# (o) merge-state: pending_cleared + failed_updates union cap.
_o1 = _merge_mod.merge(
    {"pending": {"111": {"kind": "add", "at": "2026-12-08T10:00:00Z"}},
     "pending_cleared": {"111": "2026-12-08T10:30:00Z"}},
    {"pending": {}, "pending_cleared": {}})
check("T16o1 cancelled pending (older than pending_cleared) "
      "does not resurrect",
      "pending" not in _o1, str(_o1))
_o2 = _merge_mod.merge(
    {"pending": {"111": {"kind": "add", "at": "2026-12-08T10:00:00Z"}},
     "pending_cleared": {"111": "2026-12-08T09:00:00Z"}},
    {})
check("T16o2 pending newer than pending_cleared survives",
      _o2.get("pending", {}).get("111", {}).get("kind") == "add",
      str(_o2))
_f_ours = [{"update_id": i, "at": f"2026-12-08T08:{i:02d}:00Z",
            "error": "e"} for i in range(1, 16)]
_f_theirs = [{"update_id": i, "at": f"2026-12-08T08:{i:02d}:00Z",
              "error": "e"} for i in range(11, 26)]
_o3 = _merge_mod.merge({"failed_updates": _f_ours},
                       {"failed_updates": _f_theirs})
_ids_o3 = [e["update_id"] for e in _o3.get("failed_updates", [])]
check("T16o3 failed_updates union capped at 20, newest first, no dups",
      len(_ids_o3) == 20 and _ids_o3 == sorted(_ids_o3, reverse=True)
      and _ids_o3[0] == 25 and _ids_o3[-1] == 6, str(_ids_o3))

# (p) atomic save_json: no .tmp left behind, content intact.
botmod.save_json("seen.json", {"guids": ["atomic-1"], "last_check": None})
_leftovers = [f for f in os.listdir(TMP) if f.endswith(".tmp")]
_content_p = json.load(open(os.path.join(TMP, "seen.json"),
                            encoding="utf-8"))
check("T16p atomic save_json: no .tmp left, content intact",
      _leftovers == []
      and _content_p == {"guids": ["atomic-1"], "last_check": None},
      str(_leftovers))

# (q) build_feed validates XML BEFORE writing; rfc822 failure skips
# pubDate instead of failing the whole feed.
_q_out = os.path.join(TMP, "q-src.xml")
open(_q_out, "w", encoding="utf-8").write("OLD-CONTENT")
_Q_SRCS = {"q-src": {"adapter": "generic",
                     "list_url": "https://q.example.com/",
                     "base": "https://q.example.com/",
                     "channel_title": "Q",
                     "channel_link": "https://q.example.com/",
                     "channel_desc": "Q", "language": "en",
                     "template": "default"}}
_orig_fi_q = gf.fetch_items
_orig_fs_q = gf.ET.fromstring


def _fi_q(key, src, today=None):
    return ([{"title": "Q item", "link": "https://q.example.com/1",
              "date": "2026-12-07", "views": "", "short_desc": "d",
              "desc": "d", "image": ""}], "generic-html")


gf.fetch_items = _fi_q
gf.ET.fromstring = lambda s: (_ for _ in ()).throw(
    ET.ParseError("corrupt"))
try:
    gf.build_feed("q-src", _q_out, _Q_SRCS)
    _q_raised = None
except ET.ParseError:
    _q_raised = "ParseError"
finally:
    gf.fetch_items = _orig_fi_q
    gf.ET.fromstring = _orig_fs_q
check("T16q1 build_feed validates before writing: corrupt XML never "
      "lands on disk",
      _q_raised == "ParseError"
      and open(_q_out, encoding="utf-8").read() == "OLD-CONTENT",
      f"raised={_q_raised}")


def _fi_q2(key, src, today=None):
    return ([{"title": "Bad Date", "link": "https://example.com/bad",
              "date": "2026-13-40", "views": "", "short_desc": "d",
              "desc": "d", "image": ""}], "generic-html")


_prev_fetch_q2 = gf.fetch
gf.fetch_items = _fi_q2
gf.fetch = lambda url, timeout=30: (_ for _ in ()).throw(
    _URLError("no net"))
_q_out2 = os.path.join(TMP, "q2-src.xml")
try:
    _q_items2 = gf.build_feed("q-src", _q_out2, _Q_SRCS)
finally:
    gf.fetch_items = _orig_fi_q
    gf.fetch = _prev_fetch_q2
_q_xml2 = open(_q_out2, encoding="utf-8").read()
check("T16q2 rfc822 failure skips pubDate, feed still valid",
      _q_items2 is not None and len(_q_items2) == 1
      and "<pubDate>" not in _q_xml2
      and ET.fromstring(_q_xml2) is not None, _q_xml2[:120])

# (r) normalize_date rejects impossible dates; rfc822 raises on them.
check("T16r1 normalize_date rejects invalid dates, accepts valid ones",
      gf.normalize_date("2026-99-99") == ""
      and gf.normalize_date("99.99.2026") == ""
      and gf.normalize_date("not a date") == ""
      and gf.normalize_date("") == ""
      and gf.normalize_date("December 7, 2026") == "2026-12-07"
      and gf.normalize_date("2026-12-07T08:00:00Z") == "2026-12-07"
      and gf.rfc822("2026-12-06") == "Sun, 06 Dec 2026 08:00:00 GMT")
try:
    gf.rfc822("2026-13-40")
    _r_bad = False
except ValueError:
    _r_bad = True
check("T16r2 rfc822 raises ValueError on an invalid date", _r_bad)

# (s) poll-watchdog.yml structure.
_wd_path = os.path.join(SRC, ".github", "workflows", "poll-watchdog.yml")
_wd_raw = open(_wd_path, encoding="utf-8").read()
_wd = _yaml.safe_load(_wd_raw)
_wd_on = _wd.get(True, _wd.get("on", {}))
_wd_crons = [s.get("cron") for s in _wd_on.get("schedule", [])]
check("T16s1 watchdog: */10 schedule, 5-min timeout, no commit step",
      _wd_crons == ["*/10 * * * *"]
      and _wd["jobs"]["watchdog"].get("timeout-minutes") == 5
      and "push-state.sh" not in _wd_raw, str(_wd_crons))
check("T16s2 watchdog: 20-min threshold + loop-run guard + rescue "
      "dispatch to bot-poll-loop.yml (live/330/-1), no bot-poll.yml",
      '"$AGE_MIN" -lt 20' in _wd_raw
      and "in_progress" in _wd_raw and "queued" in _wd_raw
      and "bot-poll-loop.yml/runs" in _wd_raw
      and '"$LAST_END_MIN" -lt 10' in _wd_raw
      and '"$OLDEST_MIN" -gt 400' in _wd_raw
      and "gh workflow run bot-poll-loop.yml" in _wd_raw
      and "-f mode=live -f max_minutes=330 -f chain_budget=-1" in _wd_raw
      and "bot-poll.yml" not in _wd_raw
      # actionlint runs shellcheck on the run block: no unquoted
      # word-splitting (SC2086 killed CI run 48438217239 once).
      and "set -- $PARSED" not in _wd_raw)

# (s2) Claude corrections (10 Dec 2026): step 2 (A2 catch-up) must
# run even when step 1 exits 1 — GitHub skips a step with no `if:`
# after a failure, so step 2 needs `if: always()`; and the rescue
# dispatch target must exist in the repo (that would have caught
# the original 422 on the deleted bot-poll.yml for free).
_wd_steps = _wd["jobs"]["watchdog"].get("steps", [])
_wd_step2 = [s for s in _wd_steps
             if s.get("name") == "Catch up a missed check window"]
_wd_step1 = [s for s in _wd_steps
             if s.get("name") == "Check last poll and restart if stale"]
check("T16s3 watchdog step 2 has if: always() (runs even when step 1 "
      "exits 1); rescue target bot-poll-loop.yml exists in repo",
      len(_wd_step2) == 1 and _wd_step2[0].get("if") == "always()"
      and len(_wd_step1) == 1
      and os.path.exists(os.path.join(
          SRC, ".github", "workflows", "bot-poll-loop.yml"))
      and "gh workflow run bot-poll-loop.yml" in _wd_raw)

# (t) /status counts UNIQUE seen items (canonicalised) and shows
# last_check_attempt / failed_updates count when present.
_reset_state(
    seen={"guids": ["https://example.com/p/1",
                    "https://example.com/p/1/",
                    "https://example.com/p/2?utm_source=x",
                    "https://example.com/p/2",
                    "https://example.com/p/3"],
          "last_check": "2026-12-08T06:00:00Z",
          "last_check_attempt": "2026-12-08T08:30:00Z"},
    state={"offset": 0, "allowed_chat_ids": [],
           "last_check": "2026-12-08T06:00:00Z", "last_poll": None,
           "last_check_attempt": "2026-12-08T08:30:00Z",
           "failed_updates": [{"update_id": 1,
                               "at": "2026-12-08T08:00:00Z",
                               "error": "boom"}]})
api_t = FakeAPI()
b_t = botmod.Bot(api_t, env={})
b_t.handle_message(111, "/start")
b_t.handle_message(111, "/status")
_st = [s for s in api_t.sent if s[0] == "message"][-1][2]
check("T16t /status counts UNIQUE seen + shows last attempt + failures",
      "بوستات مبعوتة قبل كده: 3" in _st
      and "آخر محاولة فحص: 2026-12-08T08:30:00Z" in _st
      and "تحديثات فاشلة مسجلة: 1" in _st, _st)

# (u) check_url 4-tuples for the plain paths (rss-feed / generic-html).
# Day filter (9 Dec 2026): the sample feed is dated 2026-12-06/07,
# so the frozen clock goes back to 2026-12-07 for the rss-feed leg.
_freeze_cairo(T4_TODAY)
api_u = FakeAPI()
b_u = botmod.Bot(api_u, env={})
_u_items, _u_how, _u_feed, _u_ad = b_u.check_url(
    "https://feed.example.com/feed.xml")
check("T16u1 check_url rss-feed: 4-tuple (items, how, feed_url, None)",
      _u_how == "rss-feed" and len(_u_items) == 2
      and _u_feed == "https://feed.example.com/feed.xml"
      and _u_ad is None, f"how={_u_how} feed={_u_feed} ad={_u_ad}")
_u2_items, _u2_how, _u2_feed, _u2_ad = b_u.check_url(
    "https://news.example.com/")
check("T16u2 check_url generic: 4-tuple (items, generic-html, None, None)",
      _u2_how == "generic-html" and len(_u2_items) == 3
      and _u2_feed is None and _u2_ad is None,
      f"how={_u2_how} n={len(_u2_items)}")

# (v) empty feed vs fetch failure, at the check_and_post level:
# failure -> check_failures + last_check NOT advanced + main() exit 1;
# genuine empty -> success, last_check advances, main() exit 0.
_V_SRC = {"v-src": {"adapter": "generic",
                    "list_url": "https://v.example.com/",
                    "base": "https://v.example.com/",
                    "channel_title": "V",
                    "channel_link": "https://v.example.com/",
                    "channel_desc": "V", "language": "en",
                    "template": "default"}}
_reset_state(sources=_V_SRC,
             seen={"guids": [], "last_check": "2026-12-01T00:00:00Z"},
             state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": "2026-12-01T00:00:00Z",
                    "last_poll": None})
_orig_build_v = gf.build_feed


def _build_v_fail(key, out_path, sources=None):
    raise gf.FeedFetchError(
        "fetch failed for https://v.example.com/: boom")


gf.build_feed = _build_v_fail
try:
    b_v = botmod.Bot(FakeAPI(), env={"TELEGRAM_CHAT_ID": "111"})
    _posted_v = b_v.check_and_post()
finally:
    gf.build_feed = _orig_build_v
_disk_v = json.load(open(os.path.join(TMP, "bot-state.json"),
                         encoding="utf-8"))
_seen_v = json.load(open(os.path.join(TMP, "seen.json"),
                         encoding="utf-8"))
check("T16v1 fetch failure: check_failures set, last_check NOT "
      "advanced, attempt recorded",
      _posted_v == 0 and b_v.check_failures == ["v-src"]
      and _disk_v.get("last_check") == "2026-12-01T00:00:00Z"
      and _disk_v.get("last_check_attempt") not in (
          None, "2026-12-01T00:00:00Z")
      and _seen_v.get("last_check") == "2026-12-01T00:00:00Z",
      f"failures={b_v.check_failures} "
      f"last_check={_disk_v.get('last_check')}")
_orig_argv_v = sys.argv
_had_tok_v = "TELEGRAM_BOT_TOKEN" in os.environ
_orig_tok_v = os.environ.get("TELEGRAM_BOT_TOKEN")
# M1: token present here so exit 1 is attributable to the source
# failure, not to the missing token.
os.environ["TELEGRAM_BOT_TOKEN"] = "test-token"
gf.build_feed = _build_v_fail
sys.argv = ["bot.py", "--check"]
try:
    botmod.main()
    _code_v1 = "no-exit"
except SystemExit as _e_v1:
    _code_v1 = _e_v1.code
finally:
    gf.build_feed = _orig_build_v
    sys.argv = _orig_argv_v
    if _had_tok_v:
        os.environ["TELEGRAM_BOT_TOKEN"] = _orig_tok_v
    else:
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
check("T16v2 main() --check exits 1 when a source fails",
      _code_v1 == 1, f"code={_code_v1}")
_reset_state(sources=_V_SRC,
             seen={"guids": [], "last_check": "2026-12-01T00:00:00Z"},
             state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": "2026-12-01T00:00:00Z",
                    "last_poll": None})
gf.build_feed = lambda key, out_path, sources=None: []
# M1: a missing token is now a fatal check failure, so the genuine
# empty-feed success path needs a token (target comes from the state
# allowed_chat_ids [111] set above) to be testable at all.
os.environ["TELEGRAM_BOT_TOKEN"] = "test-token"
sys.argv = ["bot.py", "--check"]
try:
    botmod.main()
    _code_v3 = "no-exit"
except SystemExit as _e_v3:
    _code_v3 = _e_v3.code
finally:
    gf.build_feed = _orig_build_v
    sys.argv = _orig_argv_v
    if _had_tok_v:
        os.environ["TELEGRAM_BOT_TOKEN"] = _orig_tok_v
    else:
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
_disk_v3 = json.load(open(os.path.join(TMP, "bot-state.json"),
                          encoding="utf-8"))
check("T16v3 genuine empty feed: main() exits 0, last_check advances",
      _code_v3 == "no-exit"
      and _disk_v3.get("last_check") not in (
          None, "2026-12-01T00:00:00Z"),
      f"code={_code_v3} last_check={_disk_v3.get('last_check')}")

# (w) M1 (9 Dec 2026): a check that cannot deliver is a FATAL check
# failure — missing token / no target chat / any failed intended send
# lands in check_failures, exits nonzero, and does NOT advance
# last_check (last_check_attempt still advances). A text fallback
# that SUCCEEDS is not a failure. All hermetic: stubbed build_feed,
# FakeAPI variants, no live fetches.
_W_SRC = {"w-src": {"adapter": "generic",
                    "list_url": "https://example.com/",
                    "base": "https://example.com/",
                    "channel_title": "W", "channel_link": "https://example.com/",
                    "channel_desc": "W", "language": "en",
                    "template": "default"}}
_w_items = [
    {"title": "Item One", "link": "https://example.com/item-one",
     "guid": "item-1", "date": "2026-12-07", "views": "",
     "short_desc": "one", "desc": "one", "image": ""},
    {"title": "Item Two", "link": "https://example.com/item-two",
     "guid": "item-2", "date": "2026-12-07", "views": "",
     "short_desc": "two", "desc": "two", "image": ""},
]
_w_sentinel = "2026-12-01T00:00:00Z"


def _disk_w():
    return (json.load(open(os.path.join(TMP, "bot-state.json"),
                           encoding="utf-8")),
            json.load(open(os.path.join(TMP, "seen.json"),
                           encoding="utf-8")))


_orig_build_w = gf.build_feed


def _build_w(key, out_path, sources=None):
    return [dict(it) for it in _w_items] if key == "w-src" else []


# w1: missing token (api None, target exists) -> fatal.
_reset_state(sources=_W_SRC,
             seen={"guids": [], "last_check": _w_sentinel},
             state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": _w_sentinel, "last_poll": None})
gf.build_feed = _build_w
try:
    b_w1 = botmod.Bot(None, env={})
    _posted_w1 = b_w1.check_and_post()
finally:
    gf.build_feed = _orig_build_w
_disk_w1, _seen_w1 = _disk_w()
check("T16w1 M1 missing token: fatal failure, last_check NOT advanced",
      _posted_w1 == 0 and b_w1.check_failures == ["telegram-token"]
      and _disk_w1.get("last_check") == _w_sentinel
      and _disk_w1.get("last_check_attempt") not in (None, _w_sentinel)
      and _seen_w1.get("guids", []) == [],
      f"posted={_posted_w1} failures={b_w1.check_failures} "
      f"last_check={_disk_w1.get('last_check')}")
_reset_state(sources=_W_SRC,
             seen={"guids": [], "last_check": _w_sentinel},
             state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": _w_sentinel, "last_poll": None})
_orig_argv_w1 = sys.argv
_had_tok_w1 = "TELEGRAM_BOT_TOKEN" in os.environ
_orig_tok_w1 = os.environ.get("TELEGRAM_BOT_TOKEN")
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
gf.build_feed = _build_w
sys.argv = ["bot.py", "--check"]
try:
    botmod.main()
    _code_w1 = "no-exit"
except SystemExit as _e_w1:
    _code_w1 = _e_w1.code
finally:
    gf.build_feed = _orig_build_w
    sys.argv = _orig_argv_w1
    if _had_tok_w1:
        os.environ["TELEGRAM_BOT_TOKEN"] = _orig_tok_w1
    else:
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
_disk_w1b, _seen_w1b = _disk_w()
check("T16w1b M1 main() --check with no token exits 1, last_check kept",
      _code_w1 == 1 and _disk_w1b.get("last_check") == _w_sentinel,
      f"code={_code_w1} last_check={_disk_w1b.get('last_check')}")

# w2: no target chat (api present, nobody to send to) -> fatal.
_reset_state(sources=_W_SRC,
             seen={"guids": [], "last_check": _w_sentinel},
             state={"offset": 0, "allowed_chat_ids": [],
                    "last_check": _w_sentinel, "last_poll": None})
gf.build_feed = _build_w
try:
    api_w2 = FakeAPI()
    b_w2 = botmod.Bot(api_w2, env={})
    _posted_w2 = b_w2.check_and_post()
finally:
    gf.build_feed = _orig_build_w
_disk_w2, _seen_w2 = _disk_w()
check("T16w2 M1 no target chat: fatal failure, nothing sent, "
      "last_check NOT advanced",
      _posted_w2 == 0 and b_w2.check_failures == ["telegram-target"]
      and api_w2.sent == []
      and _disk_w2.get("last_check") == _w_sentinel
      and _disk_w2.get("last_check_attempt") not in (None, _w_sentinel),
      f"posted={_posted_w2} failures={b_w2.check_failures} "
      f"sent={api_w2.sent}")
_reset_state(sources=_W_SRC,
             seen={"guids": [], "last_check": _w_sentinel},
             state={"offset": 0, "allowed_chat_ids": [],
                    "last_check": _w_sentinel, "last_poll": None})
_orig_argv_w2 = sys.argv
_had_tok_w2 = "TELEGRAM_BOT_TOKEN" in os.environ
_orig_tok_w2 = os.environ.get("TELEGRAM_BOT_TOKEN")
_had_chat_w2 = "TELEGRAM_CHAT_ID" in os.environ
_orig_chat_w2 = os.environ.get("TELEGRAM_CHAT_ID")
os.environ["TELEGRAM_BOT_TOKEN"] = "test-token"
os.environ.pop("TELEGRAM_CHAT_ID", None)
gf.build_feed = _build_w
sys.argv = ["bot.py", "--check"]
try:
    botmod.main()
    _code_w2 = "no-exit"
except SystemExit as _e_w2:
    _code_w2 = _e_w2.code
finally:
    gf.build_feed = _orig_build_w
    sys.argv = _orig_argv_w2
    if _had_tok_w2:
        os.environ["TELEGRAM_BOT_TOKEN"] = _orig_tok_w2
    else:
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
    if _had_chat_w2:
        os.environ["TELEGRAM_CHAT_ID"] = _orig_chat_w2
    else:
        os.environ.pop("TELEGRAM_CHAT_ID", None)
_disk_w2b, _seen_w2b = _disk_w()
check("T16w2b M1 main() --check with token but no target exits 1",
      _code_w2 == 1 and _disk_w2b.get("last_check") == _w_sentinel,
      f"code={_code_w2} last_check={_disk_w2b.get('last_check')}")

# w3: one item's send fails on every route, the other succeeds.
_reset_state(sources=_W_SRC,
             seen={"guids": [], "last_check": _w_sentinel},
             state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": _w_sentinel, "last_poll": None})
gf.build_feed = _build_w
try:
    api_w3 = _CrashOnItemAPI("Item Two")
    b_w3 = botmod.Bot(api_w3, env={"TELEGRAM_CHAT_ID": "111"})
    _posted_w3 = b_w3.check_and_post()
finally:
    gf.build_feed = _orig_build_w
_disk_w3, _seen_w3 = _disk_w()
_canon_w3 = {botmod.canonical_link(g) for g in _seen_w3.get("guids", [])}
check("T16w3 M1 one send fails: failure recorded, last_check NOT "
      "advanced, good item kept, failed item stays pending",
      _posted_w3 == 1 and b_w3.check_failures == ["telegram"]
      and _disk_w3.get("last_check") == _w_sentinel
      and _disk_w3.get("last_check_attempt") not in (None, _w_sentinel)
      and "https://example.com/item-one" in _canon_w3
      and "https://example.com/item-two" not in _canon_w3
      and _seen_w3.get("deliveries", {}).get(
          "https://example.com/item-two") == {}
      and len([s for s in api_w3.sent if s[0] == "message"]) == 1,
      f"posted={_posted_w3} failures={b_w3.check_failures} "
      f"sent={api_w3.sent}")
_reset_state(sources=_W_SRC,
             seen={"guids": [], "last_check": _w_sentinel},
             state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": _w_sentinel, "last_poll": None})
_orig_api_w3 = botmod.BotAPI
_orig_argv_w3 = sys.argv
_had_tok_w3 = "TELEGRAM_BOT_TOKEN" in os.environ
_orig_tok_w3 = os.environ.get("TELEGRAM_BOT_TOKEN")
os.environ["TELEGRAM_BOT_TOKEN"] = "test-token"
botmod.BotAPI = lambda token: _CrashOnItemAPI("Item Two")
gf.build_feed = _build_w
sys.argv = ["bot.py", "--check"]
try:
    botmod.main()
    _code_w3 = "no-exit"
except SystemExit as _e_w3:
    _code_w3 = _e_w3.code
finally:
    gf.build_feed = _orig_build_w
    botmod.BotAPI = _orig_api_w3
    sys.argv = _orig_argv_w3
    if _had_tok_w3:
        os.environ["TELEGRAM_BOT_TOKEN"] = _orig_tok_w3
    else:
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
_disk_w3b, _seen_w3b = _disk_w()
check("T16w3b M1 main() --check exits 1 when one send fails",
      _code_w3 == 1 and _disk_w3b.get("last_check") == _w_sentinel,
      f"code={_code_w3} last_check={_disk_w3b.get('last_check')}")

# w4: both photo routes fail but the text send succeeds -> SUCCESS,
# no failure recorded, last_check advances.
_w_img_item = {"title": "Photo Item",
               "link": "https://example.com/photo-one",
               "guid": "photo-1", "date": "2026-12-07", "views": "",
               "short_desc": "pic", "desc": "pic",
               "image": "https://example.com/i.jpg"}
_reset_state(sources=_W_SRC,
             seen={"guids": [], "last_check": _w_sentinel},
             state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": _w_sentinel, "last_poll": None})
_orig_build_w4 = gf.build_feed
_orig_pbf_w4 = botmod.photo_bytes_for
gf.build_feed = (lambda key, out_path, sources=None:
                 [dict(_w_img_item)] if key == "w-src" else [])
botmod.photo_bytes_for = lambda url, max_side=1280: b"\xff\xd8\xffFAKEJPEG"
try:
    api_w4 = _FailPhotoAPI()
    b_w4 = botmod.Bot(api_w4, env={"TELEGRAM_CHAT_ID": "111"})
    _posted_w4 = b_w4.check_and_post()
finally:
    gf.build_feed = _orig_build_w4
    botmod.photo_bytes_for = _orig_pbf_w4
_disk_w4, _seen_w4 = _disk_w()
check("T16w4 M1 text fallback success: no failure, last_check advances",
      _posted_w4 == 1 and b_w4.check_failures == []
      and _disk_w4.get("last_check") not in (None, _w_sentinel)
      and len(api_w4.sent) == 1 and api_w4.sent[0][0] == "message"
      and "Photo Item" in api_w4.sent[0][2],
      f"posted={_posted_w4} failures={b_w4.check_failures} "
      f"last_check={_disk_w4.get('last_check')} sent={api_w4.sent}")

# w5: missing token + genuinely empty feed is STILL fatal (the empty
# feed success path must not bypass M1).
_reset_state(sources=_W_SRC,
             seen={"guids": [], "last_check": _w_sentinel},
             state={"offset": 0, "allowed_chat_ids": [111],
                    "last_check": _w_sentinel, "last_poll": None})
gf.build_feed = lambda key, out_path, sources=None: []
try:
    b_w5 = botmod.Bot(None, env={})
    _posted_w5 = b_w5.check_and_post()
finally:
    gf.build_feed = _orig_build_w
_disk_w5, _seen_w5 = _disk_w()
check("T16w5 M1 missing token + empty feed: still fatal, last_check kept",
      _posted_w5 == 0 and b_w5.check_failures == ["telegram-token"]
      and _disk_w5.get("last_check") == _w_sentinel,
      f"posted={_posted_w5} failures={b_w5.check_failures} "
      f"last_check={_disk_w5.get('last_check')}")

# ------------------------------------------------------------------ T17
# Behavioral tests for the fix round (Claude fixes #2-#6): the
# production scripts under .github/scripts, run for real with stubbed
# `date` / `gh` / `curl` — never the YAML text, never the live API.
import subprocess as _sp
import calendar as _calendar

_STUBBIN = os.path.join(TMP, "stubbin")
os.makedirs(_STUBBIN, exist_ok=True)


def _write_exec(name, text):
    p = os.path.join(_STUBBIN, name)
    open(p, "w", encoding="utf-8").write(text)
    os.chmod(p, 0o755)
    return p


# Fake `date`: a fixed UTC clock. -d invocations delegate to the real
# date (epoch -> calendar date conversion); anything else delegates too.
_write_exec("date", """#!/usr/bin/env bash
case "$*" in
  *-d*) exec /bin/date "$@" ;;
esac
for a in "$@"; do
  case "$a" in
    +%Y-%m-%d) echo "${FAKE_DATE:-2026-12-09}"; exit 0 ;;
    +%H:%M) echo "${FAKE_TIME:-08:35}"; exit 0 ;;
    +%s) echo "${FAKE_EPOCH:-1765264500}"; exit 0 ;;
  esac
done
exec /bin/date "$@"
""")

# Fake `gh`: `run list` prints a canned runs JSON file; `workflow run`
# fails the first $STUB_GH_FAIL_FIRST calls (stderr included, so tests
# can assert it is logged verbatim) and logs every invocation.
_write_exec("gh", """#!/usr/bin/env bash
echo "gh $*" >> "${STUB_GH_LOG:-/tmp/t17-gh.log}"
if [ "$1" = "run" ] && [ "$2" = "list" ]; then
  if [ "${STUB_GH_LIST_FAIL:-0}" = "1" ]; then
    echo "fake gh: list failed (stub)" >&2
    exit 1
  fi
  cat "${STUB_GH_RUNS_FILE:-/dev/null}"
  exit 0
fi
if [ "$1" = "workflow" ] && [ "$2" = "run" ]; then
  n=0
  [ -f "${STUB_GH_COUNT_FILE:-/dev/null}" ] \\
    && n="$(cat "${STUB_GH_COUNT_FILE}")"
  n=$((n + 1))
  echo "$n" > "${STUB_GH_COUNT_FILE}"
  if [ "$n" -le "${STUB_GH_FAIL_FIRST:-0}" ]; then
    echo "fake gh error: API rate limit exceeded for user ID (stub)" >&2
    exit 1
  fi
  exit 0
fi
echo "stub gh: unexpected args: $*" >&2
exit 1
""")

# Fake `curl`: logs the call; fails only when STUB_CURL_FAIL=1.
_write_exec("curl", """#!/usr/bin/env bash
echo "curl $*" >> "${STUB_CURL_LOG:-/tmp/t17-curl.log}"
if [ "${STUB_CURL_FAIL:-0}" = "1" ]; then exit 1; fi
exit 0
""")


def _stub_env(extra=None):
    env = dict(os.environ)
    env["PATH"] = _STUBBIN + os.pathsep + env.get("PATH", "")
    env["GITHUB_REPOSITORY"] = "test/test"
    env["DISPATCH_RETRY_DELAY"] = "0"
    env["FAKE_DATE"] = "2026-12-09"
    env["FAKE_TIME"] = "08:35"
    if extra:
        env.update(extra)
    return env


def _run_sh(script, args=None, cwd=None, env_extra=None):
    return _sp.run(
        ["bash", os.path.join(SRC, ".github", "scripts", script)]
        + (args or []),
        cwd=cwd or TMP, env=_stub_env(env_extra),
        capture_output=True, text=True, timeout=60)


def _run_sh_out(cmd, env_extra=None):
    # Run a bash -c snippet with window.sh sourced (function tests).
    return _sp.run(
        ["bash", "-c",
         "source " + os.path.join(SRC, ".github", "scripts", "window.sh")
         + "; " + cmd],
        cwd=TMP, env=_stub_env(env_extra),
        capture_output=True, text=True, timeout=60)


def _marker_cwd(key=None):
    d = tempfile.mkdtemp(prefix="rss-t17-", dir=TMP)
    os.makedirs(os.path.join(d, ".github"), exist_ok=True)
    if key is not None:
        open(os.path.join(d, ".github", "last-check-completed"),
             "w", encoding="utf-8").write(key + "\n")
    return d


def _gh_fresh(runs=None, fail_first=0, list_fail=False):
    runs_file = os.path.join(
        tempfile.mkdtemp(prefix="rss-t17-", dir=TMP), "runs.json")
    json.dump(runs if runs is not None else [],
              open(runs_file, "w", encoding="utf-8"))
    d = tempfile.mkdtemp(prefix="rss-t17-", dir=TMP)
    log = os.path.join(d, "gh.log")
    count = os.path.join(d, "gh.count")
    curl_log = os.path.join(d, "curl.log")
    env = {"STUB_GH_RUNS_FILE": runs_file,
           "STUB_GH_LOG": log,
           "STUB_GH_COUNT_FILE": count,
           "STUB_CURL_LOG": curl_log,
           "STUB_GH_FAIL_FIRST": str(fail_first),
           "STUB_GH_LIST_FAIL": "1" if list_fail else "0"}
    return env, log, count, curl_log


def _gh_calls(log):
    try:
        return open(log, encoding="utf-8").read()
    except OSError:
        return ""


def _gh_dispatch_count(count_file):
    try:
        return int(open(count_file, encoding="utf-8").read().strip())
    except (OSError, ValueError):
        return 0


# T17a: window_key_from_hm boundaries (weak-guard replacement for the
# old static T15g3: the mapping is now executed, not substring-matched).
_hm_cases = [("06:00", "2026-12-09-06"), ("06:14", "2026-12-09-06"),
             ("06:15", ""), ("08:30", "2026-12-09-08"),
             ("08:44", "2026-12-09-08"), ("08:45", ""),
             ("18:00", "2026-12-09-18"), ("18:14", "2026-12-09-18"),
             ("18:15", ""), ("12:00", "")]
_hm_ok = True
for _hm, _want in _hm_cases:
    _r = _run_sh_out(f'window_key_from_hm "{_hm}"')
    if _r.stdout.strip() != _want or _r.returncode != 0:
        _hm_ok = False
check("T17a window_key_from_hm: 06:00/06:14, 08:30/08:44, 18:00/18:14 dispatch; edges do not",
      _hm_ok, str(_hm_cases))

# T17b: window_key_from_cron ("0 6"->-06, "30 8"->-08, "0 18"->-18).
_cron_cases = [("0 6", "2026-12-09-06"), ("30 8", "2026-12-09-08"),
               ("0 18", "2026-12-09-18"), ("0 6 * * *", "2026-12-09-06"),
               ("30 8 * * *", "2026-12-09-08"),
               ("0 18 * * *", "2026-12-09-18"), ("0 7", ""),
               ("*/5 * * * *", "")]
_cron_ok = True
for _cr, _want in _cron_cases:
    _r = _run_sh_out(f'window_key_from_cron "{_cr}"')
    if _r.stdout.strip() != _want or _r.returncode != 0:
        _cron_ok = False
check("T17b window_key_from_cron maps the three crons, rejects the rest",
      _cron_ok, str(_cron_cases))

# T17c: dispatch, HM 08:35 + stale marker -> dispatches once with the
# window_key input, and NEVER writes the marker.
_env, _log, _count, _curl = _gh_fresh()
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("dispatch-check.sh", cwd=_d, env_extra=_env)
_marker_after = open(os.path.join(
    _d, ".github", "last-check-completed"), encoding="utf-8").read()
check("T17c dispatch 08:35 + stale marker: dispatches once, marker untouched",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 1
      and "window_key=2026-12-09-08" in _gh_calls(_log)
      and _marker_after.strip() == "2026-12-09-06",
      f"rc={_r.returncode} out={_r.stdout.strip()[:160]}")

# T17d: dispatch, fresh marker -> skip, no gh workflow run call.
_env, _log, _count, _curl = _gh_fresh()
_d = _marker_cwd("2026-12-09-08")
_r = _run_sh("dispatch-check.sh", cwd=_d, env_extra=_env)
check("T17d dispatch 08:35 + fresh marker: skips, no dispatch",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 0
      and "already completed" in _r.stdout, _r.stdout.strip()[:120])

# T17e: dispatch, marker from a LATER window -> skip (>= rule).
_env, _log, _count, _curl = _gh_fresh()
_d = _marker_cwd("2026-12-09-18")
_r = _run_sh("dispatch-check.sh", cwd=_d, env_extra=_env)
check("T17e dispatch: marker newer than key also skips",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 0)

# T17f: dispatch, malformed marker -> fail open, dispatches.
_env, _log, _count, _curl = _gh_fresh()
_d = _marker_cwd("garbage")
_r = _run_sh("dispatch-check.sh", cwd=_d, env_extra=_env)
check("T17f dispatch: malformed marker is ignored, dispatches",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 1
      and "malformed" in _r.stdout, _r.stdout.strip()[:120])

# T17g: dispatch, check queued/in progress -> skip; runs-list API
# failure -> dispatch proceeds anyway.
_env, _log, _count, _curl = _gh_fresh(
    runs=[{"status": "queued", "conclusion": None,
           "createdAt": "2026-12-09T08:31:00Z"}])
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("dispatch-check.sh", cwd=_d, env_extra=_env)
check("T17g1 dispatch: queued check-feeds run suppresses dispatch",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 0)
_env, _log, _count, _curl = _gh_fresh(list_fail=True)
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("dispatch-check.sh", cwd=_d, env_extra=_env)
check("T17g2 dispatch: runs-list API failure still dispatches",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 1)

# T17h: dispatch retries (A1) — 2 failures then success exits 0 with
# gh's stderr printed verbatim; 3 failures exits 1 after 3 attempts.
_env, _log, _count, _curl = _gh_fresh(fail_first=2)
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("dispatch-check.sh", cwd=_d, env_extra=_env)
check("T17h1 dispatch: 2 failures then success, stderr logged verbatim",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 3
      and "API rate limit exceeded for user ID (stub)" in _r.stdout,
      f"rc={_r.returncode}")
_env, _log, _count, _curl = _gh_fresh(fail_first=3)
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("dispatch-check.sh", cwd=_d, env_extra=_env)
check("T17h2 dispatch: 3 failures exits 1 after 3 attempts",
      _r.returncode == 1 and _gh_dispatch_count(_count) == 3,
      f"rc={_r.returncode}")

# T17i: check-gate (B1) — cron-derived keys, marker >= key skips,
# manual runs ungated without input, malformed input ignored.
def _gate(event, schedule="", input_key="", marker=None):
    d = _marker_cwd(marker)
    out_file = os.path.join(d, "gh-output.txt")
    env = {"GATE_EVENT_NAME": event,
           "GATE_EVENT_SCHEDULE": schedule,
           "GATE_INPUT_WINDOW_KEY": input_key,
           "GITHUB_OUTPUT": out_file}
    r = _run_sh("check-gate.sh", cwd=d, env_extra=env)
    vals = {}
    try:
        for line in open(out_file, encoding="utf-8"):
            k, _, v = line.strip().partition("=")
            vals[k] = v
    except OSError:
        pass
    return r.returncode, vals.get("skip"), vals.get("window_key"), r.stdout


_i1 = _gate("schedule", "30 8 * * *", marker="2026-12-09-08")
check("T17i1 gate: schedule 30 8 + fresh marker skips",
      _i1[:3] == (0, "true", "2026-12-09-08"), str(_i1[:3]))
check("T17i2 gate: schedule 30 8 + stale marker runs",
      _gate("schedule", "30 8 * * *", marker="2026-12-09-06")[1:3] ==
      ("false", "2026-12-09-08"))
check("T17i3 gate: schedule 0 6 + no marker runs",
      _gate("schedule", "0 6 * * *")[1:3] == ("false", "2026-12-09-06"))
check("T17i4 gate: manual run without window_key runs ungated",
      _gate("workflow_dispatch")[1:3] == ("false", ""))
check("T17i5 gate: manual run with window_key + fresh marker skips",
      _gate("workflow_dispatch", input_key="2026-12-09-18",
            marker="2026-12-09-18")[1:3] == ("true", "2026-12-09-18"))
check("T17i6 gate: manual run with malformed window_key runs ungated",
      _gate("workflow_dispatch", input_key="banana")[1:3] == ("false", ""))
check("T17i7 gate: unrecognised cron runs ungated (late-cron backup)",
      _gate("schedule", "0 7 * * *")[1:3] == ("false", ""))

# T17j-m: watchdog recovery (A2). Fake clock 2026-12-09 09:05 UTC:
# most recent window is 08:30 (age 35 min, inside the ~6h limit).
_WD_EPOCH = _calendar.timegm((2026, 12, 9, 9, 5, 0, 0, 0, 0))
_WD_ENV = {"FAKE_DATE": "2026-12-09", "FAKE_TIME": "09:05",
           "FAKE_EPOCH": str(_WD_EPOCH)}


def _wd_extra(env):
    merged = dict(_WD_ENV)
    merged.update(env)
    return merged


_env, _log, _count, _curl = _gh_fresh()
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("watchdog-recover.sh", cwd=_d,
             env_extra=_wd_extra(_env))
check("T17j watchdog: missed 08:30 window (35 min old) is dispatched",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 1
      and "window_key=2026-12-09-08" in _gh_calls(_log),
      f"rc={_r.returncode} out={_r.stdout.strip()[:160]}")
_env, _log, _count, _curl = _gh_fresh()
_d = _marker_cwd("2026-12-09-08")
_r = _run_sh("watchdog-recover.sh", cwd=_d,
             env_extra=_wd_extra(_env))
check("T17k watchdog: completed window is not re-dispatched",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 0)
_env, _log, _count, _curl = _gh_fresh(
    runs=[{"status": "completed", "conclusion": "failure",
           "createdAt": "2026-12-09T08:35:00Z"},
          {"status": "completed", "conclusion": "failure",
           "createdAt": "2026-12-09T08:50:00Z"}])
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("watchdog-recover.sh", cwd=_d,
             env_extra=_wd_extra(dict(
                 _env, TELEGRAM_BOT_TOKEN="tok123",
                 TELEGRAM_CHAT_ID="111")))
_curl_log = open(_curl, encoding="utf-8").read() if os.path.exists(
    _curl) else ""
check("T17l watchdog: 2 failures since window start -> no dispatch, Telegram alert sent",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 0
      and "sendMessage" in _curl_log
      and "2026-12-09-08" in _curl_log,
      f"rc={_r.returncode} curl={_curl_log[:160]}")
_env, _log, _count, _curl = _gh_fresh(
    runs=[{"status": "completed", "conclusion": "failure",
           "createdAt": "2026-12-09T08:35:00Z"}])
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("watchdog-recover.sh", cwd=_d,
             env_extra=_wd_extra(_env))
check("T17m1 watchdog: 1 failure (below cap) still dispatches",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 1)
_env, _log, _count, _curl = _gh_fresh(
    runs=[{"status": "in_progress", "conclusion": None,
           "createdAt": "2026-12-09T08:35:00Z"}])
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("watchdog-recover.sh", cwd=_d,
             env_extra=_wd_extra(_env))
check("T17m2 watchdog: in-progress check suppresses recovery",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 0)
_env, _log, _count, _curl = _gh_fresh(list_fail=True)
_d = _marker_cwd("2026-12-09-06")
_r = _run_sh("watchdog-recover.sh", cwd=_d,
             env_extra=_wd_extra(_env))
check("T17m3 watchdog: runs-list API failure -> NO dispatch, exit 0 (retry next run)",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 0)
# Too old: fake clock 2026-12-10 01:00 UTC, most recent window is
# 2026-12-09-18, age 7h > 6h.
_env, _log, _count, _curl = _gh_fresh()
_d = _marker_cwd("2026-12-09-06")
_old_env = {"FAKE_DATE": "2026-12-10", "FAKE_TIME": "01:00",
            "FAKE_EPOCH": str(_calendar.timegm(
                (2026, 12, 10, 1, 0, 0, 0, 0, 0)))}
_r = _run_sh("watchdog-recover.sh", cwd=_d,
             env_extra=dict(_env, **_old_env))
check("T17n watchdog: window older than ~6h is not recovered",
      _r.returncode == 0 and _gh_dispatch_count(_count) == 0)

# T17o: push-state.sh marker merge (B2) — rebase conflict, newest
# VALID window string wins; a malformed side never wins. Built with a
# local bare remote so no network is involved.
def _push_state_merge(ours_marker, theirs_marker):
    base = tempfile.mkdtemp(prefix="rss-t17-ps-", dir=TMP)
    bare = os.path.join(base, "origin.git")
    _sp.run(["git", "init", "--bare", "-q", bare], check=True,
            capture_output=True)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    seed = os.path.join(base, "seed")
    _sp.run(["git", "init", "-q", "-b", "main", seed], check=True,
            capture_output=True)
    _sp.run(["git", "-C", seed, "remote", "add", "origin", bare],
            check=True, capture_output=True)
    os.makedirs(os.path.join(seed, ".github"), exist_ok=True)
    open(os.path.join(seed, ".github", "last-check-completed"),
         "w", encoding="utf-8").write("2026-12-08-18\n")
    open(os.path.join(seed, "bot-state.json"),
         "w", encoding="utf-8").write('{"offset": 1}\n')
    open(os.path.join(seed, "seen.json"),
         "w", encoding="utf-8").write('{"guids": []}\n')
    _sp.run(["git", "-C", seed, "add", "-A"], check=True,
            capture_output=True, env=env)
    _sp.run(["git", "-C", seed, "commit", "-q", "-m", "seed"],
            check=True, capture_output=True, env=env)
    _sp.run(["git", "-C", seed, "push", "-q", "origin", "main"],
            check=True, capture_output=True, env=env)
    work = os.path.join(base, "work")
    _sp.run(["git", "clone", "-q", "-b", "main", bare, work], check=True,
            capture_output=True, env=env)
    open(os.path.join(work, ".github", "last-check-completed"),
         "w", encoding="utf-8").write(ours_marker + "\n")
    _sp.run(["git", "-C", work, "add", "-A"], check=True,
            capture_output=True, env=env)
    _sp.run(["git", "-C", work, "commit", "-q", "-m", "ours"],
            check=True, capture_output=True, env=env)
    other = os.path.join(base, "other")
    _sp.run(["git", "clone", "-q", "-b", "main", bare, other], check=True,
            capture_output=True, env=env)
    open(os.path.join(other, ".github", "last-check-completed"),
         "w", encoding="utf-8").write(theirs_marker + "\n")
    _sp.run(["git", "-C", other, "add", "-A"], check=True,
            capture_output=True, env=env)
    _sp.run(["git", "-C", other, "commit", "-q", "-m", "theirs"],
            check=True, capture_output=True, env=env)
    _sp.run(["git", "-C", other, "push", "-q", "origin", "main"],
            check=True, capture_output=True, env=env)
    # Uncommitted seen.json change so push-state.sh has something to
    # commit (it exits early on a clean tree); the marker conflict
    # then fires on `git pull --rebase origin main`.
    open(os.path.join(work, "seen.json"),
         "w", encoding="utf-8").write('{"guids": ["x"]}\n')
    r = _sp.run(["bash", os.path.join(
        SRC, ".github", "scripts", "push-state.sh"),
        "test marker merge"], cwd=work, env=_stub_env(),
        capture_output=True, text=True, timeout=60)
    merged = open(os.path.join(work, ".github", "last-check-completed"),
                  encoding="utf-8").read().strip()
    return r.returncode, merged, r.stdout + r.stderr


_rc, _merged, _out = _push_state_merge(
    "2026-12-09-08", "2026-12-09-06")
check("T17o1 push-state: marker conflict, newest valid wins",
      _rc == 0 and _merged == "2026-12-09-08",
      f"rc={_rc} merged={_merged}")
_rc, _merged, _out = _push_state_merge("garbage", "2026-12-09-06")
check("T17o2 push-state: malformed ours loses to valid theirs",
      _rc == 0 and _merged == "2026-12-09-06",
      f"rc={_rc} merged={_merged}")

# T17p: workflow structure — watchdog has its own concurrency group,
# check-feeds has the window_key input + a success-gated record step,
# the old bot-poll dispatch step is gone with the file, CI +
# requirements exist.
_wd = _yaml.safe_load(open(os.path.join(
    SRC, ".github", "workflows", "poll-watchdog.yml"),
    encoding="utf-8").read())
_cf = _yaml.safe_load(open(os.path.join(
    SRC, ".github", "workflows", "check-feeds.yml"),
    encoding="utf-8").read())
_cf_steps = _cf["jobs"]["check"]["steps"]
_record = [s for s in _cf_steps
           if s.get("name") == "Record completed window"]
# T17p3 (محدَّث — خطوة الـ dispatch دي كانت في bot-poll.yml واتحذفت
# معاه): مفيش ووركفلو باقي فيه خطوة "Dispatch check-feeds in window"؛
# الـ catch-up بتاع النوافذ الفايتة بقى في watchdog-recover.sh
# (step 2 في poll-watchdog.yml).
_dispatch = [s for (d, _), j in zip(_wf.values(),
                                    ("check", "maintenance"))
             for s in _job_steps(d, j)
             if s.get("name") == "Dispatch check-feeds in window"]
_req = open(os.path.join(SRC, "requirements.txt"),
            encoding="utf-8").read()
check("T17p1 watchdog has its own concurrency group, never cancelled",
      _wd.get("concurrency", {}).get("group") == "poll-watchdog"
      and _wd.get("concurrency", {}).get("cancel-in-progress") is False)
check("T17p2 check-feeds: optional window_key input + success-gated record step",
      "window_key" in (_cf.get(True, _cf.get("on", {}))
                       .get("workflow_dispatch", {}).get("inputs", {}))
      and len(_record) == 1
      and "success()" in str(_record[0].get("if", ""))
      and "last-check-completed" in _record[0].get("run", ""))
check("T17p3 old bot-poll dispatch step is gone with the file (no "
      "workflow dispatches check-feeds in-window anymore)",
      len(_dispatch) == 0)
check("T17p4 CI workflow + requirements.txt (pyyaml, Pillow) exist",
      os.path.exists(os.path.join(
          SRC, ".github", "workflows", "ci.yml"))
      and "pyyaml" in _req and "Pillow" in _req)

# ------------------------------------------------------------------ T18
# Day filter (9 Dec 2026): only today + yesterday survive, in both
# the comss path (fetch_items) and the feed path (parse_feed_xml);
# the miraxd mirror source is gone from sources.json.
from datetime import datetime as _dt18, timezone as _tz18

T18_TODAY = date(2026, 12, 9)


def _t18_item(day):
    return {"link": f"https://example.com/{day or 'nodate'}",
            "title": f"Item {day}", "date": day or "",
            "views": "", "short_desc": "x"}


_t18_items = [_t18_item("2026-12-09"), _t18_item("2026-12-08"),
              _t18_item("2026-12-07"), _t18_item("2026-12-10"),
              _t18_item(None)]
_t18_kept = gf.filter_recent_items(_t18_items, today=T18_TODAY)
check("T18a filter keeps today + yesterday only",
      [i["date"] for i in _t18_kept] == ["2026-12-09", "2026-12-08"],
      str([i["date"] for i in _t18_kept]))
check("T18b filter drops 2-days-ago, future-dated and undated",
      len(_t18_kept) == 2
      and all(i["date"] not in ("2026-12-07", "2026-12-10", "")
              for i in _t18_kept))
# Cairo boundary: 00:30 in Cairo on 9 Dec is 22:30 UTC on 8 Dec —
# the Cairo calendar day is still 9 Dec, so a 9 Dec item is kept.
# (Uses the saved REAL cairo_today: the suite froze gf.cairo_today
# for T4–T16u, so the module attribute ignores its argument here.)
check("T18c cairo_today at 00:30 Cairo = 2026-12-09",
      _REAL_CAIRO_TODAY(_dt18(2026, 12, 8, 22, 30, tzinfo=_tz18.utc))
      == date(2026, 12, 9))
check("T18d item dated 2026-12-09 kept at the Cairo boundary",
      gf.filter_recent_items(
          [_t18_item("2026-12-09")],
          today=_REAL_CAIRO_TODAY(
              _dt18(2026, 12, 8, 22, 30, tzinfo=_tz18.utc)))
      != [])
# Feed path: the same window applies inside parse_feed_xml.
_t18_feed = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>T18</title>
<item><title>Today</title><link>https://example.com/today</link>
<pubDate>Wed, 09 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>Yesterday</title><link>https://example.com/yday</link>
<pubDate>Tue, 08 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>Old</title><link>https://example.com/old</link>
<pubDate>Mon, 07 Dec 2026 08:00:00 GMT</pubDate></item>
</channel></rss>"""
_t18_parsed = gf.parse_feed_xml(_t18_feed, "https://example.com/",
                                today=T18_TODAY)
check("T18e parse_feed_xml keeps today + yesterday, drops older",
      [i["title"] for i in _t18_parsed] == ["Today", "Yesterday"],
      str([i["title"] for i in _t18_parsed]))
# Mirror removal: the "source" entry is gone from sources.json.
_t18_srcs = json.load(open(os.path.join(SRC, "sources.json"),
                           encoding="utf-8"))
check("T18f mirror source removed from sources.json",
      "source" not in _t18_srcs
      and set(_t18_srcs) == {"comss-club", "giveaway-day"},
      str(sorted(_t18_srcs)))
# Restore the real Cairo clock (the suite froze it for T4–T16u).
gf.cairo_today = _REAL_CAIRO_TODAY

# ------------------------------------------------------------------ T19
# زرار الاختيارات الدائم (Phase A3): CHOICES_KB بيتبعت في /start
# وفي /preview، ونصه بيتوجّه لنفس قايمة /menu. الأزرار المضمّنة
# بتفضل محتوى القايمة — مفيش حاجة اتشالت منها.
# بذرة صريحة: اختبارات قبل كده صفّرت المصادر، و/preview محتاج عنصر.
_reset_state(sources=json.load(
    open(os.path.join(SRC, "sources.json"), encoding="utf-8")))
shutil.copy(os.path.join(SRC, "comss-club.xml"),
            os.path.join(TMP, "comss-club.xml"))
_CKB = botmod.CHOICES_KB
api19 = FakeAPI()
b19 = botmod.Bot(api19, env={})
b19.handle_message(111, "/start")
check("T19a /start installs the persistent choices button + menu last",
      any(len(s) == 4 and s[3] == _CKB for s in api19.sent
          if s[0] == "message")
      and set(_menu_data(_msgs(api19)[-1])) == MENU_ALL,
      str([s[3] for s in api19.sent if len(s) == 4][:2]))
b19.handle_message(111, "/preview")
check("T19b /preview attaches CHOICES_KB to the preview photo",
      api19.sent[-1][0] == "photo_file"
      and len(api19.sent[-1]) == 5
      and api19.sent[-1][4] == _CKB,
      str(api19.sent[-1])[:120])
# send_with_photo بكل مساراته مع reply_markup.
api19b = FakeAPI()
botmod.send_with_photo(api19b, 111, "", "نص بلا صورة",
                       reply_markup=_CKB)
check("T19c1 send_with_photo no-image route carries CHOICES_KB",
      api19b.sent[-1] == ("message", 111, "نص بلا صورة", _CKB))
botmod.send_with_photo(api19b, 111, "https://example.com/i.jpg", "كابشن",
                       reply_markup=_CKB)
check("T19c2 send_with_photo file-upload route carries CHOICES_KB",
      api19b.sent[-1][0] == "photo_file"
      and len(api19b.sent[-1]) == 5
      and api19b.sent[-1][4] == _CKB)
_orig_pbf19 = botmod.photo_bytes_for
botmod.photo_bytes_for = lambda url, max_side=1280: None
try:
    botmod.send_with_photo(api19b, 111, "https://example.com/i.jpg",
                           "كابشن", reply_markup=_CKB)
finally:
    botmod.photo_bytes_for = _orig_pbf19
check("T19c3 send_with_photo URL route carries CHOICES_KB",
      api19b.sent[-1] == ("photo", 111, "https://example.com/i.jpg",
                          "كابشن", _CKB))
# نص الزرار بيتوجّه لقايمة /menu، وبيكنسل أي حالة انتظار.
b19._set_pending(111, "add")
_n19_before = len(api19.sent)
b19.handle_message(111, "📋 الاختيارات")
check("T19d choices text opens the menu + clears pending",
      set(_menu_data(_msgs(api19)[-1])) == MENU_ALL
      and b19._pending(111) is None
      and len(api19.sent) == _n19_before + 1)
_n19b_before = len(api19.sent)
b19.handle_message(222, "📋 الاختيارات")
check("T19e choices text ignored for non-allowed chat",
      len(api19.sent) == _n19b_before)
# من غير reply_markup: نفس الشكل القديم بالظبط — إثبات إن النشر
# بتاع check-feeds متأثّرش (post_item / send_with_photo من غير الوسيط
# الجديد بيبعتوا زي الأول تماماً).
api19c = FakeAPI()
botmod.send_with_photo(api19c, 111, "", "نص عادي")
botmod.send_with_photo(api19c, 111, "https://example.com/i.jpg", "كابشن")
check("T19f no reply_markup = old shapes exactly (check-feeds safe)",
      api19c.sent[0] == ("message", 111, "نص عادي")
      and api19c.sent[1][0] == "photo_file"
      and len(api19c.sent[1]) == 4
      and api19c.sent[1][2][:3] == b"\xff\xd8\xff"
      and api19c.sent[1][3] == "كابشن")
_orig_pbf19f = botmod.photo_bytes_for
botmod.photo_bytes_for = lambda url, max_side=1280: None
try:
    botmod.send_with_photo(api19c, 111, "https://example.com/i.jpg",
                           "كابشن")
finally:
    botmod.photo_bytes_for = _orig_pbf19f
check("T19g no reply_markup URL route = old 4-tuple shape",
      api19c.sent[-1] == ("photo", 111, "https://example.com/i.jpg",
                          "كابشن"))
# الشكل الحقيقي على السلك: send_photo_file بيحط reply_markup كجزء
# multipart JSON، وsend_photo بيحطه في JSON — ومن غيره مفيش أثر ليه.
class _CapResp19:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b'{"ok": true, "result": {}}'


_cap19 = {}
_orig_urlopen19 = botmod.urlopen


def _fake_urlopen19(req, timeout=60):
    _cap19["body"] = req.data
    return _CapResp19()


botmod.urlopen = _fake_urlopen19
try:
    _api19w = botmod.BotAPI("test-token")
    _api19w.send_photo_file(111, b"\xff\xd8\xff", "cap",
                            reply_markup=_CKB)
    _body19 = _cap19["body"].decode("utf-8", "ignore")
    _with19 = ('name="reply_markup"' in _body19
               and '"keyboard"' in _body19
               and "الاختيارات" in _body19
               and 'name="photo"' in _body19)
    _api19w.send_photo_file(111, b"\xff\xd8\xff", "cap")
    _body19b = _cap19["body"].decode("utf-8", "ignore")
    _without19 = "reply_markup" not in _body19b
    _calls19 = []
    _api19w.call = (lambda method, params:
                    _calls19.append((method, params)) or {"ok": True})
    _api19w.send_photo(111, "https://x/y.jpg", "cap",
                       reply_markup=_CKB)
    _json_with19 = (_calls19[-1][1].get("reply_markup") == _CKB)
    _api19w.send_photo(111, "https://x/y.jpg", "cap")
    _json_without19 = "reply_markup" not in _calls19[-1][1]
finally:
    botmod.urlopen = _orig_urlopen19
check("T19h real BotAPI wire format: reply_markup sent iff given",
      _with19 and _without19 and _json_with19 and _json_without19)

# ------------------------------------------------------------------ T20
# Phase B (PREPARE ONLY): long-poll loop + local-file state + answer-first.
# (b) answer-first was already in place since 5fd2829 (answer before the
# is_allowed gate and all dispatch, try/except) — proved here, not
# re-changed. The loop is dormant: no workflow invokes it (T20g).

# (أ) حلقة الـ long-poll: بتجيب بتايم أوت 30، بتتعامل مع كل تحديث
# بنفس _handle_update() بتاع الـ poll الأحادي، وبتحفظ الـ offset بعد
# كل تحديث، وبتقف بعد max_rounds — والـ state بيروح للملف المحلي بس.
class _LoopAPI(FakeAPI):
    def __init__(self, batches):
        super().__init__()
        self.batches = list(batches)
        self.timeouts = []

    def get_updates(self, offset, timeout=0):
        self.timeouts.append(timeout)
        if self.batches:
            return self.batches.pop(0)
        return []


_loop_state20 = os.path.join(TMP, "loop-state.json")
with open(_loop_state20, "w", encoding="utf-8") as fh:
    json.dump({"offset": 7001, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
_tracked20_before = open(os.path.join(TMP, "bot-state.json"),
                         "rb").read()
api_loop = _LoopAPI([
    [{"update_id": 7001,
      "message": {"chat": {"id": 111}, "text": "/menu"}},
     {"update_id": 7002, "callback_query": _cb("pc7002", "menu:status")}],
    [],
    [],
])
b_loop = botmod.Bot(api_loop, env={}, state_file=_loop_state20)
n_loop = b_loop.poll_loop(max_rounds=3)
_loop_disk = json.load(open(_loop_state20, encoding="utf-8"))
_tracked20_after = open(os.path.join(TMP, "bot-state.json"),
                        "rb").read()
check("T20a loop handles batch then empties, timeout=30, exits",
      n_loop == 2 and b_loop.state["offset"] == 7003
      and api_loop.timeouts == [30, 30, 30]
      and ("callback", "pc7002", None) in api_loop.sent
      and any("القايمة الرئيسية" in s[2] for s in api_loop.sent
              if s[0] == "message"))
check("T20a2 loop offset persisted to the LOCAL file only",
      _loop_disk.get("offset") == 7003
      and _tracked20_before == _tracked20_after,
      f"local={_loop_disk.get('offset')} tracked_unchanged="
      f"{_tracked20_before == _tracked20_after}")

# (ب) جولة جلب فاشلة: بتتسجّل وبتتعاد بعد 30 ثانية، مش بتقتل الحلقة.
class _FlakyLoopAPI(FakeAPI):
    def __init__(self):
        super().__init__()
        self.n = 0

    def get_updates(self, offset, timeout=0):
        self.n += 1
        if self.n == 1:
            raise RuntimeError("network down")
        if self.n == 2:
            return [{"update_id": 7101,
                     "message": {"chat": {"id": 111}, "text": "/list"}}]
        return []


_loop_state20b = os.path.join(TMP, "loop-state-b.json")
with open(_loop_state20b, "w", encoding="utf-8") as fh:
    json.dump({"offset": 7101, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
api_flaky = _FlakyLoopAPI()
b_flaky = botmod.Bot(api_flaky, env={}, state_file=_loop_state20b)
_sleeps20 = []
_orig_sleep20 = botmod.time.sleep
botmod.time.sleep = lambda s: _sleeps20.append(s)
try:
    n_flaky = b_flaky.poll_loop(max_rounds=3)
finally:
    botmod.time.sleep = _orig_sleep20
_loop_disk20b = json.load(open(_loop_state20b, encoding="utf-8"))
check("T20b failed fetch round logged + retried after 30s, loop continues",
      n_flaky == 1 and _sleeps20 == [30]
      and _loop_disk20b.get("offset") == 7102
      and any("comss-club" in s[2] for s in api_flaky.sent
              if s[0] == "message"))

# (ج) answer-first: الإجابة بتتسجّل قبل الـ dispatch حتى لو الـ dispatch
# بيضرب — وغلط الإجابة نفسه مش بيمنع الـ dispatch.
api_ord = FakeAPI()
b_ord = botmod.Bot(api_ord, env={})
b_ord.state["allowed_chat_ids"] = [111]
_orig_list20 = b_ord.cmd_list


def _raising_list20(chat_id):
    api_ord.sent.append(("dispatch", chat_id))
    raise ValueError("dispatch boom")


b_ord.cmd_list = _raising_list20
_raised20 = None
try:
    b_ord.handle_callback(_cb("c-ord", "menu:list"))
except ValueError as e:
    _raised20 = e
finally:
    b_ord.cmd_list = _orig_list20
_cb_idx20 = api_ord.sent.index(("callback", "c-ord", None))
_dp_idx20 = api_ord.sent.index(("dispatch", 111))
check("T20c answer recorded BEFORE dispatch even when dispatch raises",
      _raised20 is not None and _cb_idx20 < _dp_idx20)


class _OldAnswerAPI(FakeAPI):
    def answer_callback_query(self, callback_query_id, text=None):
        raise RuntimeError("Bad Request: query is too old")


api_old = _OldAnswerAPI()
b_old = botmod.Bot(api_old, env={})
b_old.state["allowed_chat_ids"] = [111]
b_old.handle_callback(_cb("c-old", "menu:list"))
check("T20d answer error does not block dispatch (list still sent)",
      any(s[0] == "message" and "comss-club" in s[2]
          for s in api_old.sent))

# (د) الـ state backend: الافتراضي لسه bot-state.json بتاع الريبو،
# والـ loop بيتحلّ لملف محلي (BOT_STATE_FILE أو bot-state.local.json)
# والملف ده gitignored.
b_def = botmod.Bot(FakeAPI(), env={})
check("T20e1 default Bot state path is the repo bot-state.json",
      b_def.state_file is None
      and b_def._state_path() == os.path.join(botmod.BASE_DIR,
                                              "bot-state.json"))
check("T20e2 loop state resolves: env override wins, else local file",
      botmod.resolve_loop_state_file(
          {"BOT_STATE_FILE": "/tmp/x/state.json"}) == "/tmp/x/state.json"
      and botmod.resolve_loop_state_file({}) == os.path.join(
          botmod.BASE_DIR, "bot-state.local.json"))
_gitignore20 = open(os.path.join(SRC, ".gitignore"),
                    encoding="utf-8").read()
check("T20e3 bot-state.local.json is gitignored",
      "bot-state.local.json" in _gitignore20)

# (هـ) الـ poll الأحادي لسه بينده get_updates(offset) من غير تايم أوت —
# ستَب بمعامل واحد بس هيضرب TypeError لو اتبعت تايم أوت — والـ state
# بتاع الـ loop-bot بيروح للملف المحلي، والـ default-bot بيكتب
# bot-state.json زي قبل بالظبط.
class _OneArgAPI(FakeAPI):
    def __init__(self, first_id):
        super().__init__()
        self.first_id = first_id
        self.seen_offsets = []

    def get_updates(self, offset):
        self.seen_offsets.append(offset)
        return [{"update_id": self.first_id,
                 "message": {"chat": {"id": 111}, "text": "/list"}}]


_loop_state20c = os.path.join(TMP, "loop-state-c.json")
with open(_loop_state20c, "w", encoding="utf-8") as fh:
    json.dump({"offset": 7201, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
_tracked20c_before = open(os.path.join(TMP, "bot-state.json"),
                          "rb").read()
api_one_loop = _OneArgAPI(7201)
b_one_loop = botmod.Bot(api_one_loop, env={},
                        state_file=_loop_state20c)
_type_err20 = None
try:
    n_one_loop = b_one_loop.poll()
except TypeError as e:
    _type_err20 = e
    n_one_loop = -1
_loop_disk20c = json.load(open(_loop_state20c, encoding="utf-8"))
_tracked20c_after = open(os.path.join(TMP, "bot-state.json"),
                         "rb").read()
check("T20f1 one-shot poll on a loop Bot: no timeout passed, state local",
      _type_err20 is None and n_one_loop == 1
      and api_one_loop.seen_offsets == [7201]
      and _loop_disk20c.get("offset") == 7202
      and _tracked20c_before == _tracked20c_after)
api_one_def = _OneArgAPI(7301)
b_one_def = botmod.Bot(api_one_def, env={})
b_one_def.state["offset"] = 7301
b_one_def.state["allowed_chat_ids"] = [111]
n_one_def = b_one_def.poll()
_disk_def20 = json.load(open(os.path.join(TMP, "bot-state.json"),
                             encoding="utf-8"))
check("T20f2 default Bot one-shot poll still writes bot-state.json",
      n_one_def == 1 and _disk_def20.get("offset") == 7302)

# (و) السكون: bot-poll.yml اتحذف في الـ cutover — مفيش ووركفلو
# بينادي --poll (one-shot) خالص؛ الـ poller الوحيد هو
# bot-poll-loop.yml اللي بينادي --poll-loop.
_wf20_raw = {}
for _fn in sorted(os.listdir(os.path.join(SRC, ".github", "workflows"))):
    if _fn.endswith(".yml"):
        _wf20_raw[_fn] = open(os.path.join(
            SRC, ".github", "workflows", _fn), encoding="utf-8").read()
_bot_src20 = open(os.path.join(SRC, "bot.py"), encoding="utf-8").read()
check("T20g bot-poll.yml deleted; no workflow runs one-shot --poll, "
      "only bot-poll-loop.yml runs --poll-loop",
      not os.path.exists(os.path.join(
          SRC, ".github", "workflows", "bot-poll.yml"))
      and not any(re.search(r"bot\.py --poll(?!-loop)", raw)
                  for raw in _wf20_raw.values())
      and "bot.py --poll-loop" in open(os.path.join(
          SRC, ".github", "scripts", "run-poll-loop.sh"),
          encoding="utf-8").read())
check("T20g2 poll_loop() has exactly one call site (--poll-loop in main, with max_minutes)",
      _bot_src20.count(".poll_loop(") == 1
      and '"--poll-loop"' in _bot_src20
      and "bot.poll_loop(max_minutes=max_minutes)" in _bot_src20)

botmod.PACE_SECONDS = 1.0  # restore

# ------------------------------------------------------------------ T21
# Phase 4 stale-tap tolerance: NO production change — handle_callback
# already wraps the answer in try/except (bot.py, since 5fd2829) and
# dispatches anyway. These checks lock that behaviour in, in the exact
# failure shape BotAPI.call raises for an ok:false 400
# ("Telegram answerCallbackQuery failed: Bad Request: query is too
# old ..."), plus a non-stale answer failure and the normal path.

class _StaleAnswerAPI(FakeAPI):
    def answer_callback_query(self, callback_query_id, text=None):
        raise RuntimeError(
            "Telegram answerCallbackQuery failed: Bad Request: query "
            "is too old and cannot be answered")


api_stale21 = _StaleAnswerAPI()
b_stale21 = botmod.Bot(api_stale21, env={})
b_stale21.state["allowed_chat_ids"] = [111]
_raised21a = None
try:
    b_stale21.handle_callback(_cb("c-stale21", "menu:list"))
except Exception as e:
    _raised21a = e
check("T21a stale 'query is too old' (production raise shape) -> "
      "action still runs, no exception escapes",
      _raised21a is None
      and any(s[0] == "message" and "comss-club" in s[2]
              for s in api_stale21.sent))


class _NetFailAnswerAPI(FakeAPI):
    def answer_callback_query(self, callback_query_id, text=None):
        raise RuntimeError(
            "Telegram answerCallbackQuery failed: "
            "<urlopen error timed out>")


api_net21 = _NetFailAnswerAPI()
b_net21 = botmod.Bot(api_net21, env={})
b_net21.state["allowed_chat_ids"] = [111]
_raised21b = None
try:
    b_net21.handle_callback(_cb("c-net21", "menu:status"))
except Exception as e:
    _raised21b = e
check("T21b other answer failure (network-style) -> action still runs",
      _raised21b is None
      and any(s[0] == "message" for s in api_net21.sent))

api_ok21 = FakeAPI()
b_ok21 = botmod.Bot(api_ok21, env={})
b_ok21.state["allowed_chat_ids"] = [111]
b_ok21.handle_callback(_cb("c-ok21", "menu:list"))
check("T21c normal path unchanged: answer recorded, then dispatch runs",
      ("callback", "c-ok21", None) in api_ok21.sent
      and api_ok21.sent.index(("callback", "c-ok21", None))
      < [i for i, s in enumerate(api_ok21.sent)
         if s[0] == "message" and "comss-club" in s[2]][0])

_bot_src21 = open(os.path.join(SRC, "bot.py"), encoding="utf-8").read()
_post_slice21 = _bot_src21.split("def post_item(")[1].split(
    "def canonical_link(")[0]
_check_slice21 = _bot_src21.split('elif mode == "--check":')[1].split(
    'elif mode == "--poll-loop":')[0]
check("T21d check-feeds path untouched: post_item has no callback refs, "
      "handle_callback/answer_callback_query each have exactly one "
      "call site, --check calls only check_and_post()",
      "callback" not in _post_slice21.lower()
      and _bot_src21.count("handle_callback") == 2
      and _bot_src21.count("answer_callback_query") == 2
      and "check_and_post()" in _check_slice21
      and "handle_callback" not in _check_slice21
      and ".poll()" not in _check_slice21)

# ------------------------------------------------------------------ T22
# Chained 6h poll loop (9 Dec 2026): max_minutes bound, SIGTERM graceful
# stop, TELEGRAM_API_BASE_URL override for the trial stub, dormant
# workflow structure, chain script (stub gh), sync script + run script
# against local git remotes. Hermetic: loopback stub server, stub gh,
# local bare git remote — no live Telegram, no network.

# (أ) max_minutes=0 بيوقف قبل أول جولة أصلاً، من غير أي getUpdates.
class _CountingLoopAPI22(FakeAPI):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def get_updates(self, offset, timeout=0):
        self.calls += 1
        return []


_loop_state22a = os.path.join(TMP, "loop-state-22a.json")
with open(_loop_state22a, "w", encoding="utf-8") as fh:
    json.dump({"offset": 8001, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
api_mm0 = _CountingLoopAPI22()
b_mm0 = botmod.Bot(api_mm0, env={}, state_file=_loop_state22a)
n_mm0 = b_mm0.poll_loop(max_rounds=100, max_minutes=0)
check("T22a max_minutes=0 stops before the first round, no fetch",
      n_mm0 == 0 and api_mm0.calls == 0)

# (ب) ساعة مزيّفة: جولة واحدة بتعدّي 61 ثانية، فحد الدقيقة الواحدة
# بيوقف الحلقة بعد الجولة دي.
_loop_state22b = os.path.join(TMP, "loop-state-22b.json")
with open(_loop_state22b, "w", encoding="utf-8") as fh:
    json.dump({"offset": 8011, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
api_mm = _LoopAPI([[], [], [], []])
b_mm = botmod.Bot(api_mm, env={}, state_file=_loop_state22b)
_clock22 = [0.0]
_orig_mono22 = botmod.time.monotonic
botmod.time.monotonic = lambda: _clock22[0]
_orig_gu22 = api_mm.get_updates


def _ticking_gu22(offset, timeout=0):
    _clock22[0] += 61.0
    return _orig_gu22(offset, timeout)


api_mm.get_updates = _ticking_gu22
try:
    n_mm = b_mm.poll_loop(max_minutes=1)
finally:
    botmod.time.monotonic = _orig_mono22
check("T22b max_minutes=1 with a faked clock stops after ~60s of rounds",
      n_mm == 0 and api_mm.timeouts == [30])

# (ج) SIGTERM أثناء جولة: الحلقة بتخلّص الجولة وبتخرج نظيف،
# والـ handlers القديمة بترجع زي ما كانت.
_prev_term22 = signal.getsignal(signal.SIGTERM)
_prev_int22 = signal.getsignal(signal.SIGINT)


class _SigtermAPI22(FakeAPI):
    def __init__(self):
        super().__init__()
        self.n = 0

    def get_updates(self, offset, timeout=0):
        self.n += 1
        if self.n == 1:
            os.kill(os.getpid(), signal.SIGTERM)
        return []


_loop_state22c = os.path.join(TMP, "loop-state-22c.json")
with open(_loop_state22c, "w", encoding="utf-8") as fh:
    json.dump({"offset": 8021, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
api_sig = _SigtermAPI22()
b_sig = botmod.Bot(api_sig, env={}, state_file=_loop_state22c)
n_sig = b_sig.poll_loop()
check("T22c SIGTERM stops the loop cleanly after the current round, "
      "handlers restored",
      n_sig == 0 and api_sig.n == 1
      and signal.getsignal(signal.SIGTERM) == _prev_term22
      and signal.getsignal(signal.SIGINT) == _prev_int22)

# (د) TELEGRAM_API_BASE_URL: الـ BotAPI الحقيقي بيكلم الـ stub بتاع
# الريبو نفسه (loopback) وبيستقبل التحديث المجهز، ومن غير المتغير
# بيرجع لـ api.telegram.org.
import importlib.util as _ilu22
from http.server import ThreadingHTTPServer as _THS22
_stub_spec22 = _ilu22.spec_from_file_location(
    "stub_telegram22",
    os.path.join(SRC, ".github/scripts/stub-telegram.py"))
_stub22 = _ilu22.module_from_spec(_stub_spec22)
_stub_spec22.loader.exec_module(_stub22)
_stub22.STATE.get_updates_calls = 0
_stub22.STATE.sent = []
_srv22 = _THS22(("127.0.0.1", 0), _stub22.Handler)
_srv_thread22 = threading.Thread(target=_srv22.serve_forever, daemon=True)
_srv_thread22.start()
_stub_port22 = _srv22.server_address[1]
_prev_base22 = os.environ.get("TELEGRAM_API_BASE_URL")
os.environ["TELEGRAM_API_BASE_URL"] = f"http://127.0.0.1:{_stub_port22}"
try:
    api_real22 = botmod.BotAPI("dummy-token")
    got22 = api_real22.get_updates(9000001, 30)
    api_real22.send_message(111, "hello from T22d")
finally:
    if _prev_base22 is None:
        os.environ.pop("TELEGRAM_API_BASE_URL", None)
    else:
        os.environ["TELEGRAM_API_BASE_URL"] = _prev_base22
    _srv22.shutdown()
    _srv22.server_close()
_base_default22 = botmod.BotAPI("dummy-token").base
check("T22d API base override hits the repo stub (canned update + "
      "sendMessage recorded), unset defaults to api.telegram.org",
      got22 == [{"update_id": 9000001,
                 "message": {"chat": {"id": 111}, "text": "/list"}}]
      and len(_stub22.STATE.sent) == 1
      and _stub22.STATE.sent[0].get("chat_id") == 111
      and _base_default22 == "https://api.telegram.org/botdummy-token")

# (هـ) بنية الـ workflow: ساكن — workflow_dispatch بس، من غير schedule
# أو push أو cron؛ مجموعة تزامن واحدة، تايم أوت 360 دقيقة، والحد
# الافتراضي 330 دقيقة؛ والـ bot-poll.yml اتحذف في الـ cutover
# (الـ loop بقى الـ poller الوحيد).
_loop_yml22 = open(os.path.join(SRC,
                                ".github/workflows/bot-poll-loop.yml"),
                   encoding="utf-8").read()
_on22 = re.search(r"^on:\n((?:  .*\n)+)", _loop_yml22, re.M).group(1)
check("T22e loop workflow dormant: workflow_dispatch only, no "
      "schedule/push/cron; own concurrency group; 360m job, 330m bound",
      "workflow_dispatch:" in _on22
      and "\n  schedule:" not in _on22 and "\n  push:" not in _on22
      and "cron:" not in _loop_yml22
      and "group: bot-poll-loop" in _loop_yml22
      and "cancel-in-progress: false" in _loop_yml22
      and "timeout-minutes: 360" in _loop_yml22
      and 'default: "330"' in _loop_yml22
      and 'default: "-1"' in _loop_yml22
      and "run-poll-loop.sh" in _loop_yml22
      and "sync-loop-state.sh" in _loop_yml22
      and "chain-poll-loop.sh" in _loop_yml22
      and "python3 bot.py --poll" not in _loop_yml22
      and "bot-poll.yml" not in _loop_yml22.split("jobs:")[1])
check("T22e2 bot-poll.yml deleted by the cutover (loop is the only "
      "poller)",
      not os.path.exists(os.path.join(
          SRC, ".github", "workflows", "bot-poll.yml"))
      and "bot-poll.yml" not in _loop_yml22.split("jobs:")[1])

# (و) سكربت السلسلة مع gh مزيّف: بيطلق بالميزانية منقّصة، بيتخطى لو
# فيه تشغيل تاني معلّق أو الميزانية صفر، وبيفشل بصوت عالي بعد 3
# محاولات فاشلة.
_ghbin22 = os.path.join(TMP, "gh-stub-bin")
os.makedirs(_ghbin22, exist_ok=True)
_ghlog22 = os.path.join(TMP, "gh-stub.log")
with open(os.path.join(_ghbin22, "gh"), "w", encoding="utf-8") as fh:
    fh.write("#!/bin/sh\n"
             "echo \"$@\" >> \"$GH_STUB_LOG\"\n"
             "if [ \"$1\" = \"api\" ]; then\n"
             "  if [ \"$GH_STUB_API_FAIL\" = \"1\" ]; then exit 1; fi\n"
             "  echo \"$GH_STUB_PENDING\"\n"
             "  exit 0\n"
             "fi\n"
             "exit ${GH_STUB_RUN_EXIT:-0}\n")
os.chmod(os.path.join(_ghbin22, "gh"), 0o755)
with open(os.path.join(_ghbin22, "sleep"), "w", encoding="utf-8") as fh:
    fh.write("#!/bin/sh\n# no-op sleep: the chain script's 20s retry wait\n")
os.chmod(os.path.join(_ghbin22, "sleep"), 0o755)
_chain22 = os.path.join(SRC, ".github/scripts/chain-poll-loop.sh")
_env22 = dict(os.environ, PATH=_ghbin22 + ":" + os.environ["PATH"],
              GH_STUB_LOG=_ghlog22)


def _run_chain22(pending, run_exit, *args):
    if os.path.exists(_ghlog22):
        os.remove(_ghlog22)
    env = dict(_env22, GH_STUB_PENDING=str(pending),
               GH_STUB_RUN_EXIT=str(run_exit))
    r = subprocess.run(["bash", _chain22, "bot-poll-loop.yml", "o/r",
                        "123", "trial", "3"] + list(args),
                       env=env, capture_output=True, text=True)
    log = ""
    if os.path.exists(_ghlog22):
        log = open(_ghlog22, encoding="utf-8").read()
    return r.returncode, log


_rc22a, _log22a = _run_chain22(0, 0, "1")
_rc22b, _log22b = _run_chain22(2, 0, "1")
_rc22c, _log22c = _run_chain22(0, 0, "0")
_rc22d, _log22d = _run_chain22(0, 0, "-1")
_rc22e, _log22e = _run_chain22(0, 1, "1")
check("T22f chain script: dispatches with budget decremented (1->0), "
      "skips on pending run or budget 0, unlimited stays -1, 3 failed "
      "dispatches exit 1",
      _rc22a == 0 and "chain_budget=0" in _log22a
      and "mode=trial" in _log22a and "max_minutes=3" in _log22a
      and _rc22b == 0 and "workflow run" not in _log22b
      and _rc22c == 0 and _log22c == ""
      and _rc22d == 0 and "chain_budget=-1" in _log22d
      and _rc22e == 1 and _log22e.count("workflow run") == 3)

# (ز) سكربت المزامنة ضد remote bare محلي: الـ offset المحلي بيتثبت
# في bot-state.json المتتبَّع وبيوصل للـ remote؛ وفي وضع التجربة
# مفيش أي commit.
_repo22 = os.path.join(TMP, "chain-repo")
_remote22 = os.path.join(TMP, "chain-remote.git")
subprocess.run(["git", "init", "--bare", "-q", _remote22], check=True)
os.makedirs(os.path.join(_repo22, ".github/scripts"), exist_ok=True)
subprocess.run(["git", "init", "-q", "-b", "main", _repo22], check=True)
for _f in ("sync-loop-state.sh", "push-state.sh", "merge-state.py",
           "merge-seen.py"):
    shutil.copy(os.path.join(SRC, ".github/scripts", _f),
                os.path.join(_repo22, ".github/scripts", _f))
with open(os.path.join(_repo22, "bot-state.json"), "w",
          encoding="utf-8") as fh:
    json.dump({"offset": 100, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
with open(os.path.join(_repo22, "seen.json"), "w",
          encoding="utf-8") as fh:
    json.dump({"guids": [], "last_check": None}, fh)
# Local-only files (loop state, stub log) must stay out of git, or
# push-state.sh's `git add -A` would commit them and skew the counts.
with open(os.path.join(_repo22, ".gitignore"), "w",
          encoding="utf-8") as fh:
    fh.write("bot-state.local.json\nstub-telegram.log\nloop-state.json\n"
             "__pycache__/\n*.pyc\n")


def _git22(*args, cwd=None):
    return subprocess.run(["git"] + list(args), cwd=cwd or _repo22,
                          capture_output=True, text=True, check=True)


_git22("config", "user.name", "t22")
_git22("config", "user.email", "t22@example.com")
_git22("remote", "add", "origin", _remote22)
_git22("add", "-A")
_git22("commit", "-q", "-m", "seed")
_git22("push", "-q", "-u", "origin", "main")
_ncommits22_0 = int(_git22("rev-list", "--count", "HEAD").stdout.strip())
with open(os.path.join(_repo22, "loop-state.json"), "w",
          encoding="utf-8") as fh:
    json.dump({"offset": 105, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
_env_sync22 = dict(os.environ, BOT_STATE_FILE="loop-state.json")
_r22 = subprocess.run(["bash", ".github/scripts/sync-loop-state.sh",
                       "Loop state test"], cwd=_repo22, env=_env_sync22,
                      capture_output=True, text=True)
_pushed22 = subprocess.run(
    ["git", "show", "origin/main:bot-state.json"], cwd=_repo22,
    capture_output=True, text=True, check=True).stdout
_ncommits22_1 = int(_git22("rev-list", "--count", "HEAD").stdout.strip())
_r22b = subprocess.run(["bash", ".github/scripts/sync-loop-state.sh",
                        "Loop state test"], cwd=_repo22, env=_env_sync22,
                       capture_output=True, text=True)
_ncommits22_2 = int(_git22("rev-list", "--count", "HEAD").stdout.strip())
_env_trial22 = dict(_env_sync22, LOOP_TRIAL="1")
with open(os.path.join(_repo22, "loop-state.json"), "w",
          encoding="utf-8") as fh:
    json.dump({"offset": 999, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
_r22c = subprocess.run(["bash", ".github/scripts/sync-loop-state.sh",
                        "Loop state test"], cwd=_repo22, env=_env_trial22,
                       capture_output=True, text=True)
_ncommits22_3 = int(_git22("rev-list", "--count", "HEAD").stdout.strip())
_tracked22 = json.load(open(os.path.join(_repo22, "bot-state.json"),
                            encoding="utf-8"))
check("T22g sync script persists the local offset to tracked "
      "bot-state.json + remote, is a no-op with no diff, and never "
      "pushes in trial mode",
      _r22.returncode == 0 and json.loads(_pushed22)["offset"] == 105
      and _ncommits22_1 == _ncommits22_0 + 1
      and _r22b.returncode == 0 and _ncommits22_2 == _ncommits22_1
      and _r22c.returncode == 0 and _ncommits22_3 == _ncommits22_2
      and _tracked22["offset"] == 105)

# (ح) سكربت التشغيل: في الوضع الحي بلا توكن بيزرع الحالة المحلية من
# الملف المتتبَّع (استئناف)، وفي وضع التجربة بيشغّل الحلقة على الـ stub
# وبيفضل معزول تماماً عن الملف المتتبَّع.
for _f in ("bot.py", "generate_feed.py", "sources.json",
           "templates.json", "stub-telegram.py"):
    _src22 = (os.path.join(SRC, ".github/scripts", _f)
              if _f == "stub-telegram.py"
              else os.path.join(SRC, _f))
    shutil.copy(_src22, os.path.join(_repo22, _f)
                if _f != "stub-telegram.py"
                else os.path.join(_repo22, ".github/scripts", _f))
shutil.copy(os.path.join(SRC, ".github/scripts/run-poll-loop.sh"),
            os.path.join(_repo22, ".github/scripts/run-poll-loop.sh"))
# Commit the copied run files first, so the run script's final sync
# (git add -A) finds no diff of its own to commit.
_git22("add", "-A")
_git22("commit", "-q", "-m", "t22 run files")
_ncommits22_base = int(_git22("rev-list", "--count", "HEAD").stdout.strip())
_env_run22 = dict(os.environ, ALLOWED_CHAT_IDS="111",
                  LOOP_SYNC_INTERVAL_SECONDS="60",
                  STUB_PORT="18098", TELEGRAM_BOT_TOKEN="")
_r22live = subprocess.run(
    ["bash", ".github/scripts/run-poll-loop.sh", "0.01", "live"],
    cwd=_repo22, env=_env_run22, capture_output=True, text=True)
_live_local22 = json.load(open(os.path.join(_repo22,
                                            "bot-state.local.json"),
                               encoding="utf-8"))
_ncommits22_4 = int(_git22("rev-list", "--count", "HEAD").stdout.strip())
_r22trial = subprocess.run(
    ["bash", ".github/scripts/run-poll-loop.sh", "0.05", "trial"],
    cwd=_repo22, env=_env_run22, capture_output=True, text=True)
_trial_local22 = json.load(open(os.path.join(_repo22,
                                             "bot-state.local.json"),
                                encoding="utf-8"))
_ncommits22_5 = int(_git22("rev-list", "--count", "HEAD").stdout.strip())
_tracked22b = json.load(open(os.path.join(_repo22, "bot-state.json"),
                             encoding="utf-8"))
_stub_log22 = ""
_stub_log_path22 = os.path.join(_repo22, "stub-telegram.log")
if os.path.exists(_stub_log_path22):
    _stub_log22 = open(_stub_log_path22, encoding="utf-8").read()
check("T22h run script seeds local state from tracked on a live start; "
      "trial run handles the stub update, advances the local offset, "
      "and never touches tracked state or git history",
      _r22live.returncode == 0 and _live_local22["offset"] == 105
      and _ncommits22_4 == _ncommits22_base
      and _r22trial.returncode == 0
      and _trial_local22["offset"] == 9000002
      and _tracked22b["offset"] == 105
      and _ncommits22_5 == _ncommits22_base
      and "sendMessage" in _stub_log22)

# ------------------------------------------------------------------ T23
# Watchdog fix (10 Dec 2026): heartbeat in poll_loop() + step-1
# re-point at bot-poll-loop.yml. See the module docstring (T23).
from datetime import datetime as _dt23, timezone as _tz23
from datetime import timedelta as _td23


def _last_poll_age23(state_path):
    try:
        raw = json.load(open(state_path, encoding="utf-8")).get(
            "last_poll") or ""
        dt = _dt23.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=_tz23.utc)
        return (_dt23.now(_tz23.utc) - dt).total_seconds() / 60.0
    except Exception:
        return None


# (أ) جولات فاضية بتختم last_poll؛ والملف المتتبَّع مبيتلمسش.
_loop_state23a = os.path.join(TMP, "loop-state-23a.json")
with open(_loop_state23a, "w", encoding="utf-8") as fh:
    json.dump({"offset": 9001, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
_tracked23a_before = open(os.path.join(TMP, "bot-state.json"),
                          "rb").read()
api_empty23 = _LoopAPI([[], []])
b_empty23 = botmod.Bot(api_empty23, env={}, state_file=_loop_state23a)
n_empty23 = b_empty23.poll_loop(max_rounds=2)
_age23a = _last_poll_age23(_loop_state23a)
_tracked23a_after = open(os.path.join(TMP, "bot-state.json"),
                         "rb").read()
check("T23a empty loop rounds stamp last_poll; tracked file untouched",
      n_empty23 == 0 and _age23a is not None and _age23a < 2
      and _tracked23a_before == _tracked23a_after)

# (ب) مع ترافيك: الـ offset و last_poll بيتقدموا مع بعض (حالة
# الخطوة (د) — ضغطة شريف).
_loop_state23b = os.path.join(TMP, "loop-state-23b.json")
with open(_loop_state23b, "w", encoding="utf-8") as fh:
    json.dump({"offset": 9101, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
api_traf23 = _LoopAPI([[{"update_id": 9101,
                        "message": {"chat": {"id": 111},
                                    "text": "/list"}}]])
b_traf23 = botmod.Bot(api_traf23, env={}, state_file=_loop_state23b)
n_traf23 = b_traf23.poll_loop(max_rounds=1)
_disk23b = json.load(open(_loop_state23b, encoding="utf-8"))
check("T23b loop with traffic: offset + last_poll both advance",
      n_traf23 == 1 and _disk23b.get("offset") == 9102
      and _last_poll_age23(_loop_state23b) is not None
      and _last_poll_age23(_loop_state23b) < 2
      and any("comss-club" in s[2] for s in api_traf23.sent
              if s[0] == "message"))

# (ج) جولة جلب فاشلة مبتختمش last_poll (القيمة الحارسة بتفضل).
class _AlwaysFailAPI23(FakeAPI):
    def get_updates(self, offset, timeout=0):
        raise RuntimeError("network down")


_loop_state23c = os.path.join(TMP, "loop-state-23c.json")
with open(_loop_state23c, "w", encoding="utf-8") as fh:
    json.dump({"offset": 9201, "allowed_chat_ids": [111],
               "last_check": None,
               "last_poll": "2026-01-01T00:00:00Z"}, fh)
api_fail23 = _AlwaysFailAPI23()
b_fail23 = botmod.Bot(api_fail23, env={}, state_file=_loop_state23c)
_orig_sleep23 = botmod.time.sleep


def _raise_once23(s):
    raise RuntimeError("stop-test")


botmod.time.sleep = _raise_once23
_raised23 = None
try:
    b_fail23.poll_loop(max_rounds=5)
except RuntimeError as e:
    _raised23 = e
finally:
    botmod.time.sleep = _orig_sleep23
_disk23c = json.load(open(_loop_state23c, encoding="utf-8"))
check("T23c failed fetch round does NOT stamp last_poll (sentinel kept)",
      str(_raised23) == "stop-test"
      and _disk23c.get("last_poll") == "2026-01-01T00:00:00Z"
      and _disk23c.get("offset") == 9201)

# (ج2) جولة 409 Conflict (مستهلك تاني لنفس التوكن) جولة فاشلة:
# مفيش ختم، مفيش كراش — الـ loop بيكمل بعد الـ backoff.
class _ConflictAPI23(FakeAPI):
    def get_updates(self, offset, timeout=0):
        raise RuntimeError(
            "Telegram getUpdates HTTP 409: Conflict: terminated by "
            "other getUpdates request; make sure that only one bot "
            "instance is running")


_loop_state23c2 = os.path.join(TMP, "loop-state-23c2.json")
with open(_loop_state23c2, "w", encoding="utf-8") as fh:
    json.dump({"offset": 9201, "allowed_chat_ids": [111],
               "last_check": None,
               "last_poll": "2026-01-01T00:00:00Z"}, fh)
api_conf23 = _ConflictAPI23()
b_conf23 = botmod.Bot(api_conf23, env={}, state_file=_loop_state23c2)
botmod.time.sleep = _raise_once23
_raised23c2 = None
try:
    b_conf23.poll_loop(max_rounds=5)
except RuntimeError as e:
    _raised23c2 = e
finally:
    botmod.time.sleep = _orig_sleep23
_disk23c2 = json.load(open(_loop_state23c2, encoding="utf-8"))
check("T23c2 409 Conflict round does NOT stamp last_poll (sentinel "
      "kept, no crash)",
      str(_raised23c2) == "stop-test"
      and _disk23c2.get("last_poll") == "2026-01-01T00:00:00Z"
      and _disk23c2.get("offset") == 9201)

# (د) max_minutes=0 مبيختمش (مفيش جولة أصلاً).
_loop_state23d = os.path.join(TMP, "loop-state-23d.json")
with open(_loop_state23d, "w", encoding="utf-8") as fh:
    json.dump({"offset": 9301, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
api_mm023 = _CountingLoopAPI22()
b_mm023 = botmod.Bot(api_mm023, env={}, state_file=_loop_state23d)
n_mm023 = b_mm023.poll_loop(max_rounds=100, max_minutes=0)
_disk23d = json.load(open(_loop_state23d, encoding="utf-8"))
check("T23d max_minutes=0 does not stamp last_poll",
      n_mm023 == 0 and api_mm023.calls == 0
      and _disk23d.get("last_poll") is None)

# (هـ) وضع التجربة: الحالة المحلية بتاعة تشغيل T22h التجريبي شايلة
# last_poll طازة (الـ heartbeat وصل للملف المحلي، ومن غير دفع).
_trial_local_path23 = os.path.join(_repo22, "bot-state.local.json")
_age23e = _last_poll_age23(_trial_local_path23)
_trial_local23 = json.load(open(_trial_local_path23, encoding="utf-8"))
check("T23e trial run local state carries a fresh last_poll "
      "(T22h artifacts)",
      _age23e is not None and _age23e < 10
      and _trial_local23.get("offset") == 9000002)

# (و) منطق الخطوة 1 في الـ watchdog: نشغّل كتلة الـ run نفسها من
# الـ YAML (مش نسخة) مع gh مزيّف — نفس اتفاقية T22f. التشغيل
# بـ bash -e زي الـ runner بالظبط.
_wd_raw23 = open(os.path.join(
    SRC, ".github", "workflows", "poll-watchdog.yml"),
    encoding="utf-8").read()
_step1_start23 = _wd_raw23.index(
    "- name: Check last poll and restart if stale")
_run_at23 = _wd_raw23.index("run: |", _step1_start23)
_block23 = []
for _ln in _wd_raw23[_run_at23:].splitlines()[1:]:
    if _ln.strip() == "":
        _block23.append("")
    elif _ln.startswith("          "):
        _block23.append(_ln[10:])
    else:
        break
_wd_step1_23 = os.path.join(TMP, "watchdog-step1.sh")
with open(_wd_step1_23, "w", encoding="utf-8") as fh:
    fh.write("\n".join(_block23) + "\n")
_ghbin23 = os.path.join(TMP, "gh-stub-bin-23")
os.makedirs(_ghbin23, exist_ok=True)
_ghlog23 = os.path.join(TMP, "gh-stub-23.log")
_runsfile23 = os.path.join(TMP, "gh-stub-23-runs.json")
with open(os.path.join(_ghbin23, "gh"), "w", encoding="utf-8") as fh:
    fh.write("#!/bin/sh\n"
             "echo \"$@\" >> \"$GH_STUB_LOG\"\n"
             "if [ \"$1\" = \"api\" ]; then\n"
             "  if [ \"$GH_STUB_API_FAIL\" = \"1\" ]; then exit 1; fi\n"
             "  cat \"$GH_STUB_RUNS_FILE\"\n"
             "  exit 0\n"
             "fi\n"
             "exit ${GH_STUB_RUN_EXIT:-0}\n")
os.chmod(os.path.join(_ghbin23, "gh"), 0o755)
with open(os.path.join(_ghbin23, "sleep"), "w", encoding="utf-8") as fh:
    fh.write("#!/bin/sh\n# no-op sleep: the watchdog's 20s retry wait\n")
os.chmod(os.path.join(_ghbin23, "sleep"), 0o755)


def _ts23(minutes_ago):
    return (_dt23.now(_tz23.utc) - _td23(minutes=minutes_ago)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _run23(status, created_min_ago, updated_min_ago=None,
             started_min_ago=None):
    run = {"status": status, "created_at": _ts23(created_min_ago),
           "updated_at": _ts23(updated_min_ago if updated_min_ago
                               is not None else created_min_ago)}
    if started_min_ago is not None:
        run["run_started_at"] = _ts23(started_min_ago)
    return run


def _run_wd23(last_poll_min_ago, runs, api_fail=False, run_exit=0,
              last_poll_raw=None):
    # last_poll_min_ago: None -> last_poll None؛ "absent" -> مفيش
    # ملف bot-state.json أصلاً. last_poll_raw: قيمة حرفية بدل
    # التوليد من الدقايق (لاختبار last_poll مش قابل للتحليل).
    # runs: None -> جسم قائمة مش JSON.
    _work23 = os.path.join(TMP, "wd23")
    os.makedirs(_work23, exist_ok=True)
    _state23 = os.path.join(_work23, "bot-state.json")
    if last_poll_min_ago == "absent":
        if os.path.exists(_state23):
            os.remove(_state23)
    else:
        _lp23 = (last_poll_raw if last_poll_raw is not None
                 else (None if last_poll_min_ago is None
                       else _ts23(last_poll_min_ago)))
        with open(_state23, "w", encoding="utf-8") as fh:
            json.dump({"offset": 0, "allowed_chat_ids": [],
                       "last_poll": _lp23}, fh)
    if runs is None:
        with open(_runsfile23, "w", encoding="utf-8") as fh:
            fh.write("this is not json{")
    else:
        with open(_runsfile23, "w", encoding="utf-8") as fh:
            json.dump({"total_count": len(runs),
                       "workflow_runs": runs}, fh)
    if os.path.exists(_ghlog23):
        os.remove(_ghlog23)
    env = dict(os.environ, PATH=_ghbin23 + ":" + os.environ["PATH"],
               GH_STUB_LOG=_ghlog23, GH_STUB_RUNS_FILE=_runsfile23,
               GH_STUB_API_FAIL="1" if api_fail else "0",
               GH_STUB_RUN_EXIT=str(run_exit),
               GITHUB_REPOSITORY="o/r")
    r = subprocess.run(["bash", "-e", _wd_step1_23], cwd=_work23, env=env,
                       capture_output=True, text=True, timeout=60)
    log = ""
    if os.path.exists(_ghlog23):
        log = open(_ghlog23, encoding="utf-8").read()
    return r.returncode, r.stdout + r.stderr, log


_rc23f1, _out23f1, _log23f1 = _run_wd23(5, [])
check("T23f1 fresh last_poll (5 min) -> exit 0, no gh call at all",
      _rc23f1 == 0 and _log23f1 == ""
      and "last_poll is fresh" in _out23f1)
_rc23f2, _out23f2, _log23f2 = _run_wd23(
    60, [_run23("in_progress", 30)])
check("T23f2 stale + in_progress run -> exit 0, no dispatch, loop "
      "target queried",
      _rc23f2 == 0 and "workflow run" not in _log23f2
      and "bot-poll-loop.yml/runs" in _log23f2
      and "AGE=60 ACTIVE=1" in _out23f2)
_rc23f3, _out23f3, _log23f3 = _run_wd23(60, [_run23("queued", 5)])
check("T23f3 stale + queued run -> exit 0, no dispatch",
      _rc23f3 == 0 and "workflow run" not in _log23f3)
_rc23f4, _out23f4, _log23f4 = _run_wd23(
    60, [_run23("in_progress", 500)])
check("T23f4 stale + active run 500 min old (wedged) -> rescue dispatch",
      _rc23f4 == 0 and _log23f4.count("workflow run") == 1
      and "mode=live" in _log23f4 and "max_minutes=330" in _log23f4
      and "chain_budget=-1" in _log23f4)
_rc23f5, _out23f5, _log23f5 = _run_wd23(
    60, [_run23("completed", 60, 2)])
check("T23f5 stale + latest completed 2 min ago (grace) -> exit 0, "
      "no dispatch",
      _rc23f5 == 0 and "workflow run" not in _log23f5
      and "handoff/chain window" in _out23f5)
_rc23f6, _out23f6, _log23f6 = _run_wd23(
    60, [_run23("completed", 90, 30)])
check("T23f6 stale + latest completed 30 min ago -> rescue dispatch",
      _rc23f6 == 0 and _log23f6.count("workflow run") == 1)
_rc23f7, _out23f7, _log23f7 = _run_wd23(60, [], api_fail=True)
check("T23f7 list failure + stale last_poll -> rescue dispatch",
      _rc23f7 == 0 and _log23f7.count("workflow run") == 1)
_rc23f8, _out23f8, _log23f8 = _run_wd23(None, [], api_fail=True)
check("T23f8 list failure + missing last_poll -> exit 0, no dispatch",
      _rc23f8 == 0 and "workflow run" not in _log23f8)
_rc23f9, _out23f9, _log23f9 = _run_wd23(60, [])
check("T23f9 zero runs ever + stale -> rescue dispatch",
      _rc23f9 == 0 and _log23f9.count("workflow run") == 1)
_rc23f10, _out23f10, _log23f10 = _run_wd23(60, [], run_exit=1)
check("T23f10 dispatch failure x3 -> exit 1",
      _rc23f10 == 1 and _log23f10.count("workflow run") == 3)
_rc23f11, _out23f11, _log23f11 = _run_wd23(60, None)
check("T23f11 unparseable runs list + stale -> rescue dispatch",
      _rc23f11 == 0 and _log23f11.count("workflow run") == 1)
_rc23f12, _out23f12, _log23f12 = _run_wd23(None, [])
check("T23f12 missing last_poll + zero runs (list OK) -> rescue dispatch",
      _rc23f12 == 0 and _log23f12.count("workflow run") == 1)

# Claude corrections (10 Dec 2026): Fix 2 explicit log line, Q5
# run_started_at vs created_at, Q7 boundary shell cases.
_rc23f13, _out23f13, _log23f13 = _run_wd23(25, [], api_fail=True)
check("T23f13 list failure + AGE 25 -> dispatch, explicit stale "
      "last_poll log line",
      _rc23f13 == 0 and _log23f13.count("workflow run") == 1
      and "::warning::runs list unavailable, rescuing on stale "
          "last_poll" in _out23f13)
# AGE -1 via an unparseable last_poll string (not just missing).
_rc23f14, _out23f14, _log23f14 = _run_wd23(
    60, [], api_fail=True, last_poll_raw="not-a-date")
check("T23f14 list failure + unparseable last_poll (AGE -1) -> exit 0, "
      "no dispatch",
      _rc23f14 == 0 and "workflow run" not in _log23f14)
_rc23f15, _out23f15, _log23f15 = _run_wd23(
    60, [_run23("in_progress", 500, started_min_ago=399)])
check("T23f15 in_progress created 500 / started 399 min ago -> exit 0 "
      "(run_started_at governs, queue time excluded)",
      _rc23f15 == 0 and "workflow run" not in _log23f15
      and "healthy loop run in progress" in _out23f15)
_rc23f16, _out23f16, _log23f16 = _run_wd23(
    60, [_run23("in_progress", 500, started_min_ago=401)])
check("T23f16 in_progress created 500 / started 401 min ago -> rescue "
      "dispatch (wedged)",
      _rc23f16 == 0 and _log23f16.count("workflow run") == 1)
_rc23f17, _out23f17, _log23f17 = _run_wd23(
    60, [_run23("queued", 401, started_min_ago=401)])
check("T23f17 queued run created 401 min ago -> rescue dispatch "
      "(queue time counts for queued runs)",
      _rc23f17 == 0 and _log23f17.count("workflow run") == 1)
_rc23f18, _out23f18, _log23f18 = _run_wd23(60, [_run23("queued", 399)])
check("T23f18 queued run created 399 min ago -> exit 0, no dispatch",
      _rc23f18 == 0 and "workflow run" not in _log23f18)
_rc23f19, _out23f19, _log23f19 = _run_wd23(
    60, [_run23("completed", 60, 9)])
check("T23f19 latest completed 9 min ago (grace) -> exit 0, no dispatch",
      _rc23f19 == 0 and "workflow run" not in _log23f19
      and "handoff/chain window" in _out23f19)
_rc23f20, _out23f20, _log23f20 = _run_wd23(
    60, [_run23("completed", 60, 11)])
check("T23f20 latest completed 11 min ago -> rescue dispatch",
      _rc23f20 == 0 and _log23f20.count("workflow run") == 1)

# (ز) age_min round-trip with the EXACT stamp format bot.py writes
# (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")): a
# format mismatch would give AGE == -1 forever and silently disable
# the rescue, so the round-trip itself is the test.
_stamp23g = _dt23.now(_tz23.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
_loop_state23g = os.path.join(TMP, "loop-state-23g.json")
with open(_loop_state23g, "w", encoding="utf-8") as fh:
    json.dump({"offset": 0, "allowed_chat_ids": [],
               "last_poll": _stamp23g}, fh)
_age23g = _last_poll_age23(_loop_state23g)
with open(_loop_state23g, "w", encoding="utf-8") as fh:
    json.dump({"offset": 0, "allowed_chat_ids": [],
               "last_poll": "2026-12-10 00:00:00+00:00"}, fh)
_age23g_bad = _last_poll_age23(_loop_state23g)
check("T23g last_poll stamp round-trips through age_min; wrong format "
      "gives None (AGE -1)",
      _age23g is not None and _age23g < 2
      and _age23g_bad is None)

# ------------------------------------------------------------------ T24
# Heartbeat fix (10 Dec 2026, Claude arbitration): the getUpdates
# client socket timeout must EXCEED the 30 s server hold, or every
# empty long-poll round dies at exactly 30.0 s and last_poll never
# stamps. The timeout is DERIVED from the hold actually passed
# (getupdates_http_timeout), never a second magic number.
import contextlib as _ctx24
import io as _io24
import time as _time24
from http.server import (BaseHTTPRequestHandler as _BHR24,
                         ThreadingHTTPServer as _THS24)

# (أ) helper invariant: hold + 10, floored at 30.
check("T24a getupdates_http_timeout: 0->30, 20->30, 30->40, 50->60",
      botmod.getupdates_http_timeout(0) == 30
      and botmod.getupdates_http_timeout(19) == 30
      and botmod.getupdates_http_timeout(20) == 30
      and botmod.getupdates_http_timeout(25) == 35
      and botmod.getupdates_http_timeout(30) == 40
      and botmod.getupdates_http_timeout(50) == 60
      and botmod.POLL_CLIENT_TIMEOUT_MARGIN == 10)


# (ب) per-method wiring (monkeypatched urlopen): only getUpdates
# gets the derived timeout; everything else keeps the 30 s default.
class _Resp24:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._payload


_seen24 = []


def _fake_urlopen24(req, timeout=None):
    _seen24.append(timeout)
    return _Resp24(b'{"ok": true, "result": []}')


_orig_urlopen24 = botmod.urlopen
botmod.urlopen = _fake_urlopen24
try:
    _api24 = botmod.BotAPI("dummy-token")
    _api24.get_updates(0, 30)
    _api24.get_updates(0)
    _api24.get_updates(0, 50)
    _api24.send_message(111, "hi")
finally:
    botmod.urlopen = _orig_urlopen24
check("T24b wiring: get_updates(0,30)->40, (0)->30, (0,50)->60, "
      "send_message->30",
      _seen24 == [40, 30, 60, 30], f"seen={_seen24}")


def _serve24(handler_cls):
    srv = _THS24(("127.0.0.1", 0), handler_cls)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv


# (ج) mechanism, scaled down: server holds 2.0 s, then answers.
# timeout=1 dies with a bare TimeoutError; timeout=3 succeeds.
class _HoldHandler24(_BHR24):
    def do_POST(self):
        try:
            _len = int(self.headers.get("Content-Length") or 0)
            if _len:
                self.rfile.read(_len)
            _time24.sleep(2.0)
            body = b'{"ok": true, "result": []}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):
        pass


_srv24c = _serve24(_HoldHandler24)
_api24c = botmod.BotAPI("dummy-token")
_api24c.base = (f"http://127.0.0.1:{_srv24c.server_address[1]}"
                f"/botdummy-token")
_raised24c = None
try:
    _api24c.call("getUpdates", {"offset": 0, "timeout": 2},
                 http_timeout=1)
except TimeoutError as e:
    _raised24c = e
_resp24c = _api24c.call("getUpdates", {"offset": 0, "timeout": 2},
                        http_timeout=3)
_srv24c.shutdown()
_srv24c.server_close()
check("T24c hold 2.0s: timeout=1 raises bare TimeoutError, "
      "timeout=3 returns payload",
      type(_raised24c) is TimeoutError
      and _resp24c == {"ok": True, "result": []})


# (د) slow integration (~31 s): the REAL bug at full scale — a local
# server sleeping 31 s before answering []; get_updates(0, 30) must
# return [] without raising. The existing trial stub caps its hold
# at min(timeout, 5) and CANNOT catch this bug, so this test uses
# its own server. Gated behind RSS_SLOW_TESTS=1 so CI does not pay
# the 31 s; run it manually before merge.
if os.environ.get("RSS_SLOW_TESTS") == "1":
    class _SlowHandler24(_BHR24):
        def do_POST(self):
            try:
                _len = int(self.headers.get("Content-Length") or 0)
                if _len:
                    self.rfile.read(_len)
                _time24.sleep(31)
                body = b'{"ok": true, "result": []}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *a):
            pass

    _srv24d = _serve24(_SlowHandler24)
    _api24d = botmod.BotAPI("dummy-token")
    _api24d.base = (f"http://127.0.0.1:{_srv24d.server_address[1]}"
                    f"/botdummy-token")
    _t24d = _time24.monotonic()
    _raised24d = None
    _res24d = None
    try:
        _res24d = _api24d.get_updates(0, 30)
    except Exception as e:
        _raised24d = e
    _el24d = _time24.monotonic() - _t24d
    _srv24d.shutdown()
    _srv24d.server_close()
    check("T24d slow: get_updates(0,30) survives a 31 s hold",
          _raised24d is None and _res24d == []
          and 30 < _el24d < 60, f"elapsed={_el24d:.1f}s")
else:
    check("T24d slow: get_updates(0,30) survives a 31 s hold",
          True, "skipped (set RSS_SLOW_TESTS=1 to run)")


# (هـ) stamp semantics with the REAL exception type: empty rounds
# stamp last_poll and advance; a TimeoutError round does NOT stamp,
# does not advance the offset, logs the failure, and retries after
# the sleep (extends T20b/T23c, which use RuntimeError).
_loop_state24e = os.path.join(TMP, "loop-state-24e.json")
with open(_loop_state24e, "w", encoding="utf-8") as fh:
    json.dump({"offset": 9401, "allowed_chat_ids": [111],
               "last_check": None, "last_poll": None}, fh)
api_ok24e = _LoopAPI([[], []])
b_ok24e = botmod.Bot(api_ok24e, env={}, state_file=_loop_state24e)
n_ok24e = b_ok24e.poll_loop(max_rounds=2)
_disk24e = json.load(open(_loop_state24e, encoding="utf-8"))


class _TimeoutAPI24(FakeAPI):
    def get_updates(self, offset, timeout=0):
        raise TimeoutError("The read operation timed out")


_loop_state24e2 = os.path.join(TMP, "loop-state-24e2.json")
with open(_loop_state24e2, "w", encoding="utf-8") as fh:
    json.dump({"offset": 9401, "allowed_chat_ids": [111],
               "last_check": None,
               "last_poll": "2026-01-01T00:00:00Z"}, fh)
api_to24e = _TimeoutAPI24()
b_to24e = botmod.Bot(api_to24e, env={}, state_file=_loop_state24e2)
_orig_sleep24e = botmod.time.sleep


def _raise_once24e(s):
    raise RuntimeError("stop-test")


botmod.time.sleep = _raise_once24e
_raised24e = None
_buf24e = _io24.StringIO()
try:
    with _ctx24.redirect_stdout(_buf24e):
        b_to24e.poll_loop(max_rounds=5)
except RuntimeError as e:
    _raised24e = e
finally:
    botmod.time.sleep = _orig_sleep24e
_disk24e2 = json.load(open(_loop_state24e2, encoding="utf-8"))
check("T24e empty rounds stamp last_poll; TimeoutError round does "
      "NOT stamp, keeps offset, logs + retries",
      n_ok24e == 0 and len(api_ok24e.timeouts) == 2
      and _last_poll_age23(_loop_state24e) is not None
      and _last_poll_age23(_loop_state24e) < 2
      and str(_raised24e) == "stop-test"
      and _disk24e2.get("last_poll") == "2026-01-01T00:00:00Z"
      and _disk24e2.get("offset") == 9401
      and "getUpdates failed" in _buf24e.getvalue()
      and "timed out" in _buf24e.getvalue())


# (و) per-operation semantics guard: headers immediately, body bytes
# 1 s apart for ~5 s total; client timeout=3 must still succeed —
# urlopen's timeout is per socket operation, not a total deadline.
class _TrickleHandler24(_BHR24):
    def do_POST(self):
        try:
            _len = int(self.headers.get("Content-Length") or 0)
            if _len:
                self.rfile.read(_len)
            body = b'{"ok": true, "result": []}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            for i in range(0, len(body), 6):
                self.wfile.write(body[i:i + 6])
                self.wfile.flush()
                _time24.sleep(1.0)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):
        pass


_srv24f = _serve24(_TrickleHandler24)
_api24f = botmod.BotAPI("dummy-token")
_api24f.base = (f"http://127.0.0.1:{_srv24f.server_address[1]}"
                f"/botdummy-token")
_t24f = _time24.monotonic()
_resp24f = _api24f.call("getUpdates", {"offset": 0, "timeout": 2},
                        http_timeout=3)
_el24f = _time24.monotonic() - _t24f
_srv24f.shutdown()
_srv24f.server_close()
check("T24f trickle body (~5 s, 1 s gaps) succeeds with timeout=3",
      _resp24f == {"ok": True, "result": []} and _el24f > 4,
      f"elapsed={_el24f:.1f}s")


# (ز) call() still does NOT retry on TimeoutError — pins the
# 429-only retry rule.
_hits24g = []


class _CountHoldHandler24(_BHR24):
    def do_POST(self):
        _hits24g.append(1)
        try:
            _len = int(self.headers.get("Content-Length") or 0)
            if _len:
                self.rfile.read(_len)
            _time24.sleep(2.0)
            body = b'{"ok": true, "result": []}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):
        pass


_srv24g = _serve24(_CountHoldHandler24)
_api24g = botmod.BotAPI("dummy-token")
_api24g.base = (f"http://127.0.0.1:{_srv24g.server_address[1]}"
                f"/botdummy-token")
_raised24g = None
try:
    _api24g.call("getUpdates", {"offset": 0, "timeout": 2},
                 http_timeout=1)
except TimeoutError as e:
    _raised24g = e
_srv24g.shutdown()
_srv24g.server_close()
check("T24g call() does not retry on TimeoutError (exactly 1 "
      "request)",
      type(_raised24g) is TimeoutError and len(_hits24g) == 1,
      f"requests={len(_hits24g)}")


# (ح) state-file write safety (Claude correction 3): save_json_path
# writes a temp file and os.replace()s it — a crash mid-write can
# never leave a half-written state file, and no temp file is left
# behind.
_state24h = os.path.join(TMP, "atomic-24h.json")
botmod.save_json_path(_state24h, {"offset": 1, "last_poll": "x"})
botmod.save_json_path(_state24h, {"offset": 2, "last_poll": "y"})
_left24h = [f for f in os.listdir(TMP)
            if f.startswith("atomic-24h.json.") and f.endswith(".tmp")]
check("T24h save_json_path is atomic (temp + os.replace, no tmp "
      "left, valid JSON)",
      json.load(open(_state24h, encoding="utf-8"))["offset"] == 2
      and _left24h == [])

# ------------------------------------------------------------------ T25
# Always-merge pre-step in push-state.sh (12 Dec 2026 duplicates
# defect): the poll loop's local state is seeded once at run start
# and sync-loop-state.sh copies it over the tracked bot-state.json
# every 15 min (bot.py's save_state likewise rewrites seen.json from
# stale in-memory state). The first sync after a check-feeds push
# conflicts on rebase and merges correctly, but the NEXT sync
# overwrote the merged files with the stale local copies and
# fast-forwarded — last_check / seen guids silently regressed and
# items re-posted. push-state.sh now fetches origin/main and merges
# bot-state.json / seen.json field-wise BEFORE committing, every
# time. Built with a local bare remote (T17o pattern), no network.
def _write_state25(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2,
                  sort_keys=True)
        fh.write("\n")


def _second_sync25(seed_state, seed_seen, origin_state, origin_seen,
                   syncs):
    """Bare origin + seed push; `work` clones at the seed (the poll
    loop runner), `other` then advances origin (check-feeds), and
    each (state, seen) in `syncs` is written over work's tracked
    files (the stale local copy) followed by one push-state.sh run.
    Returns (rcs, final_state, final_seen, n_origin_commits, log)
    with the finals read from the bare origin itself."""
    base = tempfile.mkdtemp(prefix="rss-t25-ps-", dir=TMP)
    bare = os.path.join(base, "origin.git")
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

    def git(*args, cwd=None):
        return subprocess.run(["git"] + list(args), cwd=cwd, env=env,
                              check=True, capture_output=True,
                              text=True)

    git("init", "--bare", "-q", bare)
    seed = os.path.join(base, "seed")
    git("init", "-q", "-b", "main", seed)
    git("remote", "add", "origin", bare, cwd=seed)
    _write_state25(os.path.join(seed, "bot-state.json"), seed_state)
    _write_state25(os.path.join(seed, "seen.json"), seed_seen)
    git("add", "-A", cwd=seed)
    git("commit", "-q", "-m", "seed", cwd=seed)
    git("push", "-q", "origin", "main", cwd=seed)
    work = os.path.join(base, "work")
    git("clone", "-q", "-b", "main", bare, work)
    if origin_state is not None:
        other = os.path.join(base, "other")
        git("clone", "-q", "-b", "main", bare, other)
        _write_state25(os.path.join(other, "bot-state.json"),
                       origin_state)
        _write_state25(os.path.join(other, "seen.json"), origin_seen)
        git("add", "-A", cwd=other)
        git("commit", "-q", "-m", "check-feeds advance", cwd=other)
        git("push", "-q", "origin", "main", cwd=other)
    rcs, log = [], ""
    for i, (st, sn) in enumerate(syncs):
        _write_state25(os.path.join(work, "bot-state.json"), st)
        _write_state25(os.path.join(work, "seen.json"), sn)
        r = subprocess.run(
            ["bash", os.path.join(SRC, ".github", "scripts",
                                  "push-state.sh"),
             f"Loop state sync {i + 1}"],
            cwd=work, env=_stub_env(), capture_output=True, text=True,
            timeout=60)
        rcs.append(r.returncode)
        log += r.stdout + r.stderr
    final_state = json.loads(
        git("--git-dir", bare, "show", "main:bot-state.json").stdout)
    final_seen = json.loads(
        git("--git-dir", bare, "show", "main:seen.json").stdout)
    n_commits = int(git("--git-dir", bare, "rev-list", "--count",
                        "main").stdout.strip())
    return rcs, final_state, final_seen, n_commits, log


# (أ) Second-push regression: origin has newer last_check + seen
# guids (check-feeds), the loop's stale local copy is synced twice.
# The loop's own progress (offset, last_poll) must survive too.
_seed25a = {"offset": 100, "allowed_chat_ids": [111],
            "last_check": "2026-12-12T06:00:00Z",
            "last_check_attempt": "2026-12-12T06:00:00Z",
            "last_poll": "2026-12-12T06:05:00Z"}
_seed_seen25a = {"guids": ["g-old"],
                 "seen_at": {"g-old": "2026-12-12T06:00:00Z"},
                 "last_check": "2026-12-12T06:00:00Z"}
_rcs25a, _fin25a, _fin_seen25a, _n25a, _log25a = _second_sync25(
    _seed25a, _seed_seen25a,
    dict(_seed25a, last_check="2026-12-12T08:00:00Z",
         last_check_attempt="2026-12-12T08:00:00Z"),
    {"guids": ["g-new1", "g-new2", "g-old"],
     "seen_at": {"g-new1": "2026-12-12T08:00:00Z",
                 "g-new2": "2026-12-12T08:00:00Z",
                 "g-old": "2026-12-12T06:00:00Z"},
     "last_check": "2026-12-12T08:00:00Z"},
    [(dict(_seed25a, offset=105,
           last_poll="2026-12-12T08:10:00Z"), _seed_seen25a),
     (dict(_seed25a, offset=107,
           last_poll="2026-12-12T08:25:00Z"), _seed_seen25a)])
check("T25a push-state second sync: stale local copy cannot regress "
      "last_check / seen guids (union kept, loop offset+last_poll "
      "kept)",
      _rcs25a == [0, 0]
      and {"g-old", "g-new1", "g-new2"}
      <= set(_fin_seen25a.get("guids") or [])
      and _fin25a["last_check"] == "2026-12-12T08:00:00Z"
      and _fin_seen25a["last_check"] == "2026-12-12T08:00:00Z"
      and _fin25a["offset"] == 107
      and _fin25a["last_poll"] == "2026-12-12T08:25:00Z",
      f"rcs={_rcs25a} state={_fin25a} seen={_fin_seen25a}")

# (ب) Symmetric: origin has the newer offset / last_poll, the
# working tree is stale on those but carries the newer last_check.
_rcs25b, _fin25b, _fin_seen25b, _n25b, _log25b = _second_sync25(
    _seed25a, _seed_seen25a,
    dict(_seed25a, offset=200,
         last_poll="2026-12-12T09:00:00Z"),
    _seed_seen25a,
    [(dict(_seed25a, offset=105,
           last_check="2026-12-12T08:30:00Z",
           last_poll="2026-12-12T07:00:00Z"), _seed_seen25a),
     (dict(_seed25a, offset=106,
           last_check="2026-12-12T08:30:00Z",
           last_poll="2026-12-12T07:15:00Z"), _seed_seen25a)])
check("T25b push-state second sync: origin max(offset) + newest "
      "last_poll survive a stale working tree, its newer last_check "
      "kept",
      _rcs25b == [0, 0]
      and _fin25b["offset"] == 200
      and _fin25b["last_poll"] == "2026-12-12T09:00:00Z"
      and _fin25b["last_check"] == "2026-12-12T08:30:00Z",
      f"rcs={_rcs25b} state={_fin25b}")

# (ج) Merged state equals origin: a stale overwrite of an up-to-date
# clone merges back to exactly origin's files — nothing to commit,
# exit 0, no new commit on origin.
_newer25c = dict(_seed25a, offset=200,
                 last_check="2026-12-12T08:00:00Z",
                 last_check_attempt="2026-12-12T08:00:00Z",
                 last_poll="2026-12-12T09:00:00Z")
_newer_seen25c = {"guids": ["g-new1", "g-old"],
                  "seen_at": {"g-new1": "2026-12-12T08:00:00Z",
                              "g-old": "2026-12-12T06:00:00Z"},
                  "last_check": "2026-12-12T08:00:00Z"}
_rcs25c, _fin25c, _fin_seen25c, _n25c, _log25c = _second_sync25(
    _newer25c, _newer_seen25c, None, None,
    [(_seed25a, _seed_seen25a)])
check("T25c push-state: stale overwrite merging back to origin is a "
      "no-op (nothing to commit, no new origin commit)",
      _rcs25c == [0] and _n25c == 1
      and "nothing to commit" in _log25c
      and _fin25c == _newer25c and _fin_seen25c == _newer_seen25c,
      f"rcs={_rcs25c} commits={_n25c} state={_fin25c}")

# (د) Fetch failure is loud and fatal BEFORE any commit: never push
# (or even commit) unmerged state.
_base25d = tempfile.mkdtemp(prefix="rss-t25-fetch-", dir=TMP)
_repo25d = os.path.join(_base25d, "work")
_env25d = dict(os.environ, GIT_AUTHOR_NAME="t",
               GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
subprocess.run(["git", "init", "-q", "-b", "main", _repo25d],
               check=True, capture_output=True, env=_env25d)
subprocess.run(["git", "-C", _repo25d, "remote", "add", "origin",
                os.path.join(_base25d, "no-such-remote.git")],
               check=True, capture_output=True, env=_env25d)
_write_state25(os.path.join(_repo25d, "bot-state.json"), _seed25a)
_write_state25(os.path.join(_repo25d, "seen.json"), _seed_seen25a)
subprocess.run(["git", "-C", _repo25d, "add", "-A"], check=True,
               capture_output=True, env=_env25d)
subprocess.run(["git", "-C", _repo25d, "commit", "-q", "-m", "seed"],
               check=True, capture_output=True, env=_env25d)
_head25d = subprocess.run(["git", "-C", _repo25d, "rev-parse", "HEAD"],
                          check=True, capture_output=True,
                          text=True, env=_env25d).stdout.strip()
_write_state25(os.path.join(_repo25d, "bot-state.json"),
               dict(_seed25a, offset=105))
_r25d = subprocess.run(
    ["bash", os.path.join(SRC, ".github", "scripts", "push-state.sh"),
     "Loop state sync"], cwd=_repo25d, env=_stub_env(),
    capture_output=True, text=True, timeout=60)
_head25d_after = subprocess.run(
    ["git", "-C", _repo25d, "rev-parse", "HEAD"], check=True,
    capture_output=True, text=True, env=_env25d).stdout.strip()
check("T25d push-state: fetch failure exits non-zero before "
      "committing (never pushes unmerged state)",
      _r25d.returncode != 0 and _head25d_after == _head25d
      and "git fetch origin main failed" in
      (_r25d.stdout + _r25d.stderr),
      f"rc={_r25d.returncode} head_moved={_head25d_after != _head25d}")

# ------------------------------------------------------------------ T26
# FeedPulse hardening (1 Jan 2027): safe seen pruning + public-log
# cleanup. The always-merge in push-state.sh used to resurrect pruned
# guids from origin, defeating weekly pruning; merge-seen.py now
# prunes AFTER the union (newest KEEP=200 + pending-delivery guids
# protected, deliveries never dropped). COMSS items 20116 / 22179 /
# 23381 (the ones that repeated in Dec 2026) are covered by name.
_COMSS = [f"https://www.comss.ru/page.php?id={i}"
          for i in (20116, 22179, 23381)]
# 500 guids: 497 old fillers + the 3 COMSS items as the NEWEST seen.
_old26 = {f"https://example.com/old-{i:03d}":
          f"2026-11-{(i % 28) + 1:02d}T{i % 24:02d}:00:00Z"
          for i in range(497)}
_seen26 = dict(_old26)
for _j, _g in enumerate(_COMSS):
    _seen26[_g] = f"2026-12-2{5 + _j}T18:30:23Z"
_full26 = {"guids": sorted(_seen26), "seen_at": dict(_seen26),
           "last_check": "2026-12-27T18:30:23Z"}
_pruned26, _rem26 = maint.prune_seen(_full26)
check("T26a prune bound: 500 -> 200 newest, COMSS 20116/22179/23381 kept",
      len(_pruned26["guids"]) == 200 and _rem26 == 300
      and all(g in _pruned26["guids"] for g in _COMSS)
      and set(_pruned26["seen_at"]) == set(_pruned26["guids"]),
      f"kept={len(_pruned26['guids'])} removed={_rem26}")
# Anti-resurrection: merging the pruned file (ours) with the FULL
# stale origin copy (theirs) must NOT bring pruned guids back.
_o26 = os.path.join(TMP, "t26-ours.json")
_t26p = os.path.join(TMP, "t26-theirs.json")
_m26 = os.path.join(TMP, "t26-out.json")
json.dump(_pruned26, open(_o26, "w", encoding="utf-8"))
json.dump(_full26, open(_t26p, "w", encoding="utf-8"))
_r26 = _sp.run([sys.executable, _merge_seen, _o26, _t26p, _m26],
               capture_output=True, text=True)
_merged26 = json.load(open(_m26, encoding="utf-8"))
check("T26b merge-seen post-union prune: origin cannot resurrect "
      "pruned guids, COMSS 20116/22179/23381 survive",
      _r26.returncode == 0 and len(_merged26["guids"]) == 200
      and all(g in _merged26["guids"] for g in _COMSS)
      and _merged26["guids"] == _pruned26["guids"],
      f"merged={len(_merged26['guids'])}")
# Pending delivery protection: even the OLDEST guid (COMSS 22179 with
# an in-flight per-chat delivery) is never pruned, in both pruners,
# and its deliveries record survives whole.
_pend26 = {"guids": sorted(_seen26), "seen_at": dict(_seen26),
           "deliveries": {_COMSS[1]: {"111": "sent"}},
           "last_check": "2026-12-27T18:30:23Z"}
_oldest26 = dict(_pend26)
_oldest26["seen_at"] = dict(_seen26, **{_COMSS[1]: "2020-01-01T00:00:00Z"})
_pruned_p26, _ = maint.prune_seen(_oldest26)
json.dump(_oldest26, open(_o26, "w", encoding="utf-8"))
json.dump({"guids": [], "seen_at": {}}, open(_t26p, "w", encoding="utf-8"))
_r26c = _sp.run([sys.executable, _merge_seen, _o26, _t26p, _m26],
                capture_output=True, text=True)
_merged_p26 = json.load(open(_m26, encoding="utf-8"))
check("T26c pending-delivery COMSS 22179 never pruned (oldest seen_at), "
      "deliveries record preserved, bound = 200 + 1 protected",
      _COMSS[1] in _pruned_p26["guids"]
      and len(_pruned_p26["guids"]) == 201
      and _pruned_p26["deliveries"] == {_COMSS[1]: {"111": "sent"}}
      and _r26c.returncode == 0
      and _COMSS[1] in _merged_p26["guids"]
      and len(_merged_p26["guids"]) == 201
      and _merged_p26["deliveries"] == {_COMSS[1]: {"111": "sent"}},
      f"maint={len(_pruned_p26['guids'])} merge={len(_merged_p26['guids'])}")
# Floor: at or under KEEP nothing is pruned (seen never regresses
# below the safe floor through pruning).
_small26 = {"guids": list(_COMSS), "seen_at":
            {g: _seen26[g] for g in _COMSS}}
_pruned_s26, _rem_s26 = maint.prune_seen(_small26)
check("T26d under the floor: COMSS 20116/22179/23381 all kept, 0 removed",
      _rem_s26 == 0 and sorted(_pruned_s26["guids"]) == sorted(_COMSS))
# KEEP stays in sync between the two pruners.
_merge_src26 = open(_merge_seen, encoding="utf-8").read()
check("T26e KEEP bound identical in maintenance.py and merge-seen.py (200)",
      maint.KEEP == 200 and "\nKEEP = 200" in _merge_src26)
# Public-log cleanup: no print/echo in shipped code emits a chat id
# value or card/message text. Source-level guard (the live-log
# inspection is done on a real Actions run, outside the suite).
_log_src26 = ""
for _p26 in ("bot.py", "generate_feed.py", "maintenance.py",
             os.path.join(".github", "scripts", "stub-telegram.py")):
    _log_src26 += open(os.path.join(SRC, _p26), encoding="utf-8").read()
_prints26 = [ln for ln in _log_src26.splitlines() if "print(" in ln]
check("T26f public logs: no print emits chat_id value or message text",
      not any("chat_id" in ln and "{" in ln for ln in _prints26)
      and not any("params.get('text')" in ln and ":80" in ln
                  for ln in _prints26)
      and "value withheld from public log" in _log_src26
      and "post failed {it['link']}: {e}" in _log_src26,
      f"prints={len(_prints26)}")


print()
print(f"TOTAL: {len(PASS)} passed, {len(FAIL)} failed")
print(f"PASS {len(PASS)} / FAIL {len(FAIL)}")
if FAIL:
    print("FAILED:", ", ".join(FAIL))
    sys.exit(1)
