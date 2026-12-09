#!/usr/bin/env python3
"""site-to-rss — حوّل أي قسم في موقع بيتحدّث يومياً إلى رابط RSS بالصور.

المصادر معرّفة في sources.json (مش جوه الكود):
    كل مصدر: اسم + رابط القسم + نوع المحوّل (comss / giveaway /
    generic / rss) + القالب بتاعه من templates.json.

المحوّلات:
    comss   — قراءة مخصوصة لـ comss.ru (نفس الإخراج القديم بالظبط).
    giveaway — بطاقة عرض اليوم الواحدة في giveawayoftheday.com.
    generic — (أ) لو الموقع عنده RSS/Atom معلن في <link> بيستخدمه؛
              (ب) غير كده قارئ HTML عام (article / بطاقات / عناوين).
              لو مفيش ولا عنصر بيرجع قايمة فاضية، والمعنى: الموقع ده
              محتاج محوّل مخصوص، مش فيد فاضي.
    rss     — رابط الفيد نفسه (RSS 2.0 أو Atom) يتسحب ويتحوّل زي ما هو.

الاستخدام:
    python3 generate_feed.py                 # يولّد كل المصادر
    python3 generate_feed.py comss-club      # مصدر واحد بس
الناتج: ملف ‎.xml جنب السكربت. من غير أي مكتبات خارجية — Python 3 بس.
"""

import gzip
import json
import os
import re
import sys
import time
import html as htmlmod
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen
from urllib.parse import urljoin
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET


class FeedFetchError(Exception):
    """The source's list page could not be fetched at all (network /
    HTTP error). Raised by fetch_items so the caller can tell a
    fetch failure apart from a genuinely empty result (which returns
    [] and keeps the old XML file)."""


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) "
      "Gecko/20100101 Firefox/132.0")
# مجلد السكربت نفسه — يشتغل من أي مكان (جهازك، أو GitHub Actions)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def fetch(url, timeout=30):
    req = Request(url, headers={"User-Agent": UA,
                                "Accept": "text/html,application/xhtml+xml"})
    with urlopen(req, timeout=timeout) as r:
        raw = r.read()
        # بعض السيرفرات (زي comss.ru) بتبعت gzip حتى من غير ما نطلبه
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return raw


def head_info(url, timeout=15):
    """Content-Length + Content-Type للصورة (عشان الـ enclosure يكون صح)."""
    req = Request(url, method="HEAD", headers={"User-Agent": UA})
    try:
        with urlopen(req, timeout=timeout) as r:
            return (r.headers.get("Content-Length", "0"),
                    r.headers.get("Content-Type", "image/jpeg"))
    except Exception:
        return ("0", "image/jpeg")


def decode_html(raw):
    m = re.search(br"charset=([a-z0-9\-_]+)", raw[:4000], re.I)
    enc = m.group(1).decode("ascii", "ignore") if m else "utf-8"
    try:
        return raw.decode(enc)
    except (LookupError, UnicodeDecodeError):
        return raw.decode(enc, errors="ignore")


def clean_text(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    return htmlmod.unescape(re.sub(r"\s+", " ", s)).strip()


def rfc822(date_str):
    """2026-12-06 -> Sat, 06 Dec 2026 08:00:00 GMT"""
    d = datetime.strptime(date_str.strip(), "%Y-%m-%d")
    return d.strftime("%a, %d %b %Y 08:00:00 GMT")


def normalize_date(s):
    """أي صيغة تاريخ شائعة -> YYYY-MM-DD، أو "" لو مش تاريخ."""
    s = (s or "").strip()
    if not s:
        return ""
    try:
        return parsedate_to_datetime(s).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        pass
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%Y/%m/%d",
                "%d %b %Y", "%d %B %Y", "%B %d, %Y", "%b %d, %Y",
                "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%dT%H:%M:%SZ", "%a, %d %b %Y %H:%M:%S %Z",
                "%a, %d %b %Y %H:%M:%S GMT"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        built = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        try:
            return datetime.strptime(built, "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            return ""
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", s)
    if m:
        built = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
        try:
            return datetime.strptime(built, "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            return ""
    return ""


CAIRO_TZ = ZoneInfo("Africa/Cairo")


def cairo_today(now=None):
    """Cairo calendar date. `now` (an aware datetime) is injectable
    so tests can freeze the day; defaults to right now (UTC)."""
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(CAIRO_TZ).date()


def filter_recent_items(items, today=None):
    """Keep only items dated today or yesterday (Cairo calendar
    dates); drop future-dated, older, and undated items.

    COMSS prints Moscow dates; Cairo (UTC+2) vs Moscow (UTC+3) agree
    except ~1 h around midnight, and the today+yesterday window
    neutralizes that edge."""
    if today is None:
        today = cairo_today()
    yesterday = today - timedelta(days=1)
    kept = []
    for it in items:
        d = normalize_date(it.get("date") or "")
        if not d:
            continue
        try:
            dd = date.fromisoformat(d)
        except ValueError:
            continue
        if dd == today or dd == yesterday:
            kept.append(it)
    return kept


def load_sources(path=None):
    path = path or os.path.join(BASE_DIR, "sources.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- adapters
def parse_comss_list(html, base):
    """صفحة القسم في comss.ru: 15 عنصر في div.row لكل واحد أيقونة + عنوان
    + تاريخ + مشاهدات + وصف مختصر."""
    items = []
    blocks = re.split(r'<div class="row" style="margin-bottom:30px;">', html)[1:]
    for b in blocks:
        m_img = re.search(r'<img class="img-icon" src="([^"]+)"', b)
        m_title = re.search(
            r'<div class="list_title clip"><a href="([^"]+)">([^<]+)</a>', b)
        m_date = re.search(
            r'label-date"><span class="glyphicon glyphicon-time"[^<]*</span>\s*'
            r"(\d{4}-\d{2}-\d{2})", b)
        m_views = re.search(
            r'label-date"><span class="glyphicon glyphicon-eye-open"[^<]*'
            r"</span>\s*([\d\s]+)</span>", b)
        m_desc = re.search(r'<div class="list_desc clip"[^>]*>(.*?)</div>',
                           b, re.S)
        if not m_title:
            continue
        link = urljoin(base, htmlmod.unescape(m_title.group(1)))
        desc = ""
        if m_desc:
            desc = clean_text(m_desc.group(1))
        items.append({
            "link": link,
            "title": clean_text(m_title.group(2)),
            "icon": m_img.group(1) if m_img else "",
            "date": m_date.group(1) if m_date else "",
            "views": re.sub(r"\s+", "", m_views.group(1)) if m_views else "",
            "short_desc": desc,
        })
    return items


def enrich_comss(item, polite_sleep=0.4):
    """صفحة الخبر: الوصف الكامل (meta description) + صورة الغلاف (og:image)."""
    try:
        html = decode_html(fetch(item["link"]))
    except Exception as e:
        print(f"  ! detail failed {item['link']}: {e}")
        return item
    m = re.search(r'<meta name="description" content="([^"]*)"', html)
    if m:
        item["desc"] = htmlmod.unescape(m.group(1)).strip()
    m = re.search(r'og:image" content="([^"]*)"', html)
    if m:
        item["image"] = htmlmod.unescape(m.group(1))
    time.sleep(polite_sleep)
    return item


def parse_giveaway_list(html, base):
    """الصفحة الرئيسية في giveawayoftheday.com: بطاقة عرض اليوم الواحدة
    في div.col1.giveaway_day — عنوان + رابط + تاريخ + وصف + سعر قديم
    + صورة. عنصر واحد بس في اليوم، وبيتغيّر كل يوم.
    (ملحوظة: فيه بلوك تاني اسمه giveaway_day للعرض الطويل
    Exclusive — مش هو المطلوب، فالمطابقة على col1 حصراً.)"""
    m = re.search(r'<div class="col1 giveaway_day\b', html)
    if not m:
        return []
    seg = html[m.start():m.start() + 6000]
    m_title = re.search(
        r'<div class="giveaway_title">\s*<a href="([^"]+)">([^<]+)</a>',
        seg)
    if not m_title:
        return []
    link = urljoin(base, htmlmod.unescape(m_title.group(1)))
    title = clean_text(m_title.group(2))
    m_img = re.search(
        r'<div class="giveaway_img">\s*<img[^>]+src="([^"]+)"', seg)
    img = ""
    if m_img:
        img = urljoin(base, htmlmod.unescape(m_img.group(1)))
    m_date = re.search(r'<div class="giveaway_date">([^<]+)</div>', seg)
    date = normalize_date(m_date.group(1)) if m_date else ""
    m_desc = re.search(r'<div class="giveaway_descr">([^<]*)</div>', seg)
    desc = clean_text(m_desc.group(1)) if m_desc else ""
    m_price = re.search(r'<div class="old_price">([^<]+)</div>', seg)
    price = clean_text(m_price.group(1)) if m_price else ""
    if price:
        desc = (f"{desc} (was {price} — free today)" if desc
                else f"Free today (was {price})")
    return [{
        "link": link,
        "guid": link,
        "title": title,
        "icon": img,
        "image": img,
        "date": date,
        "views": "",
        "short_desc": desc,
        "desc": desc,
    }]


def enrich_giveaway(item, polite_sleep=0.4):
    """صفحة العرض: الوصف الكامل (meta description) + صورة الغلاف
    (og:image)؛ لو مفيش og:image تتساب صورة البطاقة."""
    try:
        html = decode_html(fetch(item["link"]))
    except Exception as e:
        print(f"  ! detail failed {item['link']}: {e}")
        return item
    m = re.search(r'<meta name="description" content="([^"]*)"', html)
    if m:
        item["desc"] = htmlmod.unescape(m.group(1)).strip()
    m = re.search(r'og:image" content="([^"]*)"', html)
    if m:
        item["image"] = htmlmod.unescape(m.group(1))
    elif item.get("icon"):
        item["image"] = item["icon"]
    time.sleep(polite_sleep)
    return item


# ------------------------------------------------------- RSS / Atom
FEED_NS = {"media": "http://search.yahoo.com/mrss/",
           "atom": "http://www.w3.org/2005/Atom"}


def _strip_ns(tag):
    return tag.rsplit("}", 1)[-1]


def parse_feed_xml(text, base, today=None):
    """RSS 2.0 أو Atom -> نفس شكل عناصر المحوّلات التانية.
    Day filter (9 Dec 2026): only today + yesterday items are kept —
    a rolling mirror feed must never re-surface week-old offers."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    items = []
    for el in root.iter():
        tag = _strip_ns(el.tag)
        if tag not in ("item", "entry"):
            continue
        title = link = desc = date = img = guid = ""
        for ch in el:
            t = _strip_ns(ch.tag)
            if t == "title":
                title = clean_text(ch.text)
            elif t == "link":
                if ch.text and ch.text.strip():
                    link = ch.text.strip()
                elif ch.get("href"):
                    link = ch.get("href")
            elif t in ("guid", "id"):
                # المعرّف الثابت للعنصر — قد يختلف عن الرابط (مثلاً
                # comss-16682 مقابل رابط الصفحة الكامل). يتسجّل عشان
                # منع التكرار يقارن بالمعرّف أو بالرابط، أيهما يطابق.
                if ch.text and ch.text.strip():
                    guid = ch.text.strip()
            elif t in ("description", "summary", "content"):
                raw = ch.text or ""
                if not desc:
                    desc = clean_text(raw)
                if not img:
                    m = re.search(r'<img[^>]+src="([^"]+)"', raw)
                    if m:
                        img = urljoin(base, htmlmod.unescape(m.group(1)))
            elif t in ("pubDate", "published", "updated"):
                date = normalize_date(ch.text or "")
            elif t == "enclosure" and (ch.get("type") or "").startswith("image"):
                img = urljoin(base, ch.get("url") or "")
            elif t == "content" and ch.get("url"):
                img = urljoin(base, ch.get("url"))
        if title and link:
            items.append({
                "link": urljoin(base, link),
                "title": title,
                "guid": guid,
                "icon": img,
                "date": date,
                "views": "",
                "short_desc": desc,
                "desc": desc,
                "image": img,
            })
    return filter_recent_items(items, today=today)


def detect_feed_url(html, base):
    """<link rel=alternate type=rss/atom> في الصفحة -> رابط الفيد، أو None."""
    for m in re.finditer(
            r'<link[^>]+rel=["\']alternate["\'][^>]*>', html, re.I):
        tag = m.group(0)
        if re.search(r'type=["\']application/(rss\+xml|atom\+xml)["\']',
                     tag, re.I):
            href = re.search(r'href=["\']([^"\']+)["\']', tag, re.I)
            if href:
                return urljoin(base, htmlmod.unescape(href.group(1)))
    return None


def looks_like_feed(text):
    head = text.lstrip()[:500].lower()
    return head.startswith("<?xml") and ("<rss" in head or "<feed" in head) \
        or head.startswith("<rss") or head.startswith("<feed")


# ------------------------------------------------------- generic HTML
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})|(\d{2}\.\d{2}\.\d{4})"
                      r"|(\d{2}/\d{2}/\d{4})")


def _parse_block(b, base):
    # أول رابط فيه نص حقيقي (مش رابط أيقونة — صورته بس من غير نص)
    title = link = ""
    for m_a in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, re.S):
        t = clean_text(m_a.group(2))
        if len(t) >= 3:
            title, link = t, urljoin(base, htmlmod.unescape(m_a.group(1)))
            break
    if not title or link.startswith("javascript:") or link == base:
        return None
    m_img = re.search(r'<img[^>]+src="([^"]+)"', b)
    icon = ""
    if m_img:
        src = htmlmod.unescape(m_img.group(1))
        if src.startswith("http"):
            icon = src
    date = ""
    m_time = re.search(r'<time[^>]+datetime="([^"]+)"', b, re.I)
    if m_time:
        date = normalize_date(m_time.group(1))
    if not date:
        m_d = _DATE_RE.search(clean_text(b))
        if m_d:
            date = normalize_date(m_d.group(0))
    desc = ""
    m_p = re.search(r"<p[^>]*>(.*?)</p>", b, re.S)
    if m_p:
        desc = clean_text(m_p.group(1))[:400]
    return {"link": link, "title": title, "icon": icon, "date": date,
            "views": "", "short_desc": desc}


def parse_generic_list(html, base):
    """قارئ HTML عام: article، أو بطاقات (item/post/card/entry)،
    أو عناوين h2/h3 فيها روابط، أو صفوف Bootstrap متكررة (div.row).
    قايمة فاضية = الموقع محتاج محوّل مخصوص."""
    blocks = re.findall(r"<article\b.*?</article>", html, re.S | re.I)
    if len(blocks) < 3:
        blocks = re.findall(
            r'<div[^>]+class="[^"]*\b(item|post|card|entry|news|article|'
            r'list-item)\b[^"]*"[^>]*>.*?</div>', html, re.S | re.I)
    if len(blocks) < 3:
        blocks = re.findall(r"<h[23]\b.*?</h[23]>", html, re.S | re.I)
    items, seen = [], set()
    for b in blocks:
        it = _parse_block(b, base)
        if it and it["link"] not in seen:
            seen.add(it["link"])
            items.append(it)
    if len(items) < 3:
        # صفوف متكررة (نمط Bootstrap الشائع): قسّم عليها بدل ما تطابقها
        parts = re.split(r'<div[^>]*class="[^"]*\brow\b[^"]*"[^>]*>',
                         html)[1:]
        row_items, row_seen = [], set()
        for p in parts:
            it = _parse_block(p, base)
            if it and it["link"] not in row_seen:
                row_seen.add(it["link"])
                row_items.append(it)
        if len(row_items) > len(items):
            items = row_items
    return items


def enrich_generic(item, polite_sleep=0.4):
    """صفحة الخبر: meta description + og:image (أو أول صورة كبيرة)."""
    try:
        html = decode_html(fetch(item["link"]))
    except Exception as e:
        print(f"  ! detail failed {item['link']}: {e}")
        return item
    m = re.search(r'<meta name="description" content="([^"]*)"', html)
    if m:
        item["desc"] = htmlmod.unescape(m.group(1)).strip()
    m = re.search(r'og:image" content="([^"]*)"', html)
    if m:
        item["image"] = htmlmod.unescape(m.group(1))
    elif item.get("icon"):
        item["image"] = item["icon"]
    time.sleep(polite_sleep)
    return item


ADAPTERS = {
    "comss": {"parse_list": parse_comss_list, "enrich": enrich_comss},
    "giveaway": {"parse_list": parse_giveaway_list,
                 "enrich": enrich_giveaway},
    "generic": {"parse_list": parse_generic_list,
                "enrich": enrich_generic},
    "rss": {"parse_list": parse_feed_xml, "enrich": enrich_generic},
}


def fetch_items(key, src, today=None):
    """يسحب القسم ويرجع (items, how) — how: اسم الطريقة اللي اشتغلت.

    Day filter (9 Dec 2026): the comss adapter and the rss /
    discovered-feed paths keep only today + yesterday items (Cairo
    dates); generic-html and giveaway are unfiltered — generic has no
    reliable date and giveaway is a single daily card.

    Raises FeedFetchError if the list page itself cannot be fetched
    (network / HTTP error) — the caller must not mistake that for an
    empty result. A failed *discovered* feed below is different: it
    falls through to the generic reader by design.
    """
    adapter = src.get("adapter", "generic")
    try:
        html = decode_html(fetch(src["list_url"]))
    except Exception as e:
        raise FeedFetchError(
            f"fetch failed for {src['list_url']}: {e}") from e
    if adapter == "rss" or looks_like_feed(html):
        return parse_feed_xml(html, src["base"], today=today), "rss-feed"
    if adapter == "comss":
        return (filter_recent_items(
                    parse_comss_list(html, src["base"]), today=today),
                "comss")
    if adapter == "giveaway":
        return parse_giveaway_list(html, src["base"]), "giveaway"
    feed_url = detect_feed_url(html, src["base"])
    if feed_url:
        try:
            feed_html = decode_html(fetch(feed_url))
            items = parse_feed_xml(feed_html, src["base"], today=today)
            if items:
                return items, "rss-discovered"
        except Exception as e:
            print(f"  ! discovered feed failed {feed_url}: {e}")
    return parse_generic_list(html, src["base"]), "generic-html"


# ------------------------------------------------------------------- build
def build_feed(key, out_path, sources=None, today=None):
    sources = sources or load_sources()
    src = sources[key]
    print(f"[{key}] fetching list: {src['list_url']}")
    items, how = fetch_items(key, src, today=today)
    print(f"[{key}] {len(items)} items via {how}")
    if not items:
        # أمان: فيد فاضي ماينفعش يمسح القديم — سيب الملف زي ما هو.
        print(f"[{key}] WARNING: 0 items — keeping old file, "
              "this source needs a custom adapter")
        return []
    adapter = ADAPTERS.get(src.get("adapter", "generic"),
                           ADAPTERS["generic"])
    for it in items:
        adapter["enrich"](it)

    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    out = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">')
    out.append("<channel>")
    out.append(f"<title>{htmlmod.escape(src['channel_title'])}</title>")
    out.append(f"<link>{src['channel_link']}</link>")
    out.append(f"<description>{htmlmod.escape(src['channel_desc'])}</description>")
    out.append(f"<language>{src['language']}</language>")
    out.append(f"<lastBuildDate>{now}</lastBuildDate>")
    # ملحوظة: atom:link rel=self يتضاف لما الفيد يتستضيف على رابط حقيقي،
    # ويكون href هو رابط ملف الـ XML نفسه — مش رابط صفحة المصدر.
    for it in items:
        title = htmlmod.escape(it["title"])
        link = htmlmod.escape(it["link"])
        desc_text = it.get("desc") or it.get("short_desc") or ""
        img = it.get("image") or it.get("icon") or ""
        views = it.get("views", "")
        body = ""
        if img:
            body += (f'<p><img src="{htmlmod.escape(img)}" '
                     f'alt="{title}" /></p>')
        if desc_text:
            body += f"<p>{htmlmod.escape(desc_text)}</p>"
        if views:
            body += f"<p>👁 {htmlmod.escape(views)}</p>"
        out.append("<item>")
        out.append(f"<title>{title}</title>")
        out.append(f"<link>{link}</link>")
        out.append(f"<guid isPermaLink=\"true\">{link}</guid>")
        if it.get("date"):
            try:
                out.append(f"<pubDate>{rfc822(it['date'])}</pubDate>")
            except ValueError:
                # تاريخ تالف وصل لحد هنا — يتساب من غير pubDate
                # بدل ما يفشّل الفيد كله.
                print(f"[{key}] WARNING: bad date {it['date']!r} "
                      f"for {it['link']}, skipping pubDate")
        out.append(f"<description><![CDATA[{body}]]></description>")
        if img:
            length, ctype = head_info(img)
            out.append(f"<enclosure url=\"{htmlmod.escape(img)}\" "
                       f"length=\"{length}\" type=\"{ctype}\" />")
            out.append(f"<media:content url=\"{htmlmod.escape(img)}\" "
                       f"type=\"{ctype}\" medium=\"image\" />")
        out.append("</item>")
    out.append("</channel>")
    out.append("</rss>")
    xml = "\n".join(out) + "\n"
    # تحقق قبل الكتابة: لو الـ XML بايظ مينفعش يمسح القديم السليم.
    ET.fromstring(xml)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(xml)
    os.replace(tmp_path, out_path)
    print(f"[{key}] OK -> {out_path} ({len(xml)} bytes, "
          f"{len(items)} items, valid XML)")
    return items


if __name__ == "__main__":
    sources = load_sources()
    keys = sys.argv[1:] or list(sources)
    for k in keys:
        if k not in sources:
            print(f"unknown source: {k} (available: {', '.join(sources)})")
            continue
        build_feed(k, f"{BASE_DIR}/{k}.xml", sources)
