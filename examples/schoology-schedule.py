#!/usr/bin/env python3
"""Build a master schedule sheet from Schoology.

What it does
------------
1. Reads YOUR courses from Schoology with your personal API key, and the
   member list of each of your courses (who you share each class with).
2. Writes, in the output folder:
   - my_schedule.csv     your own schedule, in a small format you can share
   - master_schedule.csv one row per student, one column per period, saying
                         which class each student has when (as far as known)
   - shared_classes.csv  for each of your classes: who from the sheet is in it
3. Optionally merges the my_schedule.csv files your friends send you
   (--merge), so their whole schedule appears in the master sheet, not just
   the classes you share. Each friend runs this script with their own key.

Your API key
------------
Open <your Schoology link>/api (for example https://myschool.schoology.com/api)
while logged in, and copy the Consumer Key and Consumer Secret. The script
asks for them when it starts (the secret isn't shown or saved). You can also
set SCHOOLOGY_KEY and SCHOOLOGY_SECRET in the environment.

Examples
--------
  schoology-schedule.py https://myschool.schoology.com
  schoology-schedule.py https://myschool.schoology.com --merge alex_schedule.csv sam_schedule.csv
  schoology-schedule.py --only-merge alex_schedule.csv sam_schedule.csv my_schedule.csv
  schoology-schedule.py https://myschool.schoology.com --find "chem"

Only shows information your own account can already see in Schoology.
"""

import argparse
import csv
import getpass
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.schoology.com/v1"

# "Period 3", "Per. 3", "P3", "3rd period", "Block A"... in a section or course title
PERIOD_PATTERNS = [
    re.compile(r"\b(?:period|per\.?|pd\.?)\s*([0-9]+|[a-z])\b", re.I),
    re.compile(r"\b([0-9]+)(?:st|nd|rd|th)\s+(?:period|per\.?|pd\.?)\b", re.I),
    re.compile(r"\bblock\s*([0-9]+|[a-z])\b", re.I),
    re.compile(r"(?:^|[\s(\-])p([0-9]+)\b", re.I),
]


class SchoologyError(Exception):
    pass


class Schoology:
    """Minimal Schoology REST client (two-legged OAuth 1.0, PLAINTEXT over HTTPS)."""

    def __init__(self, key, secret, base=API):
        self.key = key
        self.secret = secret
        self.base = base.rstrip("/")

    def _auth(self):
        params = {
            "realm": "Schoology API",
            "oauth_consumer_key": self.key,
            "oauth_token": "",
            "oauth_nonce": secrets.token_hex(8),
            "oauth_timestamp": str(int(time.time())),
            "oauth_signature_method": "PLAINTEXT",
            "oauth_version": "1.0",
            "oauth_signature": urllib.parse.quote(self.secret, safe="") + "%26",
        }
        return "OAuth " + ", ".join(f'{k}="{v}"' for k, v in params.items())

    def get(self, path_or_url, params=None):
        url = path_or_url if path_or_url.startswith("http") else self.base + path_or_url
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        # Schoology answers some requests with redirects (e.g. /users/me): follow
        # them ourselves, so that every request gets a fresh signature.
        for _ in range(5):
            req = urllib.request.Request(url, headers={"Authorization": self._auth(), "Accept": "application/json"})
            try:
                with _NO_REDIRECT.open(req, timeout=30) as res:
                    return json.loads(res.read().decode("utf-8") or "null")
            except urllib.error.HTTPError as exc:
                if exc.code in (301, 302, 303, 307, 308) and exc.headers.get("Location"):
                    url = urllib.parse.urljoin(url, exc.headers["Location"])
                    continue
                if exc.code in (401, 403):
                    raise SchoologyError(
                        "Schoology refused the API key (wrong key or secret?). Get them again from "
                        "<your Schoology link>/api.")
                if exc.code == 429:
                    time.sleep(5)
                    continue
                raise SchoologyError(f"Schoology answered {exc.code} for {url}")
            except urllib.error.URLError as exc:
                raise SchoologyError(f"Could not reach Schoology: {exc.reason}")
        raise SchoologyError(f"Too many redirects for {url}")

    def get_all(self, path, key):
        """Follow Schoology's paging ("links": {"next": ...})."""
        items = []
        data = self.get(path, {"start": 0, "limit": 200})
        while data:
            items.extend(data.get(key) or [])
            nxt = (data.get("links") or {}).get("next")
            data = self.get(nxt) if nxt else None
        return items


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_NO_REDIRECT = urllib.request.build_opener(_NoRedirect)


def find_period(*titles):
    for title in titles:
        for pattern in PERIOD_PATTERNS:
            m = pattern.search(title or "")
            if m:
                value = m.group(1).upper()
                return f"Period {value}" if value.isdigit() else f"Block {value}"
    return ""


def period_sort_key(period):
    m = re.search(r"(\d+)$", period)
    return (0, int(m.group(1)), period) if m else (1, 0, period or "~")


def fetch_from_schoology(client):
    me = client.get("/users/me")
    my_name = me.get("name_display") or f"{me.get('name_first', '')} {me.get('name_last', '')}".strip()
    sections = client.get_all(f"/users/{me['uid']}/sections", "section")
    classes = []
    for sec in sections:
        course = sec.get("course_title") or sec.get("section_title") or "Course"
        title = sec.get("section_title") or ""
        period = find_period(title, course, sec.get("section_code") or "")
        members = client.get_all(f"/sections/{sec['id']}/enrollments", "enrollment")
        teachers = [m.get("name_display", "") for m in members if str(m.get("admin")) == "1"]
        students = sorted({m.get("name_display", "") for m in members
                           if str(m.get("admin")) != "1" and m.get("name_display")})
        classes.append({"course": course, "section": title, "period": period,
                        "teacher": ", ".join(t for t in teachers if t), "students": students})
        print(f"  {period or '(no period found)':<12} {course} — {len(students)} students")
    return my_name, classes


def read_schedule(path):
    """A my_schedule.csv file: Student, Period, Course, Section, Teacher."""
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("Student") and row.get("Course"):
                rows.append({k: (row.get(k) or "").strip() for k in ("Student", "Period", "Course", "Section", "Teacher")})
    return rows


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def build(my_name, classes, shared, out_dir, find=None):
    # student -> period -> set of courses
    sheet = {}

    def put(student, period, course):
        sheet.setdefault(student, {}).setdefault(period or "(unknown period)", set()).add(course)

    for c in classes:
        put(my_name, c["period"], c["course"])
        for student in c["students"]:
            put(student, c["period"], c["course"])
    complete = {my_name} if my_name else set()
    for row in shared:  # friends' own schedules: complete for them
        put(row["Student"], row["Period"], row["Course"])
        complete.add(row["Student"])

    periods = sorted({p for s in sheet.values() for p in s}, key=period_sort_key)
    os.makedirs(out_dir, exist_ok=True)

    if my_name and classes:
        write_csv(os.path.join(out_dir, "my_schedule.csv"), ["Student", "Period", "Course", "Section", "Teacher"],
                  [[my_name, c["period"], c["course"], c["section"], c["teacher"]]
                   for c in sorted(classes, key=lambda c: period_sort_key(c["period"]))])

    # Complete schedules first (you and the friends who shared), then classmates
    students = sorted(sheet, key=lambda s: (s not in complete, s.lower()))
    write_csv(os.path.join(out_dir, "master_schedule.csv"), ["Student", "Schedule"] + periods,
              [[s, "complete" if s in complete else "only shared classes"]
               + [" / ".join(sorted(sheet[s].get(p, ()))) for p in periods] for s in students])

    if classes:
        known = set(sheet)
        write_csv(os.path.join(out_dir, "shared_classes.csv"), ["Period", "Course", "Teacher", "Classmates"],
                  [[c["period"], c["course"], c["teacher"], ", ".join(s for s in c["students"] if s != my_name and s in known)]
                   for c in sorted(classes, key=lambda c: period_sort_key(c["period"]))])

    print(f"\nWrote {len(students)} students x {len(periods)} periods to {os.path.abspath(out_dir)}/")
    for name in ("master_schedule.csv", "my_schedule.csv", "shared_classes.csv"):
        if os.path.exists(os.path.join(out_dir, name)):
            print(f"  {name}")

    if find:
        # "Who takes X?" — handy when changing schedules
        needle = find.lower()
        print(f"\nWho takes something matching “{find}”:")
        hits = 0
        for p in periods:
            names = sorted(s for s in sheet if any(needle in c.lower() for c in sheet[s].get(p, ())))
            if names:
                hits += 1
                courses = sorted({c for s in names for c in sheet[s][p] if needle in c.lower()})
                print(f"  {p}: {' / '.join(courses)}\n    {', '.join(names)}")
        if not hits:
            print("  nobody in the sheet")


def main():
    parser = argparse.ArgumentParser(description="Build a master schedule sheet from Schoology.")
    parser.add_argument("link", nargs="?", help="your Schoology link, e.g. https://myschool.schoology.com")
    parser.add_argument("--merge", nargs="*", default=[], metavar="CSV",
                        help="my_schedule.csv files your friends sent you")
    parser.add_argument("--only-merge", nargs="*", metavar="CSV",
                        help="don't contact Schoology, only merge these schedule files")
    parser.add_argument("--out", default="schedules", help="output folder (default: ./schedules)")
    parser.add_argument("--find", help="also list who takes a class matching this text, per period")
    parser.add_argument("--api", default=API, help=argparse.SUPPRESS)
    args = parser.parse_args()

    shared = []
    for path in (args.only_merge or []) + args.merge:
        try:
            rows = read_schedule(path)
        except OSError as exc:
            sys.exit(f"Can't read {path}: {exc.strerror}")
        print(f"Merged {path}: {len({r['Student'] for r in rows})} student(s), {len(rows)} classes")
        shared.extend(rows)

    my_name, classes = "", []
    if args.only_merge is None:
        if not args.link:
            parser.error("give your Schoology link (or use --only-merge)")
        link = args.link if args.link.startswith("http") else "https://" + args.link
        key = os.environ.get("SCHOOLOGY_KEY") or input(f"Consumer key (from {link.rstrip('/')}/api): ").strip()
        secret = os.environ.get("SCHOOLOGY_SECRET") or getpass.getpass("Consumer secret (hidden): ").strip()
        print("Reading your courses from Schoology…")
        try:
            my_name, classes = fetch_from_schoology(Schoology(key, secret, args.api))
        except SchoologyError as exc:
            sys.exit(f"Error: {exc}")
        if not classes:
            print("No courses found for this account.")

    build(my_name, classes, shared, args.out, args.find)


if __name__ == "__main__":
    main()
