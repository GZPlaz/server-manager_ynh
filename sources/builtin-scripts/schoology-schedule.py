#!/usr/bin/env python3
"""Build a schedule sheet for you and the friends you list, from Schoology.

HOW IT WORKS
  The script logs in to Schoology as you, finds each friend you list, reads
  the course list shown on their profile (and on yours), and writes two
  spreadsheets (CSV files, open them in the editor, Excel or Google Sheets):

    master_schedule.csv  one row per person, one column per period:
                         which course each person has when. Courses whose
                         section doesn't say "Period N" go in "Other courses".
    classes.csv          one row per class (course + section) with who from
                         your list is in it.

  Two people are in the same class when both the course and its section line
  are the same (so Chemistry period 2 and Chemistry period 5 are different).
  Your password is asked when the script starts (typing is hidden) and is
  never saved.

USAGE
  schoology-schedule.py LINK USERNAME [FRIEND ...] [options]

    LINK      your Schoology address, e.g. https://myschool.schoology.com
    USERNAME  what you type in the Schoology login form
    FRIEND    a friend's name as shown in Schoology, in quotes if it has a
              space ("Alex Kim"), or a link to their profile
              (https://myschool.schoology.com/user/123456/info)

  In the Scripts tab of Server Manager, put everything after the script name
  in the "Arguments" field and tap Run. Type your password in the command
  field under the terminal when it asks.

EXAMPLES
  A few friends:
    https://myschool.schoology.com my.name "Alex Kim" "Sam Lee"

  Who takes chemistry, and when (handy before changing schedules):
    https://myschool.schoology.com my.name "Alex Kim" "Sam Lee" --find chem

  A friend with a common name (use their profile link instead):
    https://myschool.schoology.com my.name https://myschool.schoology.com/user/123456/info

LOTS OF NAMES
  1. Put the names in a text file, one per line. In Server Manager: open your
     home folder (/root with full access), tap "New file", name it
     friends.txt, type the names and save:

       # my friends (lines starting with # are ignored)
       Alex Kim
       Sam Lee
       https://myschool.schoology.com/user/123456/info

  2. Run with --friends-file instead of typing the names:
       https://myschool.schoology.com my.name --friends-file friends.txt
     (the file is looked for where you give it, then in your home folder)

  3. One run reads at most 40 friends, about one page per second, so that
     Schoology doesn't flag your account. For more, split the names into
     several files and add each batch to the same sheet with --add:
       ... --friends-file friends1.txt
       ... --friends-file friends2.txt --add
       ... --friends-file friends3.txt --add
     --add keeps everyone already in the sheet and adds (or updates) the
     people of this run. Without --add, a run starts a new sheet.

  4. To update one friend later (they changed classes):
       ... "Alex Kim" --add

  5. Names that can't be found are listed at the end of the run: check their
     spelling as shown in Schoology, or use their profile link. When several
     people match a name, their profile links are printed: pick the right one.

OPTIONS
  --friends-file FILE  read friends from FILE (one per line)
  --add                add to the existing sheet instead of starting a new one
  --find TEXT          list who takes a course matching TEXT, period by period
  --out FOLDER         where to write the sheets (default: ~/schedules)
  --debug              save the pages read in FOLDER/debug/, to find out
                       why something can't be read

PROBLEMS
  "Login failed"           check username and password. Schools that log in
                           through Google or Microsoft can't be used.
  "no course list found"   the profile doesn't show courses to you.
  Courses all in "Other"   the section lines don't say "Period N".
  Anything else            run again with --debug and send the debug files.
"""

import argparse
import csv
import getpass
import html
import json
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
        # Network hiccups (timeouts, dropped connections) are retried a few times
        for attempt in range(4):
            try:
                with self.opener.open(req, timeout=30) as res:
                    text = res.read().decode(res.headers.get_content_charset() or "utf-8", "replace")
                    final = res.geturl()
                break
            except urllib.error.HTTPError as exc:
                text = exc.read().decode("utf-8", "replace")
                final = url
                if exc.code == 429:
                    raise ScrapeError("Schoology says too many requests: wait a while before trying again.")
                if exc.code >= 500 and attempt == 3:
                    raise ScrapeError(f"Schoology error {exc.code} on {url}")
                if exc.code < 500:
                    break
            except (urllib.error.URLError, OSError) as exc:  # includes timeouts and SSL errors
                if attempt == 3:
                    reason = getattr(exc, "reason", exc)
                    raise ScrapeError(f"Could not reach {url} after 4 tries: {reason}")
            finally:
                self.last = time.monotonic()
            time.sleep(3 * (attempt + 1))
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


def user_links(text, skip=()):
    """(uid, name) pairs for the links to user profiles in a page."""
    found = []
    for uid, label in re.findall(r'href="(?:https?://[^"/]+)?/user/(\d+)(?:/[a-z]+)?/?"[^>]*>(.*?)</a>', text, re.S):
        label = " ".join(page_text(label))
        if label and uid not in skip and (uid, label) not in found and len(label) < 80:
            found.append((uid, label))
    return found


def name_matches(wanted, label):
    w = wanted.lower().split()
    l = label.lower().replace(",", " ").split()
    return bool(w) and all(part in l for part in w)


class Finder:
    """Finds people: through Schoology's search, then among the members of
    your own courses. Remembers what each attempt saw, to explain failures."""

    SEARCH_PATHS = ("/search/user?s={q}", "/search/users?s={q}", "/search?s={q}&filter=user", "/search?s={q}")

    def __init__(self, session, my_uid, my_course_ids):
        self.session = session
        self.my_uid = my_uid
        self.my_course_ids = my_course_ids
        self.members = None  # {uid: name}, from the course member lists
        self.members_note = "members of your courses: not read"
        self.notes = []

    def _note(self, what, text, count):
        title = re.search(r"<title>(.*?)</title>", text or "", re.S)
        title = " ".join(page_text(title.group(1))) if title else "no title"
        self.notes.append(f"{what}: page “{title[:50]}”, {count} people links")

    def _search(self, name):
        for path in self.SEARCH_PATHS:
            final, text = self.session.request(path.format(q=urllib.parse.quote(name)))
            if "/login" in final and "/search" not in final:
                continue
            people = user_links(text, skip={self.my_uid})
            self._note(path.replace("s={q}", "s=…").replace("?s=…", "", 1) if path.endswith("{q}") else path.replace("s={q}&", ""), text, len(people))
            hits = [p for p in people if name_matches(name, p[1])]
            if hits:
                return hits
        return []

    def _load_members(self):
        self.members = {}
        failures = []
        for cid in self.my_course_ids:
            for path in (f"/enrollments/edit/members/course/{cid}/ajax?ss=&p=1",
                         f"/course/{cid}/members", f"/course/{cid}/enrollments"):
                try:
                    _, text = self.session.request(path)
                except ScrapeError as exc:  # one course failing doesn't stop the others
                    failures.append(str(exc))
                    continue
                if text.lstrip().startswith("{"):
                    try:
                        data = json.loads(text)
                        text = data.get("html") or json.dumps(data) if isinstance(data, dict) else text
                    except ValueError:
                        pass
                people = user_links(text, skip={self.my_uid})
                if people:
                    self.members.update(dict(people))
                    break
        self.members_note = f"members of your {len(self.my_course_ids)} courses: {len(self.members)} people found"
        if failures:
            self.members_note += f" ({len(failures)} page{"s" if len(failures) > 1 else ""} couldn't be read, e.g. {failures[0]})"

    def find(self, name):
        """Return (uid, display name) for a name, a profile link or a user id."""
        m = re.search(r"/user/(\d+)", name) or re.fullmatch(r"\s*(\d{4,})\s*", name)
        if m:
            return m.group(1), None
        self.notes = []
        hits = self._search(name)
        if not hits:
            if self.members is None:
                print("  (looking through the members of your courses, this takes a moment…)")
                self._load_members()
            hits = [(u, n) for u, n in self.members.items() if name_matches(name, n)]
            self.notes.append(self.members_note + (", none matching" if not hits else ""))
        exact = [h for h in hits if h[1].lower() == name.lower()]
        if exact or len(hits) == 1:
            return (exact or hits)[0]
        if hits:
            raise ScrapeError(f"several people match “{name}”: " + ", ".join(f"{l} (/user/{u})" for u, l in hits[:5])
                              + ". Give their profile link instead.")
        raise ScrapeError(f"nobody found for “{name}”. Check the spelling or give their profile link.\n"
                          + "\n".join("      tried " + n for n in self.notes))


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
        courses.append({"id": m.group(1), "course": title, "section": section, "period": f"Period {int(p.group(1))}" if p else OTHER})
    return courses


GENERIC_TITLES = {"courses", "course", "profile", "info", "schoology", "home", "user", "groups", "portfolios"}


def profile_name(text):
    """The person's name on a profile page (not a heading like "Courses")."""
    candidates = re.findall(r'<h2[^>]*class="[^"]*page-title[^"]*"[^>]*>(.*?)</h2>', text, re.S)
    candidates += re.findall(r"<title>(.*?)</title>", text, re.S)
    for c in candidates:
        for part in " ".join(page_text(c)).split("|"):
            part = part.strip()
            if part and part.lower() not in GENERIC_TITLES and len(part) < 80:
                return part
    return None


def profile_courses(session, uid):
    _, text = session.request(f"/user/{uid}/info")
    name = profile_name(text)
    for path in (f"/user/{uid}/courses/list", f"/user/{uid}/courses", None):
        if path:
            _, text = session.request(path)
        name = name or profile_name(text)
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


def load_people(out_dir):
    try:
        with open(os.path.join(out_dir, "people.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def build(people, out_dir, find=None):
    """people: {name: [course dicts]}"""
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "people.json"), "w", encoding="utf-8") as f:
        json.dump(people, f, indent=1)  # kept for --add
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
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     usage="%(prog)s LINK USERNAME [FRIEND ...] [options]")
    parser.add_argument("link", help="your Schoology link, e.g. https://myschool.schoology.com")
    parser.add_argument("username", help="your Schoology username or email")
    parser.add_argument("friends", nargs="*", help="friends' names (as in Schoology) or profile links")
    parser.add_argument("--friends-file", help="text file with one friend (name or profile link) per line")
    parser.add_argument("--out", default=os.path.join(os.path.expanduser("~"), "schedules"),
                        help="output folder (default: schedules in your home folder)")
    parser.add_argument("--find", help="also list who takes a class matching this text")
    parser.add_argument("--add", action="store_true",
                        help="add this run's people to the existing sheet instead of starting a new one")
    parser.add_argument("--debug", action="store_true", help="save the pages read in OUT/debug/")
    args = parser.parse_args()

    friends = list(args.friends)
    if args.friends_file:
        path = args.friends_file
        if not os.path.exists(path) and os.path.exists(os.path.join(os.path.expanduser("~"), path)):
            path = os.path.join(os.path.expanduser("~"), path)
        try:
            f = open(path, encoding="utf-8")
        except OSError as exc:
            sys.exit(f"Can't read the friends file {path}: {exc.strerror}")
        with f:
            friends += [line.strip() for line in f if line.strip() and not line.startswith("#")]
    if not friends:
        print("No friends given: the sheet will only contain your own schedule.")
    friends = list(dict.fromkeys(friends))  # same name twice: read once
    if len(friends) > 40:
        sys.exit(f"{len(friends)} friends: one run reads at most 40, so that Schoology doesn't flag your account.\n"
                 "Split them into several files and run once per file, adding --add from the second run on\n"
                 "(see --help, LOTS OF NAMES).")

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
        my_uid = my_profile(session)
        me_name, my_courses = profile_courses(session, my_uid)
        finder = Finder(session, my_uid, list(dict.fromkeys(c["id"] for c in my_courses)))
        people[me_name or "Me"] = my_courses
        print(f"  {me_name or 'Me'}: {len(my_courses)} courses")
        for friend in friends:
            try:
                uid, display = finder.find(friend)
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

    if args.add:
        previous = load_people(args.out)
        if previous:
            print(f"\nAdding to the existing sheet ({len(previous)} people already in it).")
        merged = dict(previous)
        merged.update(people)  # this run's data replaces older data for the same person
        people = merged
    build(people, args.out, args.find)
    if problems:
        print("\nCould not get everything:")
        for p in problems:
            print(f"  {p}")
        if not args.debug:
            print("To see more, add --debug at the end of the Arguments field (not as a separate\n"
                  "command) and run again: the pages read are saved in the debug folder.")


if __name__ == "__main__":
    main()
