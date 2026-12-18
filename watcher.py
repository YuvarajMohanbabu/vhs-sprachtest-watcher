"""Watch Berlin VHS for 'Sprachtest zur Einbürgerung' dates and push changes to ntfy."""
import html, json, os, re, sys, time, urllib.parse, urllib.request, http.cookiejar

BASE = 'https://www.vhsit.berlin.de/VHSKURSE/BusinessPages/'
TERMS = ['Einbürgerung']  # also lists every 'Sprachtest zur Einbürgerung' date
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'state.json')
TOPIC = os.environ.get('NTFY_TOPIC', '')
REPO = os.environ.get('GITHUB_REPOSITORY', '')
GH_TOKEN = os.environ.get('GITHUB_TOKEN', '')
OWNER = REPO.split('/')[0]


def search(term):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [('User-Agent', 'Mozilla/5.0 (sprachtest-watcher)')]

    def get(url, data=None):
        body = urllib.parse.urlencode(data, encoding='cp1252').encode() if data else None
        return op.open(BASE + url, body, timeout=60).read().decode('cp1252', 'replace')

    page = get('CourseSearch.aspx')
    form = {n: html.unescape(v) for n, v in re.findall(
        r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page)}
    form['ctl00$Content$SimpleSearch1$SimpleSearchBox$txtSearchTerm'] = term
    form['ctl00$Content$btnSearch'] = 'Suchen'
    page = get('CourseSearch.aspx', form)
    if 'Anzahl Treffer' not in page:
        raise RuntimeError(f'no result list for {term!r}')
    return parse(page)


def parse(page):
    courses = {}
    for tr in re.split(r'<tr[\s>]', page)[1:]:
        cell = {k: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', v))).strip()
                for k, v in re.findall(r'<td class="DataGridItem(\w+)"[^>]*>(.*?)</td>', tr, re.S)}
        m = re.search(r'CourseDetail\.aspx\?id=(\d+)', tr)
        if not m or 'sprachtest' not in cell.get('CourseTitle', '').lower():
            continue
        begin = cell.get('CourseBegin', '').split(' ', 1)
        courses[m.group(1)] = {
            'district': cell.get('District', ''), 'number': cell.get('CourseNumber', ''),
            'date': begin[0], 'time': begin[1] if len(begin) > 1 else '',
            'status': ' / '.join(x for x in (cell.get('Places', ''), cell.get('Booking', '')) if x),
        }
    return courses


def notify(title, lines, click=None):
    text = '\n'.join(lines)
    print(f'== {title}\n{text}')
    if REPO and GH_TOKEN:  # a new issue mentioning the owner makes GitHub send an email
        body = json.dumps({'title': f'{title}: {lines[0]}', 'body': text + f'\n\n@{OWNER}'}).encode()
        req = urllib.request.Request(f'https://api.github.com/repos/{REPO}/issues', body, method='POST')
        req.add_header('Authorization', 'Bearer ' + GH_TOKEN)
        req.add_header('Accept', 'application/vnd.github+json')
        urllib.request.urlopen(req, timeout=30)
    if TOPIC:  # optional phone push via the ntfy app
        req = urllib.request.Request('https://ntfy.sh/' + TOPIC, text.encode(), method='POST')
        req.add_header('Title', title)
        if click:
            req.add_header('Click', click)
        urllib.request.urlopen(req, timeout=30)


def is_open(c):
    return 'belegt' not in c['status'].lower()


def label(c):
    return f"{c['date']} {c['district']} – {c['status']}"


def check():
    now = {}
    for term in TERMS:
        now.update(search(term))
    old = json.load(open(STATE)) if os.path.exists(STATE) else {}
    for cid, c in now.items():
        was_open = cid in old and is_open(old[cid])
        if is_open(c) and not was_open:  # only free places matter; full or removed dates stay silent
            url = BASE + 'CourseDetail.aspx?id=' + cid
            notify('FREE Sprachtest slot', [label(c), url, 'Book: In den Warenkorb, then Zur Kasse gehen'], url)
    with open(STATE, 'w') as f:
        json.dump(now, f, ensure_ascii=False, indent=1, sort_keys=True)


def main():
    if os.environ.get('TEST_ALERT') == 'true':  # manual run with 'test' ticked: one alert, no checks
        notify('TEST Sprachtest alert', ['If you see this, alerts work.', BASE + 'CourseSearch.aspx'], BASE + 'CourseSearch.aspx')
        return
    # LOOP_SECONDS > 0 keeps checking every INTERVAL seconds, so a run covers the gap until the next one
    end = time.time() + int(os.environ.get('LOOP_SECONDS', '0'))
    interval = int(os.environ.get('INTERVAL', '60'))
    ok = failed = 0
    while True:
        try:
            check()
            ok += 1
        except Exception as e:
            failed += 1
            print(time.strftime('%H:%M:%S'), 'check failed:', e, file=sys.stderr)
        if time.time() + interval > end:
            break
        time.sleep(interval)
    print(f'checks ok={ok} failed={failed}')
    if not ok:
        sys.exit(1)


if __name__ == '__main__':
    main()
