### Who can use the app

By default only members of the `admins` group can open the app. You can allow other users or groups in the YunoHost admin interface (Users > Groups and permissions), but remember that with full access they will be able to modify any file of the server. The app can't be made public.

### Web terminal

The terminal (the "Terminal" tab at the bottom of the app, or the Terminal button) gives a shell on the server:

- with full access, a root shell, started as a separate systemd unit so that every command works as over SSH;
- without full access, a shell as the `__APP__` system user.

Who can use it is controlled by the separate **Terminal** permission of the app (only `admins` by default), so you can give someone access to the files without giving them a shell. It can be disabled entirely in the configuration panel (`main.access.terminal`).

If the terminal can't connect with a WebSocket (some proxies, VPNs or browsers block them), it automatically switches to "compatibility mode", which uses regular HTTP requests. If `systemd-run` doesn't work on the server, the app notices it when starting and runs the shells itself (as `root` but inside the app's sandbox: some commands like `systemctl` may then be refused); the reason is written in the app's log.

Upgrading or restarting the app ends the open terminal sessions: run `yunohost app upgrade` from the admin interface or a real SSH session rather than from the app's own terminal.

### Saved scripts

The Scripts tab keeps scripts in `/home/yunohost.app/__APP__/scripts/` (readable only by the user the app runs as, and included in the app's backups). They run in the web terminal, with the same rights as the terminal (root with full access), so they follow the **Terminal** permission: users without it can't see or run them. Saving, renaming, deleting and running scripts is recorded in the audit log.

Built-in scripts (shipped with the app, read-only) appear at the top of the Scripts tab: they can be run with arguments, show their help, or be copied to your own scripts to change them.

To upgrade apps installed from a link (this one included) without SSH, run the built-in script `app-updates.py` from the Scripts tab: without arguments it shows which custom apps have updates, `--upgrade APP` or `--all` upgrades them. Links it can't guess are saved once with `--set-url APP LINK` (stored in `/etc/yunohost/server-manager-app-urls.json`).

Upgrades and configuration changes no longer stop the app while they run: it restarts about 10 seconds after they finish, so they can safely be started from the app's own terminal.

### Changing the managed folder or the access level

Go to Applications > Server Manager > Configuration in the YunoHost admin interface, or use the command line:

```bash
sudo yunohost app config set __APP__ main.access.root_path -v /var/www
sudo yunohost app config set __APP__ main.access.full_access -v no
sudo yunohost app config set __APP__ main.access.terminal -v no
```

When full access is disabled, the app runs as the `__APP__` system user. To let it modify some files, give that user access to them, for example by adding it to the right group: `sudo usermod -aG www-data __APP__` then restart the service with `sudo systemctl restart __APP__`.

### Ownership of new files

When running with full access, new files and folders (uploaded, created, copied or extracted) get the owner and group of the folder they are created in, instead of `root`. Edited and overwritten files keep their owner and permissions.

### Protected folders

Essential system folders (`/`, `/etc`, `/usr`, `/var`, `/home`, `/var/www`, `/home/yunohost.app`…) can't be deleted, renamed or moved through the app, as a safety net. Their content can still be managed.

### Audit log

Every change made through the app (uploads, edits, deletions, moves, permission changes…), as well as the opening and closing of terminal sessions, is logged with the name of the user who made it in `/var/log/__APP__/__APP__.log`.

### Limits

- Files bigger than 10 MiB can't be edited in the browser (download them instead).
- Recursive searches stop after 1000 results or 20 seconds.
