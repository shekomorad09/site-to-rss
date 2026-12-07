#!/usr/bin/env python3
"""site-to-rss — حوّل أي قسم في موقع بيتحدّث يومياً إلى رابط RSS بالصور.

الفكرة: كل موقع ليه "محوّل" (adapter) صغير: رابط القسم + طريقة قراءة
العناصر (العنوان، الرابط، الصورة، التاريخ، الوصف). المولّد بيسحب القسم،
وبعدين بيسحب صفحة كل خبر عشان يجيب الوصف الكامل والصورة الكبيرة،
ويطلع ملف RSS 2.0 احترافي (صورة في الوصف + media:content + enclosure).

الاستخدام:
    python3 generate_feed.py                 # يولّد كل المصادر المعرّفة
    python3 generate_feed.py comss-club      # مصدر واحد بس
الناتج: ملف ‎.xml جنب السكربت، جاهز يتستضيف أو يتسحب في قارئ RSS.

إضافة موقع جديد = إضافة مدخل في SOURCES + محوّل قراءة صغير (دالة parse_*).
"""

import gzip
import os
import re
import sys
import time
import html as htmlmod
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urljoin
import xml.etree.ElementTree as ET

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


def rfc822(date_str):
    """2026-12-06 -> Sat, 06 Dec 2026 08:00:00 GMT"""
    d = datetime.strptime(date_str.strip(), "%Y-%m-%d")
    return d.strftime("%a, %d %b %Y 08:00:00 GMT")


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
            desc = re.sub(r"<[^>]+>", "", m_desc.group(1))
            desc = htmlmod.unescape(re.sub(r"\s+", " ", desc)).strip()
        items.append({
            "link": link,
            "title": htmlmod.unescape(re.sub(r"\s+", " ", m_title.group(2))).strip(),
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


SOURCES = {
    "comss-club": {
        "channel_title": "COMSS.RU — Бесплатные лицензии (Club)",
        "channel_link": "https://www.comss.ru/list.php?c=club",
        "channel_desc": ("Бесплатные лицензии, расширенные пробные версии и "
                         "специальные предложения — قسم Club في COMSS.RU"),
        "language": "ru-ru",
        "list_url": "https://www.comss.ru/list.php?c=club",
        "base": "https://www.comss.ru/",
        "parse_list": parse_comss_list,
        "enrich": enrich_comss,
    },
}


# ------------------------------------------------------------------- build
def build_feed(key, out_path):
    src = SOURCES[key]
    print(f"[{key}] fetching list: {src['list_url']}")
    html = decode_html(fetch(src["list_url"]))
    items = src["parse_list"](html, src["base"])
    print(f"[{key}] {len(items)} items on page 1")
    for it in items:
        src["enrich"](it)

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
            out.append(f"<pubDate>{rfc822(it['date'])}</pubDate>")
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
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(xml)
    # تحقق: الملف XML سليم؟
    ET.parse(out_path)
    print(f"[{key}] OK -> {out_path} ({len(xml)} bytes, "
          f"{len(items)} items, valid XML)")
    return items


if __name__ == "__main__":
    keys = sys.argv[1:] or list(SOURCES)
    for k in keys:
        if k not in SOURCES:
            print(f"unknown source: {k} (available: {', '.join(SOURCES)})")
            continue
        build_feed(k, f"{BASE_DIR}/{k}.xml")
