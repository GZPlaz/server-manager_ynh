#!/usr/bin/env python3
"""Build a schedule sheet for you and the friends you list, from Schoology.

It logs in to Schoology with your username and password, finds each friend
you name, reads the course list shown on their profile (and yours), and
writes:

  ~/schedules/master_schedule.csv one row per person, one column per period
                                  ("Other courses" when no period is shown)
  ~/schedules/classes.csv          one row per class (course + section), with
                                  who from the list is in it

Two people are in the same class when the course and its section line are
identical. A course goes in a period column when its section line says
"Period N" (e.g. "Period 4 (B38901- 3)", "AChem Period 2").

Examples
--------
  schoology-schedule.py https://myschool.schoology.com myname "Alex Kim" "Sam Lee"
  schoology-schedule.py https://myschool.schoology.com myname "Alex Kim" https://myschool.schoology.com/user/123456/info
  schoology-schedule.py https://myschool.schoology.com myname --friends-file friends.txt --find chem

Your password is asked when the script starts (hidden) and is never saved.
Use --debug to save the pages read, if something can't be found.
"""

import argparse
import csv
import getpass
import html
import http.cookiejar
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
              "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")
DELAY = 1.0  # seconds between page loads, to stay gentle with Schoology

PERIOD_RE = re.compile(r"\b(?:period|per\.?|pd\.?)\s*([0-9]{1,2})\b", re.I)
OTHER = "Other courses"


class ScrapeError(Exception):
    pass


# ---------------------------------------------------------------------------
# HTTP session
# ---------------------------------------------------------------------------

class Session:
    def __init__(self, base, debug_dir=None):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.debug_dir = debug_dir
        self.count = 0
        self.last = 0.0

    def url(self, path):
        return path if path.startswith("http") else self.base + path

    def request(self, path, data=None):
        wait = DELAY - (time.monotonic() - self.last)
        if wait > 0:
            time.sleep(wait)
        url = self.url(path)
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Referer": self.base + "/",
        })
        try:
            with self.opener.open(req, timeout=30) as res:
                text = res.read().decode(res.headers.get_content_charset() or "utf-8", "replace")
                final = res.geturl()
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            final = url
            if exc.code == 429:
                raise ScrapeError("Schoology says too many requests: wait a while before trying again.")
            if exc.code >= 500:
                raise ScrapeError(f"Schoology error {exc.code} on {url}")
        except urllib.error.URLError as exc:
            raise ScrapeError(f"Could not reach {url}: {exc.reason}")
        finally:
            self.last = time.monotonic()
        if self.debug_dir:
            self.count += 1
            name = re.sub(r"[^a-zA-Z0-9]+", "_", urllib.parse.urlparse(final).path).strip("_") or "home"
            with open(os.path.join(self.debug_dir, f"{self.count:03d}_{name}.html"), "w", encoding="utf-8") as f:
                f.write(f"<!-- {final} -->\n" + text)
        return final, text


# ---------------------------------------------------------------------------
# HTML helpers
# ---------------------------------------------------------------------------

class FormParser(HTMLParser):
    """Collects the forms of a page with their inputs."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.current = {"action": a.get("action") or "", "inputs": []}
            self.forms.append(self.current)
        elif tag in ("input", "select") and self.current is not None:
            self.current["inputs"].append(a)

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


def page_text(fragment):
    """Visible text of an HTML fragment, one line per block."""
    fragment = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)<br\s*/?>|</(div|p|li|h\d|span|a|td|tr)>", "\n", fragment)
    text = html.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return [re.sub(r"\s+", " ", line).strip() for line in text.split("\n") if line.strip()]


def logged_in(text):
    return bool(re.search(r'href="/logout|/logout"|class="[^"]*user-menu', text)) and not re.search(
        r'type="password"', text)


# ---------------------------------------------------------------------------
# Schoology pages
# ---------------------------------------------------------------------------

def login(session, username, password):
    url, text = session.request("/login")
    parser = FormParser()
    parser.feed(text)
    form = next((f for f in parser.forms if any((i.get("type") or "").lower() == "password" for i in f["inputs"])), None)
    if form is None:
        raise ScrapeError("No login form found on the Schoology login page. If your school's login sends "
                          "you to Google or Microsoft, this script can't log in.")
    data = {}
    user_field = pass_field = None
    for inp in form["inputs"]:
        name = inp.get("name")
        if not name:
            continue
        kind = (inp.get("type") or "text").lower()
        if kind == "password":
            pass_field = name
        elif kind in ("text", "email") and user_field is None:
            user_field = name
        elif kind in ("hidden", "submit") or kind == "select":
            data[name] = inp.get("value") or ""
        elif kind in ("checkbox", "radio") and "checked" in inp:
            data[name] = inp.get("value") or "on"
    if not user_field or not pass_field:
        raise ScrapeError("The login form doesn't look like a username/password form.")
    data[user_field] = username
    data[pass_field] = password
    action = urllib.parse.urljoin(url, html.unescape(form["action"]) or url)
    final, text = session.request(action, data)
    if not logged_in(text):
        final, text = session.request("/home")
    if not logged_in(text):
        raise ScrapeError("Login failed: check your username and password (or run with --debug).")
    print("Logged in.")


def my_profile(session):
    final, text = session.request("/user")
    m = re.search(r"/user/(\d+)", final) or re.search(r'href="/user/(\d+)(?:/info)?"', text)
    if not m:
        raise ScrapeError("Could not find your own profile.")
    return m.group(1)


def find_user(session, name):
    """Return (uid, display name) for a name, a profile link or a user id."""
    m = re.search(r"/user/(\d+)", name) or re.fullmatch(r"\s*(\d{4,})\s*", name)
    if m:
        return m.group(1), None
    _, text = session.request("/search/user?" + urllib.parse.urlencode({"s": name}))
    results = []
    for uid, label in re.findall(r'href="/user/(\d+)(?:/info)?"[^>]*>(.*?)</a>', text, re.S):
        label = " ".join(page_text(label))
        if label and (uid, label) not in results:
            results.append((uid, label))
    exact = [r for r in results if r[1].lower() == name.lower()]
    if exact:
        return exact[0]
    loose = [r for r in results if all(part in r[1].lower() for part in name.lower().split())]
    if len(loose) == 1:
        return loose[0]
    if len(loose) > 1:
        raise ScrapeError(f"several people match “{name}”: " + ", ".join(f"{l} (/user/{u})" for u, l in loose[:5])
                          + ". Give their profile link instead.")
    raise ScrapeError(f"nobody found for “{name}”. Check the spelling or give their profile link.")


def parse_courses(text):
    """Courses on a profile: [{course, section, period}]. Each course is a link to
    /course/<id>; the section is the first line of text that follows it."""
    links = list(re.finditer(r'<a\b[^>]*href="/course/(\d+)[^"]*"[^>]*>(.*?)</a>', text, re.S | re.I))
    courses = []
    seen = set()
    for i, m in enumerate(links):
        title_lines = page_text(m.group(2))
        if not title_lines:
            continue  # a picture link: the title link follows
        title = " ".join(title_lines)
        end = links[i + 1].start() if i + 1 < len(links) else min(len(text), m.end() + 2000)
        after = page_text(text[m.end():end])
        section = after[0] if after else ""
        if section.lower() in ("", title.lower()):
            section = after[1] if len(after) > 1 else ""
        if len(section) > 120:
            section = ""
        key = (m.group(1), title, section)
        if key in seen:
            continue
        seen.add(key)
        p = PERIOD_RE.search(section) or PERIOD_RE.search(title)
        courses.append({"course": title, "section": section, "period": f"Period {int(p.group(1))}" if p else OTHER})
    return courses


def profile_courses(session, uid):
    name = None
    for path in (f"/user/{uid}/courses/list", f"/user/{uid}/courses", f"/user/{uid}/info"):
        _, text = session.request(path)
        if name is None:
            m = re.search(r'<h2[^>]*class="[^"]*page-title[^"]*"[^>]*>(.*?)</h2>', text, re.S) \
                or re.search(r"<title>(.*?)</title>", text, re.S)
            if m:
                name = " ".join(page_text(m.group(1))).split("|")[0].strip()
        courses = parse_courses(text)
        if courses:
            return name, courses
    return name, []


# ---------------------------------------------------------------------------
# Sheet
# ---------------------------------------------------------------------------

def period_key(period):
    m = re.search(r"(\d+)$", period)
    return (0, int(m.group(1))) if m else (1, 0)


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def build(people, out_dir, find=None):
    """people: {name: [course dicts]}"""
    os.makedirs(out_dir, exist_ok=True)
    periods = sorted({c["period"] for cs in people.values() for c in cs}, key=period_key)
    label = lambda c: f"{c['course']} ({c['section']})" if c["section"] else c["course"]
    write_csv(os.path.join(out_dir, "master_schedule.csv"), ["Name"] + periods,
              [[name] + [" / ".join(label(c) for c in courses if c["period"] == p) for p in periods]
               for name, courses in people.items()])

    classes = {}
    for name, courses in people.items():
        for c in courses:
            classes.setdefault((c["course"], c["section"], c["period"]), []).append(name)
    rows = sorted(classes.items(), key=lambda kv: (period_key(kv[0][2]), kv[0][0].lower()))
    write_csv(os.path.join(out_dir, "classes.csv"), ["Period", "Course", "Section", "People", "How many"],
              [[p, c, s, ", ".join(names), len(names)] for (c, s, p), names in rows])

    print(f"\nWrote {len(people)} people to {os.path.abspath(out_dir)}/master_schedule.csv and classes.csv")
    together = [(k, n) for k, n in rows if len(n) > 1]
    if together:
        print("\nClasses you share:")
        for (c, s, p), names in together:
            print(f"  {p:<14} {c}{' (' + s + ')' if s else ''}: {', '.join(names)}")
    if find:
        print(f"\nWho takes something matching “{find}”:")
        hits = [(k, n) for k, n in rows if find.lower() in (k[0] + " " + k[1]).lower()]
        for (c, s, p), names in hits:
            print(f"  {p:<14} {c}{' (' + s + ')' if s else ''}: {', '.join(names)}")
        if not hits:
            print("  nobody in the list")


def main():
    parser = argparse.ArgumentParser(description="Schedule sheet for you and your friends, from Schoology.")
    parser.add_argument("link", help="your Schoology link, e.g. https://myschool.schoology.com")
    parser.add_argument("username", help="your Schoology username or email")
    parser.add_argument("friends", nargs="*", help="friends' names (as in Schoology) or profile links")
    parser.add_argument("--friends-file", help="text file with one friend (name or profile link) per line")
    parser.add_argument("--out", default=os.path.join(os.path.expanduser("~"), "schedules"),
                        help="output folder (default: schedules in your home folder)")
    parser.add_argument("--find", help="also list who takes a class matching this text")
    parser.add_argument("--debug", action="store_true", help="save the pages read in OUT/debug/")
    args = parser.parse_args()

    friends = list(args.friends)
    if args.friends_file:
        with open(args.friends_file, encoding="utf-8") as f:
            friends += [line.strip() for line in f if line.strip() and not line.startswith("#")]
    if not friends:
        print("No friends given: the sheet will only contain your own schedule.")
    if len(friends) > 40:
        sys.exit("That's a lot of people: this script is meant for a list of friends (40 at most).")

    link = args.link if args.link.startswith("http") else "https://" + args.link
    debug_dir = os.path.join(args.out, "debug") if args.debug else None
    if debug_dir:
        os.makedirs(debug_dir, exist_ok=True)
    password = os.environ.get("SCHOOLOGY_PASSWORD") or getpass.getpass("Schoology password (hidden): ")
    session = Session(link, debug_dir)

    people = {}
    problems = []
    try:
        login(session, args.username, password)
        me_name, my_courses = profile_courses(session, my_profile(session))
        people[me_name or "Me"] = my_courses
        print(f"  {me_name or 'Me'}: {len(my_courses)} courses")
        for friend in friends:
            try:
                uid, display = find_user(session, friend)
                name, courses = profile_courses(session, uid)
                name = display or name or friend
                if not courses:
                    problems.append(f"{name}: no course list found on their profile")
                people[name] = courses
                print(f"  {name}: {len(courses)} courses")
            except ScrapeError as exc:
                problems.append(f"{friend}: {exc}")
                print(f"  {friend}: {exc}")
    except ScrapeError as exc:
        sys.exit(f"Error: {exc}")

    build(people, args.out, args.find)
    if problems:
        print("\nCould not get everything:")
        for p in problems:
            print(f"  {p}")
        if not args.debug:
            print("Run again with --debug and send the files of the debug folder if this looks wrong.")


if __name__ == "__main__":
    main()
