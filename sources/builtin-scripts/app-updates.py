#!/usr/bin/env python3
"""Check and upgrade the YunoHost apps that aren't in the catalog (custom apps).

HOW IT WORKS
  YunoHost's admin interface can only upgrade apps from its catalog. For
  apps installed from a link (like Server Manager), this script finds the
  link of their repository, checks whether it has newer code than what is
  installed, and runs the upgrade for you. Needs the app's full (root) access.

  The repository link of an app is, in this order:
    1. the one you saved with --set-url,
    2. the "code" link in the app's package, when it is a YunoHost package
       (a repository whose name ends with _ynh),
  otherwise the app is listed as "link needed": save it once with --set-url.

USAGE (put these in the Arguments field of the Scripts tab, or nothing)
  (nothing)                   list the custom apps and check for updates
  --upgrade APP [APP ...]     upgrade these apps (e.g. --upgrade server-manager)
  --all                       upgrade every custom app that has an update
  --set-url APP LINK          remember the repository link of an app, e.g.
                              --set-url myapp https://github.com/me/myapp_ynh
                              (add /tree/BRANCH to follow another branch)
  --forget-url APP            forget a saved link
  --include-catalog           also list catalog apps (upgrade those from the
                              YunoHost admin interface)

  Upgrading Server Manager itself from its terminal is fine: it restarts by
  itself about 10 seconds after the upgrade ends, which closes the terminal.
"""

import argparse
import json
import os
import re
import subprocess
import sys

SAVED_URLS = "/etc/yunohost/server-manager-app-urls.json"
APPS_DIR = "/etc/yunohost/apps"


def run(cmd, check=True, timeout=120):
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
    except FileNotFoundError:
        sys.exit(f"Command not found: {cmd[0]}. Is this a YunoHost server?")
    except subprocess.TimeoutExpired:
        return None
    if check and res.returncode != 0:
        sys.exit(f"{' '.join(cmd)} failed:\n{res.stderr.strip() or res.stdout.strip()}")
    return res


def yunohost_json(*args):
    res = run(["yunohost", *args, "--output-as", "json"])
    try:
        return json.loads(res.stdout)
    except ValueError:
        sys.exit(f"Unexpected answer from 'yunohost {' '.join(args)}'")


def load_saved():
    try:
        with open(SAVED_URLS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_saved(urls):
    os.makedirs(os.path.dirname(SAVED_URLS), exist_ok=True)
    with open(SAVED_URLS, "w", encoding="utf-8") as f:
        json.dump(urls, f, indent=1, sort_keys=True)


def app_setting(app, key):
    """Read a setting straight from the app's settings.yml (fast, no yunohost call)."""
    try:
        with open(os.path.join(APPS_DIR, app, "settings.yml"), encoding="utf-8") as f:
            for line in f:
                m = re.match(rf"^{re.escape(key)}:\s*['\"]?([^'\"\n]*)", line)
                if m:
                    return m.group(1).strip()
    except OSError:
        pass
    return ""


def package_code_url(app):
    """The 'code' link of the app's own manifest, when it's a YunoHost package repository."""
    path = os.path.join(APPS_DIR, app, "manifest.toml")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        try:
            with open(os.path.join(APPS_DIR, app, "manifest.json"), encoding="utf-8") as f:
                data = json.load(f)
            url = (data.get("upstream") or {}).get("code") or data.get("url") or ""
        except (OSError, ValueError):
            return ""
    else:
        m = re.search(r'^\s*code\s*=\s*"([^"]+)"', text, re.M)
        url = m.group(1) if m else ""
    url = url.strip().rstrip("/")
    if re.search(r"_ynh(\.git)?$", url):
        return url
    return ""


def split_branch(url):
    """https://github.com/x/y_ynh/tree/main -> (https://github.com/x/y_ynh, main)"""
    m = re.match(r"^(.*?)/(?:-/)?tree/([A-Za-z0-9._-]+)/?$", url)
    return (m.group(1), m.group(2)) if m else (url.rstrip("/"), None)


def resolve(url):
    """Return (upgrade link with /tree/BRANCH, latest commit), or (None, None).
    YunoHost can't use a branch whose name contains "/", and guesses the
    default branch wrong in that case: always give it an explicit branch."""
    repo, branch = split_branch(url)
    res = run(["git", "ls-remote", "--symref", repo, "HEAD", "refs/heads/*"], check=False, timeout=30)
    if res is None or res.returncode != 0:
        return None, None
    heads = {}
    default = None
    for line in res.stdout.splitlines():
        m = re.match(r"^ref: refs/heads/(\S+)\s+HEAD$", line)
        if m:
            default = m.group(1)
            continue
        parts = line.split()
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            heads[parts[1][len("refs/heads/"):]] = parts[0]
    if not branch:
        candidates = [default] if default and "/" not in default else []
        candidates += ["main", "master"]
        branch = next((b for b in candidates if b in heads), None)
    if not branch or branch not in heads or "/" in branch:
        return None, None
    return f"{repo}/tree/{branch}", heads[branch]


def latest_revision(url):
    return resolve(url)[1]


def catalog_ids():
    data = yunohost_json("app", "catalog")
    apps = data.get("apps", {})
    return set(apps.keys() if isinstance(apps, dict) else (a.get("id") for a in apps))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     usage="%(prog)s [--upgrade APP ... | --all | --set-url APP LINK]")
    parser.add_argument("--upgrade", nargs="+", metavar="APP")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--set-url", nargs=2, metavar=("APP", "LINK"))
    parser.add_argument("--forget-url", metavar="APP")
    parser.add_argument("--include-catalog", action="store_true")
    args = parser.parse_args()

    if os.geteuid() != 0:
        sys.exit("This script needs root: enable the full access of Server Manager in its configuration.")

    saved = load_saved()
    installed = {a["id"]: a for a in yunohost_json("app", "list").get("apps", [])}

    if args.set_url:
        app, url = args.set_url
        if app not in installed:
            sys.exit(f"No installed app called {app}. Installed: {', '.join(sorted(installed))}")
        if not re.match(r"^https://[^\s]+_ynh(/(?:-/)?tree/[A-Za-z0-9._-]+)?/?$", url):
            sys.exit("The link must be the https link of a YunoHost package repository (its name ends with _ynh),\n"
                     "optionally followed by /tree/BRANCH.")
        if latest_revision(url) is None:
            sys.exit(f"Can't read the repository {url}: check the link.")
        saved[app] = url.rstrip("/")
        save_saved(saved)
        print(f"Saved: {app} is upgraded from {saved[app]}")
        return
    if args.forget_url:
        saved.pop(args.forget_url, None)
        save_saved(saved)
        print(f"Forgot the link of {args.forget_url}")
        return

    in_catalog = catalog_ids()
    rows = []
    for app, info in sorted(installed.items()):
        base = app.split("__")[0]
        catalog = base in in_catalog and app not in saved
        if catalog and not args.include_catalog:
            continue
        url = saved.get(app) or package_code_url(app)
        current = app_setting(app, "current_revision")
        upgrade_url, latest = resolve(url) if url and not catalog else (None, None)
        if catalog:
            status = "catalog app: upgrade it from the YunoHost admin"
        elif not url:
            status = "link needed: --set-url " + app + " LINK"
        elif latest is None:
            status = "can't read the repository"
        elif current and current != "?" and latest.startswith(current[:7]) or (current and latest == current):
            status = "up to date"
        else:
            status = "UPDATE AVAILABLE"
        rows.append({"app": app, "version": info.get("version", "?"), "url": upgrade_url or url, "current": current,
                     "latest": latest, "status": status})

    if not rows:
        print("No custom apps installed.")
        return

    width = max(len(r["app"]) for r in rows)
    print(f"{'App':<{width}}  {'Version':<14} {'Installed':<9} {'Latest':<9} Status")
    for r in rows:
        print(f"{r['app']:<{width}}  {r['version']:<14} {(r['current'] or '?')[:7]:<9} "
              f"{(r['latest'] or '?')[:7]:<9} {r['status']}")
        if r["url"]:
            print(f"{'':<{width}}  from {r['url']}")

    wanted = []
    if args.all:
        wanted = [r for r in rows if r["status"] == "UPDATE AVAILABLE"]
        if not wanted:
            print("\nEverything is up to date.")
    elif args.upgrade:
        by_app = {r["app"]: r for r in rows}
        for app in args.upgrade:
            r = by_app.get(app)
            if r is None:
                sys.exit(f"\n{app} isn't a custom app here (see the list above).")
            if not r["url"]:
                sys.exit(f"\nNo link known for {app}: save it first with --set-url {app} LINK")
            if r["latest"] is None:
                sys.exit(f"\nCan't read the repository of {app} ({r['url']}).")
            wanted.append(r)
    elif any(r["status"] == "UPDATE AVAILABLE" for r in rows):
        print("\nTo upgrade, run again with --upgrade APP (or --all).")

    # Upgrade Server Manager itself last: it restarts once its upgrade is over
    wanted.sort(key=lambda r: r["app"].split("__")[0] == "server-manager")
    failed = []
    for r in wanted:
        print(f"\n=== Upgrading {r['app']} from {r['url']} ===", flush=True)
        # --force: the code changed even when the version number didn't
        code = subprocess.call(["yunohost", "app", "upgrade", r["app"], "-u", r["url"], "--force"])
        if code != 0:
            failed.append(r["app"])
    if wanted:
        print("\nDone." if not failed else f"\nUpgrade failed for: {', '.join(failed)} (see the messages above).")
        sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
