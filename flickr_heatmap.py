#!/usr/bin/env python3
"""Month-by-month heatmap of your Flickr photos. Needs only Python 3.9+.

  python3 flickr_heatmap.py            build the heatmap from your account
  python3 flickr_heatmap.py --demo     try it with made-up numbers, no key needed
  python3 flickr_heatmap.py --forget   delete the saved key and sign-in

The first run asks for your Flickr API key and secret, then opens Flickr so you
can approve READ-ONLY access. Both are saved in a file only you can read:
~/.config/flickr-heatmap/credentials.json
"""
import argparse
import base64
import getpass
import hashlib
import hmac
import http.server
import json
import os
import random
import re
import secrets
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

REST = "https://api.flickr.com/services/rest/"
OAUTH = "https://www.flickr.com/services/oauth/"
CREDENTIALS = Path.home() / ".config" / "flickr-heatmap" / "credentials.json"
PORT = 8765
PERIODS_PER_CALL = 48
EARLIEST_YEAR = 1900


class FlickrError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


# ---------- signed requests ----------

def quote(value):
    return urllib.parse.quote(str(value), safe="~")


def sign(url, params, api_secret, token_secret=""):
    """OAuth 1.0a HMAC-SHA1 signature for a GET request."""
    pairs = sorted((quote(k), quote(v)) for k, v in params.items())
    joined = "&".join(f"{k}={v}" for k, v in pairs)
    base = "&".join(["GET", quote(url), quote(joined)])
    key = f"{quote(api_secret)}&{quote(token_secret)}"
    digest = hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def signed_get(url, params, creds):
    for attempt in range(4):
        signed = dict(
            params,
            oauth_consumer_key=creds["key"],
            oauth_nonce=secrets.token_hex(16),
            oauth_signature_method="HMAC-SHA1",
            oauth_timestamp=int(time.time()),
            oauth_version="1.0",
        )
        if creds.get("token"):
            signed["oauth_token"] = creds["token"]
        signed["oauth_signature"] = sign(
            url, signed, creds["secret"], creds.get("token_secret", ""))
        query = "&".join(f"{quote(k)}={quote(v)}" for k, v in signed.items())
        try:
            with urllib.request.urlopen(f"{url}?{query}", timeout=30) as reply:
                return reply.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            if error.code != 429 and error.code < 500:
                problem = urllib.parse.parse_qs(body).get("oauth_problem", [""])[0]
                raise FlickrError(
                    f"Flickr refused the request ({problem or error.code}). "
                    "Check the API key and secret; --forget clears the saved ones.")
            reason = f"HTTP {error.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise FlickrError(
                    "Python can't verify Flickr's certificate. If you installed Python "
                    "from python.org, run 'Install Certificates.command' in its "
                    "Applications folder, then try again.")
        if attempt < 3:
            time.sleep(2 ** attempt)
    raise FlickrError(f"Couldn't reach Flickr: {reason}")


def call(method, creds, **params):
    text = signed_get(
        REST, dict(params, method=method, format="json", nojsoncallback=1), creds)
    data = json.loads(text)
    if data.get("stat") != "ok":
        raise FlickrError(data.get("message", "Unknown Flickr error"), data.get("code"))
    return data


# ---------- sign-in ----------

def wait_for_approval(authorize_url, token, paste):
    """Return the verifier Flickr hands back after the person approves."""
    received = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            ok = query.get("oauth_token") == [token] and "oauth_verifier" in query
            if ok:
                received["verifier"] = query["oauth_verifier"][0]
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"Done. You can close this tab." if ok else b"Not found.")

        def log_message(self, *args):
            pass

    server = None
    if not paste:
        try:
            server = http.server.HTTPServer(("127.0.0.1", PORT), Handler)
        except OSError:
            print(f"Port {PORT} is busy, so you'll need to paste the address instead.")

    print(f"\nApprove read-only access on Flickr:\n{authorize_url}\n")
    webbrowser.open(authorize_url)

    if server:
        server.timeout = 5
        deadline = time.time() + 300
        while "verifier" not in received and time.time() < deadline:
            server.handle_request()
        server.server_close()
        if "verifier" not in received:
            raise FlickrError("No approval arrived within 5 minutes. Run it again.")
        return received["verifier"]

    print("After approving, the browser shows a page that won't load. That's expected.")
    address = input("Paste that page's full address here: ").strip()
    query = urllib.parse.parse_qs(urllib.parse.urlparse(address).query)
    if query.get("oauth_token") != [token] or "oauth_verifier" not in query:
        raise FlickrError("That address isn't from this sign-in. Run it again.")
    return query["oauth_verifier"][0]


def sign_in(paste):
    key = os.environ.get("FLICKR_API_KEY") or input("Flickr API key: ").strip()
    secret = (os.environ.get("FLICKR_API_SECRET")
              or getpass.getpass("Flickr API secret (stays hidden): ").strip())
    creds = {"key": key, "secret": secret}

    def token_from(endpoint, **params):
        reply = dict(urllib.parse.parse_qsl(signed_get(OAUTH + endpoint, params, creds)))
        if "oauth_token" not in reply or "oauth_token_secret" not in reply:
            raise FlickrError("Flickr didn't return a sign-in token. Check the key and secret.")
        creds["token"] = reply["oauth_token"]
        creds["token_secret"] = reply["oauth_token_secret"]
        return reply

    token_from("request_token", oauth_callback=f"http://127.0.0.1:{PORT}/")
    url = OAUTH + "authorize?" + urllib.parse.urlencode(
        {"oauth_token": creds["token"], "perms": "read"})
    verifier = wait_for_approval(url, creds["token"], paste)
    reply = token_from("access_token", oauth_verifier=verifier)
    creds["user_id"] = reply["user_nsid"]

    CREDENTIALS.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(CREDENTIALS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        json.dump(creds, file)
    return creds


# ---------- counting ----------

def month_starts(first, last):
    """(year, month) pairs from first up to and including last."""
    year, month = first
    while (year, month) <= last:
        yield year, month
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def next_month(year, month):
    return (year + 1, 1) if month == 12 else (year, month + 1)


def as_date(kind, year, month):
    if kind == "taken":
        return f"{year:04d}-{month:02d}-01 00:00:00"
    return str(int(datetime(year, month, 1).timestamp()))  # this computer's time zone


def count_periods(creds, kind, dates):
    """One count for each gap between consecutive dates."""
    wanted = len(dates) - 1
    argument = "taken_dates" if kind == "taken" else "dates"
    data = call("flickr.photos.getCounts", creds, **{argument: ",".join(dates)})
    rows = data["photocounts"].get("photocount", [])
    if len(rows) == wanted:
        return [int(row["count"]) for row in rows]
    if wanted == 1:
        raise FlickrError("Flickr returned no count for a month, so the result would be wrong.")
    # Never read a shortened reply as empty months: ask again in smaller pieces.
    middle = wanted // 2
    return (count_periods(creds, kind, dates[:middle + 1])
            + count_periods(creds, kind, dates[middle:]))


def count_months(creds, kind, first, last):
    months = list(month_starts(first, last))
    counts = {}
    for start in range(0, len(months), PERIODS_PER_CALL):
        chunk = months[start:start + PERIODS_PER_CALL]
        dates = [as_date(kind, *m) for m in chunk + [next_month(*chunk[-1])]]
        for (year, month), count in zip(chunk, count_periods(creds, kind, dates)):
            counts[f"{year:04d}-{month:02d}"] = count
        print(f"  {kind}: {min(start + PERIODS_PER_CALL, len(months))} of {len(months)} months")
        time.sleep(0.3)
    whole = count_periods(
        creds, kind, [as_date(kind, *first), as_date(kind, *next_month(*last))])[0]
    if whole != sum(counts.values()):
        print(f"  Note: the {kind} months add up to {sum(counts.values()):,}, but Flickr "
              f"counts {whole:,} for the whole span. Photos dated exactly midnight on "
              "the 1st may be counted in two months or none.")
    return counts


def fetch(creds):
    now = datetime.now()
    last = (now.year, now.month)
    photos = call("flickr.people.getInfo", creds, user_id=creds["user_id"])["person"]["photos"]

    first_upload = datetime.fromtimestamp(int(photos["firstdate"]["_content"]))
    match = re.match(r"(\d{4})-(\d{2})", photos["firstdatetaken"]["_content"] or "")
    first_taken = (int(match[1]), max(1, int(match[2]))) if match else (EARLIEST_YEAR, 1)
    first_taken = max(first_taken, (EARLIEST_YEAR, 1))

    print("Counting your photos by month...")
    result = {
        "taken": count_months(creds, "taken", min(first_taken, last), last),
        "upload": count_months(creds, "upload", (first_upload.year, first_upload.month), last),
    }
    print(f"Counted {sum(result['taken'].values()):,} by date taken and "
          f"{sum(result['upload'].values()):,} by upload date. Your Flickr profile "
          f"says {int(photos['count']['_content']):,}.")
    return result


def demo():
    rng = random.Random(7)
    now = datetime.now()
    result = {"taken": {"1987-07": 14}, "upload": {}}
    for kind, start in (("taken", 2005), ("upload", 2007)):
        quiet = 0
        for year, month in month_starts((start, 3), (now.year, now.month)):
            if quiet == 0 and rng.random() < 0.08:
                quiet = rng.randint(1, 8)
            count = rng.choice([0, 0, 2, 6]) if quiet else int(rng.lognormvariate(4, 0.9))
            quiet = max(0, quiet - 1)
            result[kind][f"{year:04d}-{month:02d}"] = count
    for year, month in month_starts((1987, 7), (2005, 2)):
        result["taken"].setdefault(f"{year:04d}-{month:02d}", 0)
    return result


# ---------- page ----------

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Flickr months</title>
<style>
:root {
  color-scheme: light;
  --page:#f7f7f7; --card:#fff; --ink:#191919; --muted:#666; --line:#dedede;
  --gap:#b3470c; --focus:#257de0;
  --c1:#cce3fd; --c2:#9dc8f7; --c3:#6aabf1; --c4:#2370cd; --c5:#0e3d7e;
  --t1:#191919; --t2:#191919; --t3:#191919; --t4:#fff; --t5:#fff;
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --page:#111; --card:#191919; --ink:#efefef; --muted:#9c9c9c; --line:#383838;
    --gap:#f08a55; --focus:#6aabf1;
    --c1:#0e3d7e; --c2:#1757ac; --c3:#2370cd; --c4:#6aabf1; --c5:#cce3fd;
    --t1:#fff; --t2:#fff; --t3:#fff; --t4:#191919; --t5:#191919;
  }
}
* { box-sizing:border-box; }
body { margin:0; background:var(--page); color:var(--ink);
  font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; }
main { max-width:960px; margin:0 auto; padding:32px 16px 64px; }
h1 { font-size:26px; line-height:1.2; margin:0 0 4px; }
h2 { font-size:18px; margin:0 0 12px; }
p { margin:0; }
.muted { color:var(--muted); }
.sample { border:1px solid var(--gap); color:var(--gap); border-radius:6px;
  padding:8px 12px; margin-bottom:20px; font-weight:600; }
.controls { display:flex; flex-wrap:wrap; gap:12px 24px; align-items:end; margin:24px 0; }
fieldset { border:0; padding:0; margin:0; display:flex; gap:16px; min-height:36px; align-items:center; }
label { cursor:pointer; }
.field { display:grid; gap:4px; font-size:13px; color:var(--muted); }
select, input[type=number] { font:inherit; font-size:15px; color:var(--ink); background:var(--card);
  border:1px solid var(--line); border-radius:6px; height:36px; padding:0 8px; }
input[type=number] { width:90px; }
:focus-visible { outline:2px solid var(--focus); outline-offset:2px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px;
  padding:20px; margin-bottom:20px; }
.summary { font-size:19px; margin-bottom:20px; }
.scroll { overflow-x:auto; }
table.heat { border-collapse:separate; border-spacing:2px; width:100%; min-width:620px;
  table-layout:fixed; font-variant-numeric:tabular-nums; }
.heat th { font-size:12px; font-weight:500; color:var(--muted); }
.heat tbody th { text-align:left; }
.heat th:first-child { width:52px; }
.heat td { height:32px; padding:0; text-align:center; font-size:12px; border-radius:4px; }
.heat td.b1{background:var(--c1);color:var(--t1)} .heat td.b2{background:var(--c2);color:var(--t2)}
.heat td.b3{background:var(--c3);color:var(--t3)} .heat td.b4{background:var(--c4);color:var(--t4)}
.heat td.b5{background:var(--c5);color:var(--t5)}
.thin, .empty { color:var(--gap); font-weight:600; }
.thin { box-shadow:inset 0 0 0 1px var(--gap); }
.empty { box-shadow:inset 0 0 0 1px var(--gap);
  background:repeating-linear-gradient(135deg,transparent 0 5px,color-mix(in srgb,var(--gap) 22%,transparent) 5px 7px); }
.heat td.now { outline:2px dotted var(--muted); outline-offset:-2px; }
.legend { display:flex; flex-wrap:wrap; gap:6px 16px; margin-top:16px; font-size:13px; color:var(--muted); }
.legend span { display:inline-flex; align-items:center; gap:6px; }
.legend i { width:18px; height:18px; border-radius:4px; display:inline-block; }
.legend .b1{background:var(--c1)} .legend .b2{background:var(--c2)} .legend .b3{background:var(--c3)}
.legend .b4{background:var(--c4)} .legend .b5{background:var(--c5)}
.legend .now { border:2px dotted var(--muted); }
table.gaps { width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; }
.gaps th { text-align:left; font-size:13px; font-weight:500; color:var(--muted); }
.gaps th, .gaps td { padding:8px 12px 8px 0; border-bottom:1px solid var(--line); }
.gaps .n { text-align:right; padding-right:0; }
.gaps tr:last-child td { border-bottom:0; }
#tip { position:fixed; pointer-events:none; background:var(--ink); color:var(--page);
  padding:6px 10px; border-radius:6px; font-size:13px; white-space:nowrap; }
</style>
</head>
<body>
<main>
  <p class="sample" id="sample" hidden>Sample data. These numbers are made up, not from Flickr.</p>
  <h1>Flickr photos by month</h1>
  <p class="muted" id="made"></p>
  <div class="controls">
    <fieldset aria-label="Count photos by">
      <label><input type="radio" name="kind" value="taken" checked> Date taken</label>
      <label><input type="radio" name="kind" value="upload"> Upload date</label>
    </fieldset>
    <label class="field">Thin means fewer than
      <input type="number" id="limit" min="1" max="9999" step="1"></label>
    <label class="field">Start from <select id="from"></select></label>
  </div>
  <section class="card">
    <p class="summary" id="summary" aria-live="polite"></p>
    <div class="scroll"><table class="heat" id="heat"></table></div>
    <div class="legend" id="legend"></div>
    <p class="muted" id="earlier" style="margin-top:12px;font-size:13px"></p>
  </section>
  <section class="card">
    <h2>Thin stretches</h2>
    <table class="gaps" id="gaps"></table>
  </section>
  <p class="muted" style="font-size:13px">This product uses the Flickr API but is not endorsed or certified by SmugMug, Inc.
    Your counts stay in this file on your computer.</p>
</main>
<div id="tip" hidden></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const data = JSON.parse(document.getElementById('data').textContent);
const $ = id => document.getElementById(id);
const names = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const number = n => n.toLocaleString('en');
const plural = (n, word) => `${number(n)} ${word}${n === 1 ? '' : 's'}`;
const label = key => `${names[key.slice(5) - 1]} ${key.slice(0, 4)}`;
let kind = 'taken', limit = data.threshold;
const from = {};

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

// A few old scans shouldn't turn into decades of "gaps": start after the last
// run of more than three empty years. "Start from" still offers every year.
function defaultYear(counts) {
  const totals = {};
  for (const [key, n] of Object.entries(counts)) {
    const y = +key.slice(0, 4); totals[y] = (totals[y] || 0) + n;
  }
  const active = Object.keys(totals).map(Number).filter(y => totals[y] > 0).sort((a, b) => a - b);
  let start = active[0];
  active.forEach((y, i) => { if (i && y - active[i - 1] > 4) start = y; });
  return start;
}

const steps = () => [1, 2.5, 5, 10, 25].map(m => Math.ceil(m * limit));
function bucket(n) {
  if (n === 0) return 'empty';
  if (n < limit) return 'thin';
  return 'b' + steps().filter(s => n >= s).length;
}

function draw() {
  const all = data[kind], keys = Object.keys(all).sort();
  const years = [...new Set(keys.map(k => +k.slice(0, 4)))];
  from[kind] ??= defaultYear(all) ?? years[0];
  $('from').replaceChildren(...years.map(y => new Option(y, y, false, y === from[kind])));

  // Skip leading empty months before the first photo in view.
  let shown = keys.filter(k => +k.slice(0, 4) >= from[kind]);
  if (from[kind] === defaultYear(all)) {
    const first = shown.findIndex(k => all[k] > 0);
    if (first > 0) shown = shown.slice(first);
  }
  const visible = new Set(shown);
  const complete = shown.filter(k => k !== data.current);
  const low = complete.filter(k => all[k] < limit), empty = low.filter(k => all[k] === 0);
  $('summary').textContent = low.length
    ? `${number(low.length)} of ${plural(complete.length, 'month')} are thin, and ${number(empty.length)} of those are empty.`
    : `None of the ${plural(complete.length, 'month')} are thin.`;

  const head = el('tr'); head.append(el('th', 'Year'), ...names.map(n => el('th', n)));
  const thead = el('thead'); thead.append(head);
  const body = el('tbody');
  for (const y of years.filter(y => y >= from[kind])) {
    const row = el('tr'), th = el('th', y); th.scope = 'row'; row.append(th);
    for (let m = 1; m <= 12; m++) {
      const key = `${y}-${String(m).padStart(2, '0')}`;
      if (!visible.has(key)) { row.append(el('td')); continue; }
      const current = key === data.current;
      // The current month isn't over, so it is never judged as thin.
      const cls = current && all[key] < limit ? '' : bucket(all[key]);
      const cell = el('td', number(all[key]), cls + (current ? ' now' : ''));
      cell.dataset.tip = `${label(key)}: ${plural(all[key], 'photo')}${current ? ' so far' : ''}`;
      row.append(cell);
    }
    body.append(row);
  }
  $('heat').replaceChildren(thead, body);

  const s = steps();
  const entries = [['empty', 'None']];
  if (limit > 1) entries.push(['thin', limit === 2 ? '1' : `1 to ${number(limit - 1)}`]);
  s.forEach((v, i) => {
    const end = s[i + 1];
    if (end === undefined) entries.push(['b5', `${number(v)} or more`]);
    else if (end > v) entries.push([`b${i + 1}`, end - 1 === v ? number(v) : `${number(v)} to ${number(end - 1)}`]);
  });
  entries.push(['now', 'This month so far']);
  $('legend').replaceChildren(...entries.map(([cls, text]) => {
    const item = el('span'); item.append(el('i', '', cls), text); return item;
  }));

  const before = keys.filter(k => !visible.has(k)).reduce((sum, k) => sum + all[k], 0);
  $('earlier').textContent = before
    ? `${plural(before, 'photo')} dated before ${label(shown[0])} ${before === 1 ? 'is' : 'are'} not shown. Change “Start from” to include ${before === 1 ? 'it' : 'them'}.` : '';

  const runs = [];
  complete.forEach((k, i) => {
    if (all[k] >= limit) return;
    if (i && all[complete[i - 1]] < limit) runs.at(-1).push(k); else runs.push([k]);
  });
  runs.sort((a, b) => b.length - a.length || (a[0] < b[0] ? 1 : -1));
  const gapsHead = el('tr');
  gapsHead.append(el('th', 'When'), el('th', 'Length'), el('th', 'Photos', 'n'));
  $('gaps').replaceChildren(...(runs.length ? [gapsHead, ...runs.map(run => {
    const row = el('tr');
    row.append(
      el('td', run.length > 1 ? `${label(run[0])} to ${label(run.at(-1))}` : label(run[0])),
      el('td', plural(run.length, 'month')),
      el('td', number(run.reduce((sum, k) => sum + all[k], 0)), 'n'));
    return row;
  })] : [el('caption', 'Nothing to list at this setting.')]));
}

$('sample').hidden = !data.sample;
$('made').textContent = `Counted ${data.made}`;
$('limit').value = limit;
document.querySelectorAll('[name=kind]').forEach(r =>
  r.addEventListener('change', () => { kind = r.value; draw(); }));
$('limit').addEventListener('input', event => {
  const value = Math.floor(+event.target.value);
  if (value >= 1) { limit = value; draw(); }
});
$('from').addEventListener('change', event => { from[kind] = +event.target.value; draw(); });
$('heat').addEventListener('pointermove', event => {
  const text = event.target.dataset?.tip, tip = $('tip');
  tip.hidden = !text;
  if (!text) return;
  tip.textContent = text;
  tip.style.left = Math.min(event.clientX + 12, innerWidth - tip.offsetWidth - 8) + 'px';
  tip.style.top = Math.max(8, event.clientY - 40) + 'px';
});
$('heat').addEventListener('pointerleave', () => { $('tip').hidden = true; });
draw();
</script>
</body>
</html>
"""


def write_page(counts, threshold, sample, out):
    now = datetime.now()
    data = dict(counts, threshold=threshold, sample=sample,
                current=now.strftime("%Y-%m"),
                made=f"{now.day} {now.strftime('%B %Y')}")
    text = json.dumps(data).replace("<", "\\u003c")
    out.write_text(PAGE.replace("__DATA__", text), encoding="utf-8")


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--threshold", type=positive, default=10,
                        help="months with fewer photos than this are thin (default 10)")
    parser.add_argument("--out", type=Path, default=None, help="where to save the page")
    parser.add_argument("--demo", action="store_true", help="use made-up numbers")
    parser.add_argument("--paste", action="store_true",
                        help="sign in by pasting the final address (for a remote machine)")
    parser.add_argument("--no-open", action="store_true", help="don't open the page")
    parser.add_argument("--forget", action="store_true", help="delete the saved sign-in")
    args = parser.parse_args()

    if args.forget:
        CREDENTIALS.unlink(missing_ok=True)
        print("Deleted the saved key and sign-in from this computer.")
        return

    if args.demo:
        counts = demo()
    else:
        creds = json.loads(CREDENTIALS.read_text()) if CREDENTIALS.exists() else None
        if creds is None:
            creds = sign_in(args.paste)
        try:
            counts = fetch(creds)
        except FlickrError as error:
            if error.code != 98:  # 98: the saved sign-in is no longer valid
                raise
            print("The saved sign-in no longer works, so let's sign in again.")
            counts = fetch(sign_in(args.paste))

    out = args.out or Path(__file__).resolve().parent / (
        "flickr-heatmap-sample.html" if args.demo else "flickr-heatmap.html")
    write_page(counts, args.threshold, args.demo, out)
    print(f"Saved {out}")
    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    try:
        main()
    except FlickrError as error:
        sys.exit(f"\n{error}")
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
