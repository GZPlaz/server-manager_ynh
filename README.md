# Server Manager for YunoHost

A web file manager and terminal for your [YunoHost](https://yunohost.org) server. It does in the browser what you would otherwise do with an SFTP client like FileZilla and an SSH client: browse, upload, download, edit, move, copy, delete, change permissions and owners of your server's files, and run commands.

![Screenshot](doc/screenshots/screenshot.png)

## Features

- Folder tree, address bar, bookmarks, back/forward/up navigation, sortable columns (name, size, type, date, permissions, owner)
- Upload files and whole folders, with the toolbar or by drag & drop, in a transfer queue with progress, speed and an "already exists" prompt (overwrite / keep both / skip, for one file or the whole batch)
- Download files, and folders or multiple selections as a zip archive
- **Code editor** (the Editor button, or tap/double-click a text file): syntax highlighting (nginx, shell, YAML, JSON, PHP, Python, INI, TOML, Dockerfile, SQL, Markdown, HTML/CSS/JS…, detected from the file), several files open in tabs, find & replace, go to line, comment/uncomment, undo/redo, line wrap, text size, Ctrl+S. It warns if the file changed on the server meanwhile, and keeps the encoding (UTF-8, UTF-8 with BOM, Latin-1), line endings (LF/CRLF), permissions and owner of the file. "Open…" opens (or creates) any file by its path
- New file / new folder, rename (F2), copy / cut / paste (Ctrl+C/X/V), move by drag & drop onto a folder, delete
- Change permissions with a FileZilla-like dialog (checkboxes or numeric value, recursive, files only / folders only) and change owner and group
- Compress to zip, extract zip / tar / tar.gz / tar.bz2 / tar.xz archives
- Filter the current folder as you type, press Enter to search all subfolders (wildcards like `*.conf` work)
- Image preview, right-click menus, keyboard shortcuts, light/dark theme, mobile friendly
- **Web terminal**: a real shell in the browser (like SSH), in a resizable/maximizable panel. Full-screen programs such as `nano`, `vim`, `htop` or `less` work, as do colors, Ctrl+C and tab completion. "Open terminal here" on any folder, and a bar of special keys (Esc, Tab, Ctrl, arrows, ^C…) on touch devices such as iPads
- **Saved scripts** (the Scripts tab): write scripts in the code editor, keep them on the server and run them with one tap, with optional arguments. They run in the terminal, so their output is shown live and they can ask questions. "Run in terminal" on any file of the list (and the Run button of the editor) runs a shell or Python file directly
- **Built-in scripts**, ready to run from the Scripts tab (or to copy and adapt): `schoology-schedule.py` logs in to Schoology and builds a schedule sheet for you and the friends you list, from the course lists on their profiles
- Audit log of every change, with the YunoHost user who made it

## Installation

From the YunoHost admin interface (Applications > Install > "Install a custom app" at the bottom of the catalog), or from the command line:

```bash
sudo yunohost app install https://github.com/GZPlaz/server-manager_ynh/tree/main
```

> YunoHost can only install from a branch whose name has no `/`: use the `main` branch as above (or make it the repository's default branch, then the URL without `/tree/main` works too).

During installation you choose:

- **the URL** (default: `https://your.domain/files`),
- **the folder to manage**: `/` for the whole server, or a specific folder such as `/var/www`,
- **full access**: whether the app runs as `root` (needed to edit system files such as `/etc/...`) or as its own unprivileged system user,
- **the web terminal**: enabled or not.

All of them can be changed later in the app's configuration panel.

To upgrade after pulling changes:

```bash
sudo yunohost app upgrade server-manager -u https://github.com/GZPlaz/server-manager_ynh/tree/main --force
```

(Run upgrades from the YunoHost admin interface or a real SSH session, not from the app's own terminal: upgrading restarts the app, which ends its terminal sessions.)

## Upgrading custom apps without SSH

YunoHost's admin interface only upgrades apps from its catalog; apps installed from a link (like this one) normally need `yunohost app upgrade APP -u LINK` over SSH. The built-in script **app-updates.py** (Scripts tab › Built-in scripts) does it for you:

- **Run** with no arguments: lists your custom apps, with the installed and latest code of each, and which ones have an update.
- Arguments `--upgrade server-manager` (or any app name), or `--all`: upgrades them, with the progress shown in the terminal.
- Each app's repository link is found automatically when the app's package says where it lives (Server Manager does). For other apps, save it once: `--set-url myapp https://github.com/me/myapp_ynh` (add `/tree/BRANCH` to follow a specific branch).

It needs the app's full access (it runs YunoHost commands as root). Upgrading Server Manager itself this way is fine: the app restarts by itself about 10 seconds after the upgrade ends, which closes the terminal.

## Schoology schedule script

A built-in script (Scripts tab › Built-in scripts › `schoology-schedule.py`) that logs in to Schoology as you and builds a schedule sheet for you and the friends you list, from the course lists on their profiles. Tap **Help** next to it for the complete guide.

**Running it.** Fill its *Arguments* field and tap **Run**, then type your Schoology password in the command field under the terminal (hidden, never saved):

```
https://myschool.schoology.com my.name "Alex Kim" "Sam Lee"
```

- Names are as shown in Schoology, in quotes when they contain a space. A profile link (`https://myschool.schoology.com/user/123456/info`) works too, and is the way to go when several people share a name.
- Add `--find chem` to see who takes a matching course, period by period — handy before changing schedules.
- The results are in `~/schedules/` (`/root/schedules` with full access): `master_schedule.csv` (one row per person, one column per period; courses without "Period N" in their section go in "Other courses") and `classes.csv` (who from your list is in each class). Open them in the editor, or download them for Excel / Google Sheets.

**All your friends in one course.** Add `--course 3305225939` (the number from the course's link): friends are looked for in that course's member list first, which is the most reliable way to find them.

**Periods.** When a section doesn't say "Period N", the script works it out: a class has the same period for everybody in it, the number after the course code is used if it proves to be the period, and since nobody has two classes at once (1st and 2nd semester classes can share a period), a class that fits in only one free period gets it. `classes.csv` says how each period was found, and the sheet marks deduced and guessed ones. Add `--periods 8` (your school's number of periods) to make the deductions more reliable.

**Lots of names.**

1. Create a text file with one name (or profile link) per line, e.g. `/root/friends.txt` with *New file* in the file manager. Lines starting with `#` are ignored.
2. Use `--friends-file friends.txt` instead of typing the names (the file is looked for as given, then in your home folder).
3. One run reads at most 40 friends (about one page per second, so that Schoology doesn't flag your account). For more, split them into several files and build one sheet in batches:
   ```
   https://myschool.schoology.com my.name --friends-file friends1.txt
   https://myschool.schoology.com my.name --friends-file friends2.txt --add
   https://myschool.schoology.com my.name --friends-file friends3.txt --add
   ```
   `--add` keeps everyone already in the sheet and adds or updates this run's people; without it, a run starts a new sheet. It's also how you update one friend who changed classes: `... "Alex Kim" --add`.
4. Names that can't be found are listed at the end of the run: fix their spelling or use their profile link.

**If something goes wrong:** "Login failed" means a wrong username or password (schools that log in through Google or Microsoft can't be used); "no course list found" means the profile doesn't show its courses to you; for anything else, run again with `--debug` and look at (or send) the pages saved in `~/schedules/debug/`.

## Security

With full access, whoever can use this app effectively has root access to your server. Therefore:

- Only the `admins` group can access it after installation, and the permission is **protected**: it can't be opened to visitors (anonymous users).
- Authentication is done by the YunoHost SSO (SSOwat), which passes the logged-in user to the app. The app only listens on `127.0.0.1` and refuses requests without an authenticated user.
- Every request that changes something must carry a custom header and a same-origin `Origin`, which blocks cross-site request forgery.
- The browser UI runs under a strict Content-Security-Policy. Files are never served inline (except image previews, sandboxed), so a malicious HTML or SVG file can't run scripts in the app.
- Paths are normalized and confined to the managed folder, symlinks included.
- Essential system folders (`/etc`, `/usr`, `/var`, `/home`…) can't be deleted, renamed or moved.
- The systemd service drops every capability a file manager doesn't need, and a syscall filter blocks kernel module loading, mounting, rebooting, etc.
- Every change is logged in `/var/log/server-manager/server-manager.log` with the user who made it, as well as the opening and closing of terminal sessions.
- The terminal has its own YunoHost permission (`Terminal`, admins only by default), so you can let someone manage files without giving them a shell. It can also be disabled entirely in the configuration panel. Its WebSocket only accepts connections coming from the app's own page.
- With full access, each terminal session is started by `systemd-run` as a regular root session, outside the hardened service of the file manager, so that `apt`, `systemctl`, `yunohost`… work as over SSH.

## How it works

- `sources/server.py`: the backend, using only the Python standard library (no pip packages to install or keep up to date).
- `sources/terminal.py`: the web terminal (pseudo-terminal + WebSocket, also standard library only).
- `sources/static/`: the frontend, plain HTML/CSS/JavaScript without build step. Two libraries are shipped in `sources/static/vendor/`, so nothing is loaded from external sites:
  - the terminal emulator [xterm.js](https://xtermjs.org) 5.5.0 (MIT; 6.x needs Safari 16.4+, so 5.5 is used to support older iPads),
  - the code editor [CodeMirror 5](https://codemirror.net/5/) 5.65.21 (MIT), chosen over CodeMirror 6 because it runs on older browsers too.

The terminal connects with a WebSocket, and automatically switches to plain HTTP requests ("compatibility mode") when WebSockets don't get through (some proxies, VPNs or browsers). On touch devices a command line field and a bar of special keys are shown under it. If the browser can't run xterm.js at all, a simple text view is used. If the editor library can't load, a basic text editor is used.
- `scripts/`, `conf/`, `manifest.toml`, `config_panel.toml`: the YunoHost packaging (packaging v2, helpers 2.1).

NGINX forwards `https://your.domain/files/*` to the app (and the terminal's WebSocket to `/files/api/terminal`); SSOwat adds the `YNH_USER` header identifying the logged-in user.

## Development

Run the backend tests:

```bash
python3 -m unittest discover -s sources/tests -v
```

Run the app locally on a test folder (the `YNH_USER` header normally added by SSOwat must be supplied, e.g. with a browser extension or a reverse proxy):

```bash
SM_ROOT=/tmp/some-folder SM_PORT=8080 python3 sources/server.py
curl -H 'YNH_USER: me' http://127.0.0.1:8080/api/list?path=/
```

## License

MIT, see [LICENSE](LICENSE).
