#!/usr/bin/env python3
"""Refresh prices.json from the Cabinet portal's basic-goods averages, as republished daily
by two independent outlets (Al-Masry Al-Youm and Masrawy).

Rules:
- Never write a value that fails validation; any failure leaves prices.json untouched.
- The portal's own table is not reachable (its site fails its own certificate check and its
  price API returns server errors), so every figure here is a relayed average, never "official".
- An item is marked "confirmed" only when both relays agree on the same item, on the same day,
  with the exact same figure (any difference makes it disputed). Otherwise "disputed" (both values kept) or "single_source".
"""
import re, json, html, sys, datetime, urllib.request, urllib.parse

UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36'}
MON = {'يناير':1,'فبراير':2,'مارس':3,'أبريل':4,'ابريل':4,'مايو':5,'يونيو':6,'يوليو':7,'أغسطس':8,'اغسطس':8,'سبتمبر':9,'أكتوبر':10,'اكتوبر':10,'نوفمبر':11,'ديسمبر':12}
BND = {'rice':(10,200),'sugar':(10,200),'flour':(8,150),'fava':(15,250),'pasta':(8,150),'egg':(0.8,12),'oil':(30,400)}
LABEL = {
 'rice':'أرز معبأ',
 'sugar':'سكر معبأ',
 'flour':'دقيق معبأ',
 'fava':'فول معبأ',
 'pasta':'مكرونة سائبة',
 'egg':'بيض، كرتونة 30 بيضة',
 'oil':'زيت عباد الشمس (أصناف متنوعة)',
}
SHARED = ('rice','fava','flour','sugar','oil')   # items both outlets report with the same definition
N = r'(\d+(?:\.\d+)?)'
PAT = {
 'rice':  r'ا\s?لأرز المعبأ.{0,80}?(?:نحو|سجل)\s*:?\s*'+N,
 'fava':  r'الفول المعبأ(?!\s*\(مجروش).{0,80}?(?:نحو|سجل)\s*:?\s*'+N,
 'flour': r'الدقيق المعبأ.{0,80}?(?:نحو|سجل)\s*:?\s*'+N,
 'sugar': r'السكر المعبأ.{0,80}?(?:نحو|سجل)\s*:?\s*'+N,
 'oil':   r'زيت عباد الشمس.{0,100}?(?:نحو|سجل)\s*:?\s*'+N,
 'pasta': r'المكرونة السائبة\s*'+N,
}
# Masrawy prints "كيلو الأرز المعبأ: 34.95 جنيه." on one line.
MPAT = {
 'rice':  r'الأرز المعبأ\s*:?\s*'+N,
 'fava':  r'الفول المعبأ\s*:?\s*'+N,
 'flour': r'الدقيق المعبأ\s*:?\s*'+N,
 'sugar': r'السكر المعبأ\s*:?\s*'+N,
 'oil':   r'زيت عباد الشمس\s*:?\s*'+N,
}
PRIMARY = 'المصري اليوم'
SECOND = 'مصراوي'
SOURCE = 'متوسط منشور في الصحافة عن أسعار السوق (المصري اليوم ومصراوي)'


def get(u, data=None, h=None):
    r = urllib.request.Request(u, data=data, headers={**UA, **(h or {})})
    return urllib.request.urlopen(r, timeout=40).read().decode('utf8', 'ignore')


DAY = {'الاثنين': 0, 'الإثنين': 0, 'الثلاثاء': 1, 'الأربعاء': 2, 'الخميس': 3,
       'الجمعة': 4, 'السبت': 5, 'الأحد': 6}


def title_date(t):
    m = re.search(r'(\d{1,2})\s+(\S+)\s+(20\d\d)', t)
    if not m or m.group(2) not in MON:
        return None
    try:
        return datetime.date(int(m.group(3)), MON[m.group(2)], int(m.group(1)))
    except ValueError:
        return None


def rss_date(s):
    for f in ('%a, %d %b %Y %H:%M:%S %Z', '%a, %d %b %Y %H:%M:%S'):
        try:
            return datetime.datetime.strptime(s.strip(), f).date()
        except Exception:
            pass
    return None


def item_date(t, pub, today):
    """The day an article is about. Numeric date in the title wins; then a weekday name
    in the title ("اليوم السبت" = that day's prices), kept only when the feed's own
    publication date agrees within a day; otherwise the feed's publication date."""
    d = title_date(t)
    if d:
        return d
    for name, wd in DAY.items():
        if name in t:
            d = today - datetime.timedelta(days=(today.weekday() - wd) % 7)
            if pub and abs((pub - d).days) > 1:
                d = pub
            return d
    return pub


def gdecode(link):
    gid = link.split('/articles/')[1].split('?')[0]
    page = get('https://news.google.com/rss/articles/' + gid)
    sg = re.search(r'data-n-a-sg="([^"]+)"', page).group(1)
    ts = re.search(r'data-n-a-ts="([^"]+)"', page).group(1)
    req = ['Fbv4je', json.dumps(["garturlreq", [["X","X",["X","X"],None,None,1,1,"US:en",None,1,None,None,None,None,None,0,1],"X","X",1,[1,1,1],1,1,None,0,0,None,0], gid, int(ts), sg])]
    r = get('https://news.google.com/_/DotsSplashUi/data/batchexecute',
            ('f.req=' + urllib.parse.quote(json.dumps([[req]]))).encode(),
            {'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8'})
    return json.loads(json.loads(r.split('\n\n')[1])[0][2])[1]


def candidates(domain, must, forbid=(), today=None):
    today = today or datetime.datetime.utcnow().date()
    q = 'سعر الأرز والسلع الأساسية اليوم site:%s when:4d' % domain
    rss = get('https://news.google.com/rss/search?' + urllib.parse.urlencode({'q': q, 'hl': 'ar', 'gl': 'EG', 'ceid': 'EG:ar'}))
    out = []
    for blk in re.findall(r'<item>.*?</item>', rss, re.S):
        mt = re.search(r'<title>(.*?)</title>', blk, re.S)
        ml = re.search(r'<link>(.*?)</link>', blk, re.S)
        mp = re.search(r'<pubDate>(.*?)</pubDate>', blk, re.S)
        if not (mt and ml):
            continue
        t = html.unescape(mt.group(1))
        d = item_date(t, rss_date(mp.group(1)) if mp else None, today)
        if not d:
            continue
        if not all(w in t for w in must):
            continue
        if any(w in t for w in forbid):
            continue
        out.append((d, t, html.unescape(ml.group(1))))
    return sorted(out, reverse=True)


def flat(url):
    t = get(url)
    t = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', t, flags=re.S)
    t = html.unescape(re.sub(r'<[^>]+>', ' ', t))
    return re.sub(r'\s+', ' ', t)


def parse_primary(url):
    t = flat(url)
    if 'بوابة مجلس الوزراء' not in t:
        raise ValueError('not a Cabinet-portal article')
    res = {}
    for k, p in PAT.items():
        m = re.search(p, t)
        if m:
            res[k] = float(m.group(1))
    m = re.search(r'البيض\s*' + N + r'\s*/\s*كرتونة', t)
    if m:
        res['egg'] = round(float(m.group(1)) / 30, 2)
    return res


def parse_second(url):
    t = flat(url)
    if 'بوابة أسعار السلع' not in t and 'مجلس الوزراء' not in t:
        raise ValueError('not a Cabinet-portal article')
    res = {}
    for k, p in MPAT.items():
        m = re.search(p, t)
        if m:
            res[k] = float(m.group(1))
    return res


def fresh(pairs, today):
    for d, t, link in pairs[:5]:
        if (today - d).days > 3 or d > today + datetime.timedelta(days=1):
            continue
        try:
            return d, gdecode(link)
        except Exception as e:
            print('skip', t, repr(e))
    return None, None


def main():
    try:
        cur = json.load(open('prices.json', encoding='utf8'))
    except Exception:
        cur = {'schema': 1, 'estimates': {'week': ''}, 'official': {}}
    today = datetime.datetime.utcnow().date()

    d1, url1 = fresh(candidates('almasryalyoum.com', ('السلع الأساسية', 'الأرز'), ('الشرقية', 'طن'), today), today)
    if not d1:
        print('NO FRESH PRIMARY ARTICLE; prices.json left untouched')
        sys.exit(1)
    vals1 = parse_primary(url1)
    if not vals1:
        print('primary article parsed no values; prices.json left untouched')
        sys.exit(1)

    d2, url2, vals2 = None, None, {}
    try:
        d2, url2 = fresh(candidates('masrawy.com', ('السلع الأساسية',), today=today), today)
        if d2 and d2 == d1:
            vals2 = parse_second(url2)
        else:
            d2, url2 = None, None
    except Exception as e:
        print('second relay unavailable', repr(e))

    written = 0
    for k, v in vals1.items():
        lo, hi = BND[k]
        if not (lo <= v <= hi):
            print('reject bounds', k, v)
            continue
        old = cur['official'].get(k)
        if old and old.get('date') and d1.isoformat() < old['date']:
            continue
        if old and not (0.6 <= v / old['price'] <= 1.67):
            print('reject jump', k, old['price'], v)
            continue
        status, conflict = 'single_source', None
        if k in SHARED and k in vals2:
            v2 = vals2[k]
            if round(v, 2) == round(v2, 2):
                status = 'confirmed'
            else:
                status = 'disputed'
                conflict = {'price': v2, 'relay': SECOND}
        elif k in SHARED:
            status = 'single_source'
        entry = {
            'price': v, 'date': d1.isoformat(), 'label': LABEL[k], 'url': url1,
            'relay': (PRIMARY + ' و' + SECOND) if status == 'confirmed' else PRIMARY, 'status': status, 'conflict': conflict,
        }
        # v1.3 renders the claim from "status": confirmed -> «متوسط منشور»,
        # disputed/single_source -> «غير مؤكد • حط سعرك» with the weekly estimate as the number.
        cur['official'][k] = entry
        written += 1

    cur['schema'] = 1
    cur['generated'] = datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
    cur['source'] = SOURCE
    cur['estimates']['week'] = today.isoformat()
    json.dump(cur, open('prices.json', 'w', encoding='utf8'), ensure_ascii=False, indent=1, sort_keys=True)
    print('article', d1, url1, 'values', vals1, 'second', vals2, 'written', written)


if __name__ == '__main__':
    main()
