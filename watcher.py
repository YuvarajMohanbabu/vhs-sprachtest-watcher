"""Watch Berlin VHS for 'Sprachtest zur Einbürgerung' dates, alert on free places and book automatically.

Alerts: a GitHub issue that mentions the owner (GitHub emails it) and, if NTFY_TOPIC is set, a phone push.
Booking: with VHS_EMAIL_<WHO> / VHS_PASSWORD_<WHO> set, books each person once, wife first, on the
earliest date with a free place between BOOK_FROM and BOOK_TO. After 'Kostenpflichtig buchen' is clicked, an issue
'AUTO-BOOKING <who>: ...' records it, and that person is never booked again, whatever the result.
"""
import datetime, html, http.cookiejar, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from html.parser import HTMLParser

BASE = 'https://www.vhsit.berlin.de/VHSKURSE/BusinessPages/'
SEARCH_URL = BASE + 'CourseSearch.aspx'
TERM = 'Einbürgerung'  # lists every 'Sprachtest zur Einbürgerung' date
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'state.json')
TOPIC = os.environ.get('NTFY_TOPIC', '')
REPO = os.environ.get('GITHUB_REPOSITORY', '')
GH_TOKEN = os.environ.get('GITHUB_TOKEN', '')
OWNER = REPO.split('/')[0]
BOOK_FROM = datetime.date(2027, 2, 16)
BOOK_TO = datetime.date(2027, 4, 30)
PEOPLE = ['WIFE', 'ME']  # booking order

ADD_TO_BASKET = ('ctl00$Content$btnAddToShoppingCard', 'In den Warenkorb')
BASKET_LINK = 'ctl00$LeftMenuContent$LeftMenu1$lbtnCart'
CHECKOUT = ('ctl00$Content$btnBookingSummary', 'Zur Kasse gehen')
LOGIN = 'ctl00$Content$CourseBookingChoiceContentControl1$'
BOOK = ('ctl00$Content$ctl00$btnOnlineBooking', 'Kostenpflichtig buchen')
EMPTY_BASKET = ('ctl00$Content$btnClearShoppingCart', 'Warenkorb leeren')
CONFIRM_DELETE = ('ctl00$Content$btnOk', 'Ja')


class StopBooking(Exception):
    """A booking step looked wrong; nothing was booked."""


# --- site access ---------------------------------------------------------------

class Form(HTMLParser):
    """Fields a browser would send with the page's form, without any button."""
    def __init__(self, page):
        super().__init__()
        self.fields, self._select, self._first = {}, None, None
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        name = a.get('name')
        if tag == 'input' and name:
            kind = (a.get('type') or 'text').lower()
            if kind in ('submit', 'image', 'button', 'reset', 'file'):
                return
            if kind in ('checkbox', 'radio') and 'checked' not in a:
                return
            self.fields[name] = a.get('value') or ('on' if kind in ('checkbox', 'radio') else '')
        elif tag == 'select' and name:
            self._select, self._first = name, True
        elif tag == 'option' and self._select:
            if self._first or 'selected' in a:
                self.fields[self._select] = a.get('value', '')
            self._first = False

    def handle_endtag(self, tag):
        if tag == 'select':
            self._select = None


class Session:
    def __init__(self):
        jar = urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        self.op = urllib.request.build_opener(jar)
        self.op.addheaders = [('User-Agent', 'Mozilla/5.0 (sprachtest-watcher)'), ('Accept-Language', 'de-DE,de')]
        self.url = SEARCH_URL

    def get(self, url, fields=None):
        data = urllib.parse.urlencode(fields, encoding='cp1252', errors='replace').encode() if fields is not None else None
        with self.op.open(url, data, timeout=60) as r:
            self.url = r.geturl()
            return r.read().decode('cp1252', 'replace')

    def click(self, page, extra):
        m = re.search(r'<form\b[^>]*\bid="aspnetForm"[^>]*\baction="([^"]*)"', page) or \
            re.search(r'<form\b[^>]*\baction="([^"]*)"[^>]*\bid="aspnetForm"', page)
        if not m:
            raise StopBooking('the page has no form')
        fields = Form(page).fields
        fields.update(extra)
        return self.get(urllib.parse.urljoin(self.url, html.unescape(m.group(1))), fields)


def text_of(page):
    start, end = page.find('<!-- Content beginning -->'), page.find('<!-- Content end -->')
    page = page[max(start, 0): end if end > start else len(page)]
    page = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', page, flags=re.S)
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', page))).strip()


# --- search --------------------------------------------------------------------

def parse(page):
    courses = {}
    for tr in re.split(r'<tr[\s>]', page)[1:]:
        cell = {k: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', v))).strip()
                for k, v in re.findall(r'<td class="DataGridItem(\w+)"[^>]*>(.*?)</td>', tr, re.S)}
        m = re.search(r'CourseDetail\.aspx\?id=(\d+)', tr)
        if not m or 'sprachtest' not in cell.get('CourseTitle', '').lower():
            continue
        begin = cell.get('CourseBegin', '').split(' ', 1)
        places, hint = cell.get('Places', ''), cell.get('Booking', '')
        courses[m.group(1)] = {
            'district': cell.get('District', ''), 'number': cell.get('CourseNumber', ''),
            'date': begin[0], 'time': begin[1] if len(begin) > 1 else '',
            'places': places, 'hint': hint, 'status': ' / '.join(x for x in (places, hint) if x),
        }
    return courses


def search():
    s = Session()
    page = s.get(SEARCH_URL)
    page = s.click(page, {'ctl00$Content$SimpleSearch1$SimpleSearchBox$txtSearchTerm': TERM,
                          'ctl00$Content$btnSearch': 'Suchen'})
    if 'Anzahl Treffer' not in page:
        raise RuntimeError('no result list')
    courses = parse(page)
    for _ in range(10):  # further result pages
        m = re.search(r'<input type="image" name="([^"]+)"[^>]*src="[^"]*arrow_right\.gif"', page)
        if not m:
            break
        page = s.click(page, {m.group(1) + '.x': '5', m.group(1) + '.y': '5'})
        courses.update(parse(page))
    return courses


def free_places(c):
    """'belegt' -> 0, '2' -> 2, '> 2' -> 3; None when the list shows something else."""
    m = re.fullmatch(r'(>\s*)?(\d+)', c.get('places', '').strip())
    if m:
        return int(m.group(2)) + (1 if m.group(1) else 0)
    return 0 if 'belegt' in c.get('status', '').lower() else None


def is_open(c):
    return 'belegt' not in c['status'].lower()


def bookable(c):
    return bool(free_places(c)) and 'nicht buchbar' not in c.get('hint', '').lower() \
        and 'beratung' not in c.get('hint', '').lower()


def in_window(c):
    try:
        d = datetime.datetime.strptime(c['date'], '%d.%m.%Y').date()
    except ValueError:
        return False
    return BOOK_FROM <= d <= BOOK_TO


# --- alerts --------------------------------------------------------------------

def github(path, data=None):
    req = urllib.request.Request('https://api.github.com/repos/' + REPO + path,
                                 json.dumps(data).encode() if data is not None else None,
                                 method='POST' if data is not None else 'GET')
    req.add_header('Authorization', 'Bearer ' + GH_TOKEN)
    req.add_header('Accept', 'application/vnd.github+json')
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def notify(title, lines, click=None):
    """Never raises: a failed alert must not stop a booking from being recorded."""
    text = '\n'.join(lines)
    print(f'== {title}\n{text}', flush=True)
    if REPO and GH_TOKEN:  # a new issue mentioning the owner makes GitHub send an email
        try:
            github('/issues', {'title': f'{title}: {lines[0]}', 'body': text + f'\n\n@{OWNER}'})
        except Exception as e:
            print('GitHub issue failed:', e, file=sys.stderr, flush=True)
    if TOPIC:  # phone push via the ntfy app
        try:
            req = urllib.request.Request('https://ntfy.sh/' + TOPIC, text.encode(), method='POST')
            req.add_header('Title', title)
            req.add_header('Priority', 'high')
            if click:
                req.add_header('Click', click)
            urllib.request.urlopen(req, timeout=30)
        except Exception as e:
            print('ntfy failed:', e, file=sys.stderr, flush=True)


def label(c):
    return f"{c['date']} {c.get('time', '')} {c['district']} – {c['status']}".replace('  ', ' ')


# --- booking -------------------------------------------------------------------

def credentials():
    out = []
    for who in PEOPLE:
        email, password = os.environ.get('VHS_EMAIL_' + who, ''), os.environ.get('VHS_PASSWORD_' + who, '')
        if email and password:
            out.append((who, email, password))
    return out


def booking_record(state):
    """{who: True if already clicked 'Kostenpflichtig buchen'} from the AUTO-BOOKING issues (or local state)."""
    rec = {who: False for who in PEOPLE}
    titles = []
    if REPO and GH_TOKEN:
        for page in range(1, 6):
            batch = github(f'/issues?state=all&per_page=100&page={page}')
            titles += [i['title'] for i in batch]
            if len(batch) < 100:
                break
    titles += state.get('_bookings', [])
    for t in titles:
        m = re.match(r'AUTO-BOOKING (\w+): ', t)
        if m and m.group(1) in rec:
            rec[m.group(1)] = True  # after any click on 'Kostenpflichtig buchen': never again
    return rec


def basket_count(page):
    m = re.search(r'Warenkorb\s*\((\d+)\)', re.sub(r'<[^>]+>', '', page))
    if not m:
        raise StopBooking('the page does not show the basket count')
    return int(m.group(1))


def to_summary(cid, c, email, password):
    """Basket -> checkout -> login; returns (session, summary page) listing just this date."""
    s = Session()
    page = s.get(BASE + 'CourseDetail.aspx?id=' + cid)
    if ADD_TO_BASKET[0] not in page:
        raise StopBooking("the course page has no 'In den Warenkorb' button")
    page = s.click(page, dict([ADD_TO_BASKET]))
    if basket_count(page) != 1:
        raise StopBooking(f'expected 1 course in the basket, found {basket_count(page)}')
    page = s.click(page, {'__EVENTTARGET': BASKET_LINK, '__EVENTARGUMENT': ''})
    if CHECKOUT[0] not in page or c['number'] not in page:
        raise StopBooking('the basket does not show this date')
    page = s.click(page, dict([CHECKOUT]))
    if LOGIN + 'txtPassword' not in page:
        raise StopBooking('the checkout page has no login form')
    page = s.click(page, {LOGIN + 'selection': 'rdbLoginAndBook', LOGIN + 'txtEmailAddress': email,
                          LOGIN + 'txtPassword': password, LOGIN + 'btnContinue': 'Weiter'})
    if LOGIN + 'txtPassword' in page:
        raise StopBooking('the VHS login did not work (check e-mail and password)')
    if BOOK[0] not in page:
        raise StopBooking("the summary page has no 'Kostenpflichtig buchen' button")
    if c['number'] not in text_of(page) or basket_count(page) != 1:
        raise StopBooking('the summary does not list exactly this one date')
    return s, page


def empty_basket(s):
    page = s.get(SEARCH_URL)
    if basket_count(page) == 0:
        return True
    page = s.click(page, {'__EVENTTARGET': BASKET_LINK, '__EVENTARGUMENT': ''})
    page = s.click(page, dict([EMPTY_BASKET]))
    try:
        s.click(page, dict([CONFIRM_DELETE]))
    except urllib.error.HTTPError as e:
        if e.code != 500:  # the site empties the basket, then fails to show it
            raise
    return basket_count(s.get(SEARCH_URL)) == 0


def book(cid, c, email, password):
    """Returns 'booked' or 'unclear' once 'Kostenpflichtig buchen' was clicked."""
    s, page = to_summary(cid, c, email, password)
    try:
        result = s.click(page, dict([BOOK]))
        count = basket_count(result)
    except Exception:
        return 'unclear'
    if BOOK[0] in result:
        if count == 0:
            return 'unclear'
        raise StopBooking('VHS did not take the booking (no details shown: the repo is public)')
    content = text_of(result)
    # A real booking's confirmation page also contains the word 'Warteliste', so that word proves nothing.
    if count == 0 and re.search(r'Buchungsbestätigung|erfolgreich|Vielen Dank|gebucht', content, re.I):
        return 'booked'
    return 'unclear'


def auto_book(now, state):
    people = credentials()
    if not people:
        return
    left = {cid: free_places(c) for cid, c in now.items() if bookable(c) and in_window(c)}
    if not any(left.values()):
        return
    rec = booking_record(state)
    tries = state.setdefault('_tries', {})
    for who, email, password in people:
        if rec[who]:
            continue
        options = sorted((cid for cid, n in left.items() if n and tries.get(f'{who}:{cid}', 0) < 3),
                         key=lambda cid: datetime.datetime.strptime(now[cid]['date'], '%d.%m.%Y'))
        if not options:
            continue
        cid, c = options[0], now[options[0]]
        url = BASE + 'CourseDetail.aspx?id=' + cid
        try:
            status = book(cid, c, email, password)
        except Exception as e:
            tries[f'{who}:{cid}'] = tries.get(f'{who}:{cid}', 0) + 1
            notify(f'Auto-booking failed for {who.lower()}', [label(c), f'Nothing was booked: {e}',
                   'Book by hand: ' + url], url)
            continue
        title = f"AUTO-BOOKING {who}: {status} – {c['date']} {c['district']} (id {cid})"
        state.setdefault('_bookings', []).append(title)
        saved = json.load(open(STATE)) if os.path.exists(STATE) else {}
        saved['_bookings'] = state['_bookings']
        with open(STATE, 'w') as f:
            json.dump(saved, f, ensure_ascii=False, indent=1, sort_keys=True)
        notify(title, [label(c), {'booked': 'Booked. Check the confirmation e-mail from VHS.',
                                  'unclear': 'Clicked "Kostenpflichtig buchen" but the result is unclear. '
                                             'Check the VHS account; the bot will not book this person again.'}[status], url], url)
        left[cid] -= 1


def booking_check():
    """Basket, checkout and login with a full date for each person, then empties the basket. Books nothing."""
    people = credentials()
    if not people:
        notify('Booking check', ['No VHS logins saved as secrets yet.'])
        return
    now = search()
    full = [(cid, c) for cid, c in now.items() if 'warteliste' in c['status'].lower()]
    if not full:
        notify('Booking check', ['No full date to practise with right now; try again later.'])
        return
    cid, c = full[0]
    lines = []
    for who, email, password in people:
        s = None
        try:
            s, _ = to_summary(cid, c, email, password)
            lines.append(f'{who.lower()}: OK – login works, the summary shows {c["date"]} {c["district"]}')
        except Exception as e:
            lines.append(f'{who.lower()}: FAILED – {e}')
        finally:
            try:
                if s and not empty_basket(s):
                    lines.append(f'{who.lower()}: warning, the basket may not be empty (nothing was booked)')
            except Exception as e:
                lines.append(f'{who.lower()}: warning, could not empty the basket ({e}); nothing was booked')
    notify('Booking check (nothing booked)', lines)


# --- main ----------------------------------------------------------------------

def check():
    now = search()
    old = json.load(open(STATE)) if os.path.exists(STATE) else {}
    for cid, c in now.items():
        was_open = cid in old and is_open(old[cid])
        if is_open(c) and not was_open:  # only free places matter; full or removed dates stay silent
            url = BASE + 'CourseDetail.aspx?id=' + cid
            notify('FREE Sprachtest slot', [label(c), url, 'Book: In den Warenkorb, then Zur Kasse gehen'], url)
    state = {k: v for k, v in old.items() if k.startswith('_')}
    auto_book(now, state)
    now.update(state)
    with open(STATE, 'w') as f:
        json.dump(now, f, ensure_ascii=False, indent=1, sort_keys=True)


def main():
    if os.environ.get('TEST_ALERT') == 'true':  # manual run with 'test' ticked: one alert, no checks
        notify('TEST Sprachtest alert', ['If you see this, alerts work.', SEARCH_URL], SEARCH_URL)
        return
    if os.environ.get('BOOKING_CHECK') == 'true':
        booking_check()
        return
    end = time.time() + int(os.environ.get('LOOP_SECONDS', '0'))
    interval = int(os.environ.get('INTERVAL', '60'))
    ok = failed = 0
    while True:
        try:
            check()
            ok += 1
        except Exception as e:
            failed += 1
            print(time.strftime('%H:%M:%S'), 'check failed:', e, file=sys.stderr, flush=True)
        if time.time() + interval > end:
            break
        time.sleep(interval)
    print(f'checks ok={ok} failed={failed}')
    if not ok:
        sys.exit(1)


if __name__ == '__main__':
    main()
