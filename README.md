# site-to-rss

حوّل أي قسم في موقع بيتحدّث يومياً إلى رابط RSS بالصور — ويتحدّث لوحده كل يوم.

## الفيدات الحية

بعد تفعيل GitHub Pages على الريبو ده، الفيدات بتكون على:

- **COMSS.RU — Club (بесплатные лицензии):**
  `https://shekomorad09.github.io/site-to-rss/comss-club.xml`

## إزاي بيشتغل لوحده

- ملف `.github/workflows/update-feeds.yml` بيشغّل `generate_feed.py`
  كل يوم 06:00 UTC (08:00 بتوقيت القاهرة) عن طريق GitHub Actions.
- السكربت بيسحب صفحة القسم، وبعدين صفحة كل خبر عشان الوصف الكامل
  وصورة الغلاف، ويولّد ملف XML جديد.
- لو فيه جديد، الـ workflow بيعمل commit تلقائياً، وGitHub Pages
  بيقدّم الملف المحدّث على نفس الرابط — من غير أي تدخل.

## تشغيل محلي

```sh
python3 generate_feed.py            # كل المصادر
python3 generate_feed.py comss-club # مصدر واحد
```

من غير أي مكتبات خارجية — Python 3 بس.

## إضافة موقع جديد

ضيف مدخل في `SOURCES` في `generate_feed.py` + دالة قراءة صغيرة
(`parse_*` للقسم، و`enrich_*` لصفحة الخبر لو محتاج الوصف الكامل
والصورة الكبيرة). شوف `parse_comss_list` و`enrich_comss` كمثال.

## ملحوظات تقنية

- `comss.ru` بيبعت الصفحة بترميز windows-1251 ومضغوطة gzip —
  السكربت بيكتشف الترميز من الـ meta وبيفك الضغط لوحده.
- السحب مهذّب: طلب واحد كل ~0.4 ثانية، وUser-Agent متصفح عادي.
