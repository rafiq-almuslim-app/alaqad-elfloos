#!/usr/bin/env python3
"""Refresh prices.json from the Cabinet portal's basic-goods averages, as republished daily by Al-Masry Al-Youm.
Rules: never write a value that fails validation; a failure leaves prices.json untouched (the app keeps what it has)."""
import re, json, html, sys, base64, datetime, urllib.request, urllib.parse
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36'}
MON = {'يناير':1,'فبراير':2,'مارس':3,'أبريل':4,'ابريل':4,'مايو':5,'يونيو':6,'يوليو':7,'أغسطس':8,'اغسطس':8,'سبتمبر':9,'أكتوبر':10,'اكتوبر':10,'نوفمبر':11,'ديسمبر':12}
BND = {'rice':(10,200),'sugar':(10,200),'flour':(8,150),'fava':(15,250),'pasta':(8,150),'egg':(0.8,12),'oil':(30,400)}
LABEL = {'rice':'أرز معبأ','sugar':'سكر معبأ','flour':'دقيق معبأ','fava':'فول معبأ','pasta':'مكرونة سائبة','egg':'بيض (كرتونة ÷ 30)','oil':'زيت عباد الشمس'}
N = r'(\d+(?:\.\d+)?)'
PAT = {
 'rice':  r'ا\s?لأرز المعبأ.{0,80}?(?:نحو|سجل)\s*:?\s*'+N,
 'fava':  r'الفول المعبأ(?!\s*\(مجروش).{0,80}?(?:نحو|سجل)\s*:?\s*'+N,
 'flour': r'الدقيق المعبأ.{0,80}?(?:نحو|سجل)\s*:?\s*'+N,
 'sugar': r'السكر المعبأ.{0,80}?(?:نحو|سجل)\s*:?\s*'+N,
 'oil':   r'زيت عباد الشمس.{0,100}?(?:نحو|سجل)\s*:?\s*'+N,
 'pasta': r'المكرونة السائبة\s*'+N,
}
def get(u, data=None, h=None, binary=False):
    r = urllib.request.Request(u, data=data, headers={**UA, **(h or {})})
    b = urllib.request.urlopen(r, timeout=40).read()
    return b if binary else b.decode('utf8', 'ignore')
def title_date(t):
    m = re.search(r'(\d{1,2})\s+(\S+)\s+(20\d\d)', t)
    if not m or m.group(2) not in MON: return None
    try: return datetime.date(int(m.group(3)), MON[m.group(2)], int(m.group(1)))
    except ValueError: return None
def gdecode(link):
    gid = link.split('/articles/')[1].split('?')[0]
    page = get('https://news.google.com/rss/articles/' + gid)
    sg = re.search(r'data-n-a-sg="([^"]+)"', page).group(1); ts = re.search(r'data-n-a-ts="([^"]+)"', page).group(1)
    req = ['Fbv4je', json.dumps(["garturlreq",[["X","X",["X","X"],None,None,1,1,"US:en",None,1,None,None,None,None,None,0,1],"X","X",1,[1,1,1],1,1,None,0,0,None,0],gid,int(ts),sg])]
    r = get('https://news.google.com/_/DotsSplashUi/data/batchexecute', ('f.req=' + urllib.parse.quote(json.dumps([[req]]))).encode(), {'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'})
    return json.loads(json.loads(r.split('\n\n')[1])[0][2])[1]
def candidates():
    q = 'سعر الأرز والسلع الأساسية اليوم site:almasryalyoum.com when:4d'
    rss = get('https://news.google.com/rss/search?' + urllib.parse.urlencode({'q': q, 'hl': 'ar', 'gl': 'EG', 'ceid': 'EG:ar'}))
    out = []
    for t, l in re.findall(r'<item>.*?<title>(.*?)</title>.*?<link>(.*?)</link>', rss, re.S):
        t = html.unescape(t)
        d = title_date(t)
        if d and 'السلع الأساسية' in t and 'الأرز' in t and 'الشرقية' not in t and 'طن' not in t:
            out.append((d, t, html.unescape(l)))
    return sorted(out, reverse=True)
def parse(url, want):
    t = get(url)
    t = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', t, flags=re.S)
    t = html.unescape(re.sub(r'<[^>]+>', ' ', t)); t = re.sub(r'\s+', ' ', t)
    if 'بوابة مجلس الوزراء' not in t: raise ValueError('not a Cabinet-portal article')
    res = {}
    for k, p in PAT.items():
        m = re.search(p, t)
        if m: res[k] = float(m.group(1))
    m = re.search(r'البيض\s*'+N+r'\s*/\s*كرتونة', t)
    if m: res['egg'] = round(float(m.group(1)) / 30, 2)
    return res
def main():
    try: cur = json.load(open('prices.json', encoding='utf8'))
    except Exception: cur = {'schema': 1, 'estimates': {'week': '2026-12-05'}, 'official': {}}
    today = datetime.datetime.utcnow().date()
    done = False
    for d, t, link in candidates()[:5]:
        if (today - d).days > 3 or d > today + datetime.timedelta(days=1): continue
        try:
            url = gdecode(link); vals = parse(url, d)
        except Exception as e:
            print('skip', t, repr(e)); continue
        n = 0
        for k, v in vals.items():
            lo, hi = BND[k]
            if not (lo <= v <= hi): print('reject bounds', k, v); continue
            old = cur['official'].get(k)
            if old:
                if d.isoformat() < old['date']: continue
                if not (0.6 <= v / old['price'] <= 1.67): print('reject jump', k, old['price'], v); continue
            if not old or old['price'] != v or old['date'] != d.isoformat():
                cur['official'][k] = {'price': v, 'date': d.isoformat(), 'label': LABEL[k], 'url': url}; n += 1
        print('article', d, url, 'values', vals, 'updated', n)
        done = True; break
    if not done:
        print('NO FRESH ARTICLE PARSED; prices.json left untouched'); sys.exit(1)
    cur['schema'] = 1
    cur['generated'] = datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
    cur['source'] = 'بوابة مجلس الوزراء - متوسطات أسعار السلع الأساسية (منقولة من المصري اليوم)'
    json.dump(cur, open('prices.json', 'w', encoding='utf8'), ensure_ascii=False, indent=1, sort_keys=True)
main()
