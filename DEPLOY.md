# Deploying the bulletin generator

Production runs Gunicorn under systemd on a Linux VM. The existing bulletin
service listens at `0.0.0.0:8000` for direct use on the trusted homelab LAN.
The ESV integration runs inside this same process and adds no listening port.
The application itself intentionally has no user accounts.

The checkout and virtual environment are owned by the sudo-capable deployment
user. The service runs as the unprivileged `bulletin` user and can write only
to `/var/lib/bulletin`.

## One-time setup

Run these commands as the deployment user:

```sh
sudo apt update
sudo apt install -y python3-venv python3-pip cron \
    nodejs npm \
    libpango-1.0-0 libpangocairo-1.0-0 libcairo2 libgdk-pixbuf-2.0-0 \
    fonts-liberation poppler-utils

sudo useradd --system --shell /usr/sbin/nologin bulletin
sudo mkdir -p /var/lib/bulletin
sudo chown bulletin:bulletin /var/lib/bulletin

sudo mkdir -p /opt/bulletin-generator
sudo chown "$USER":"$USER" /opt/bulletin-generator
git clone https://github.com/larryherzogjr/bulletin-generator.git \
    /opt/bulletin-generator
cd /opt/bulletin-generator

python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements-dev.txt
npm ci --omit=dev --ignore-scripts --no-audit --no-fund
./.venv/bin/python -m pytest -q

sudo chgrp -R bulletin /opt/bulletin-generator
sudo chmod -R g+rX,o-rwx /opt/bulletin-generator
sudo find /opt/bulletin-generator -type d -exec chmod g+s {} +
sudo cp deploy/bulletin.service /etc/systemd/system/bulletin.service
sudo install -m 0644 deploy/bulletin-cleanup.cron \
    /etc/cron.d/bulletin-cleanup
sudo systemctl daemon-reload
sudo systemctl enable --now cron
sudo systemctl enable --now bulletin
curl -fsS http://127.0.0.1:8000/healthz && echo OK
```

## Automatic ESV Scripture

Register the church's noncommercial application at
[api.esv.org](https://api.esv.org/), then place the key in the root-owned
environment file referenced by the systemd unit. Do not commit the key:

```sh
sudo install -m 600 -o root -g root /dev/null /etc/bulletin-generator.env
sudoedit /etc/bulletin-generator.env
```

Add exactly this setting, using the key issued by Crossway:

```text
ESV_API_KEY=your-key-from-Crossway
```

Then restart the service:

```sh
sudo systemctl daemon-reload
sudo systemctl restart bulletin
```

The application stores only the Scripture references and source selection for
automatic ESV weeks. Passage text is fetched transiently for editor previews
and generated files, and is not retained in SQLite.

The version constraints validated by CI are applied automatically through
`requirements-dev.txt`. Do not install unconstrained dependencies in the
production virtual environment.

## Deliver Grace PowerPoint to the Windows display PC

### On Windows and the network

1. Connect the display PC by Ethernet and reserve its IPv4 address in DHCP
   using the Ethernet adapter's MAC address. `Get-NetAdapter -Physical` in
   PowerShell lists the physical adapters and their MAC addresses.
2. While signed in as the account that runs the slideshow, create a folder
   named **Grace Slides** on its Desktop. Share that folder as `GraceSlides`
   under **Properties → Sharing → Advanced Sharing**. Use the folder from
   that account's visible Desktop if Windows redirects Desktop into OneDrive.
3. Create a password-protected local standard account named `bulletin_push`.
   Under **Advanced Sharing → Permissions**, grant `bulletin_push` **Change**
   and **Read**, and remove the default **Everyone** entry on this share.
   Under **Properties → Security**, grant `bulletin_push` **Modify** on the
   folder. Use `DISPLAY-PC\bulletin_push` with the actual computer name when
   Windows asks you to select the account. Keep password-protected sharing on.
4. On the trusted Windows network profile, allow inbound TCP 445 from the
   Linux VM's source IP in Windows Defender Firewall. Verify the VM has a route
   to the display PC. If the PC is at a different site, use a private route
   such as a site-to-site VPN and keep TCP 445 off the public internet.

### On the Linux VM

Create a credentials file outside the checkout, readable by the `bulletin`
service group. The application uses the signed SMB client from its Python
requirements. Install the `smbclient` command if you want to run the manual
connectivity check below. The `install` command is for initial creation.
Use `sudoedit` directly when rotating an existing password.

```sh
sudo apt install -y smbclient
sudo install -m 0640 -o root -g bulletin /dev/null /etc/bulletin-display.smb
sudoedit /etc/bulletin-display.smb
```

Use the PC's actual Windows computer name for `domain` and the local account's
password for `password`.

```ini
username = bulletin_push
password = replace-with-the-local-account-password
domain = DISPLAY-PC
```

With the PC awake, replace `192.168.1.50` with its reservation and verify the
service account can connect.

```sh
sudo -u bulletin smbclient //192.168.1.50/GraceSlides -p 445 \
    -A /etc/bulletin-display.smb -c ls
```

Add these settings to `/etc/bulletin-generator.env`, preserving any existing
settings. Create it with root-only permissions (`0600`) if needed.

```ini
BULLETIN_DISPLAY_IP=192.168.1.50
BULLETIN_DISPLAY_SHARE=GraceSlides
BULLETIN_DISPLAY_AUTH_FILE=/etc/bulletin-display.smb
```

Restart with `sudo systemctl restart bulletin`. Open **Preview & download**
for a saved week and select **Send to display PC**. Keep or edit the suggested
filename, then select **Send PowerPoint**. Open the deck from **Desktop → Grace
Slides**. The send moves previous PowerPoint files into `OLD-SLIDES` and keeps
each archived copy if names collide. Close any open decks in the folder before
sending so Windows can move them.
The button is available to users who can reach this trusted-network app once
`BULLETIN_DISPLAY_IP` is configured.

### Optional wake-on-LAN

1. Run `powercfg /a` on the PC to identify the available sleep modes. For a
   traditional S3 sleep PC, enable wake-on-LAN in BIOS/UEFI and enable
   **Wake on Magic Packet** and **Allow this device to wake the computer**
   in the Ethernet adapter settings if exposed. For Modern Standby, follow
   the manufacturer's guidance for that model. Test using **Sleep** first.
   [Microsoft Windows power states](https://learn.microsoft.com/en-us/windows/win32/power/system-power-states#wake-on-lan-behavior)
2. Add both settings to `/etc/bulletin-generator.env` and restart the service.
   Use the Ethernet MAC and the actual IPv4 broadcast address of the display
   subnet. The example assumes a `/24` network. The VM needs to be able to send
   a UDP 9 broadcast onto that LAN. A routed VPN may allow SMB while requiring
   a separate wake relay on the display LAN.

   ```ini
   BULLETIN_DISPLAY_MAC=00:11:22:33:44:55
   BULLETIN_DISPLAY_BROADCAST=192.168.1.255
   ```

3. Put the PC to sleep and send the deck again. The app tries the magic packet
   when TCP 445 is unreachable and waits about 25 seconds for it to respond.
   If it fails, wake the PC manually and confirm the awake transfer first.

## Database and initial data

`BULLETIN_DB` points to `/var/lib/bulletin/bulletin.sqlite3`, outside the Git
checkout. Initialize or seed it as the service user:

```sh
sudo -u bulletin BULLETIN_DB=/var/lib/bulletin/bulletin.sqlite3 \
    /opt/bulletin-generator/.venv/bin/python \
    /opt/bulletin-generator/manage.py init

sudo -u bulletin BULLETIN_DB=/var/lib/bulletin/bulletin.sqlite3 \
    /opt/bulletin-generator/.venv/bin/python \
    /opt/bulletin-generator/manage.py seed
```

The seed content is fictional and exists only to demonstrate layout.

## Normal update workflow

After committing and pushing a tested change, run:

```sh
/opt/bulletin-generator/deploy/update.sh
```

When deploying a change to the updater itself, run the new script from a
temporary file so the entire update uses its current logic:

```sh
cd /opt/bulletin-generator
git fetch origin
update_script=$(mktemp)
git show origin/master:deploy/update.sh > "$update_script"
bash "$update_script"
rm -f "$update_script"
```

The updater refuses tracked local production changes, then:

1. records the currently deployed revision and fast-forwards Git;
2. installs the pinned Python and PowerPoint runtime dependencies;
3. creates an online timestamped SQLite backup;
4. runs pytest, checks database integrity and every stored week's schema, and
   renders all sample PDFs and the sample PowerPoint using `check --render
   --sample-only`. Saved drafts do not need to be ready for every output to
   deploy. The check loads `/etc/bulletin-generator.env` through systemd;
5. installs the current systemd unit and restarts the service;
6. verifies `/healthz`.

Any failure after the pull resets the clean checkout to the previous revision,
restores its dependencies and unit file, restarts it, and checks rollback
health. Both startup health checks retry while workers initialize. The database
backup is retained.

For a separate content check of the latest saved week, use `manage.py check
--render` without `--sample-only` as shown below. That check can fail when a
draft lacks a supported creed or other required content.

Environment overrides supported by the updater are `APP_DIR`, `SERVICE`,
`SERVICE_USER`, `SERVICE_GROUP`, `BULLETIN_DB`, `HEALTH_URL`, `UNIT_DEST`, and
`CRON_DEST`. `ENV_FILE` overrides the environment file used by render preflight
(default `/etc/bulletin-generator.env`); keep it aligned with the service unit.

## Old-week cleanup

The updater installs `/etc/cron.d/bulletin-cleanup`. Every day at 3:17 AM it
runs `manage.py purge --months 13` as the unprivileged `bulletin` user against
the production database. Cleanup compares the date entered in the week's
Weekly information (for example, `May 31, 2026`) with a 13-calendar-month
cutoff. It deletes only dates strictly older than that cutoff.

Weeks with **Keep** checked are never deleted. Weeks with a blank or
unrecognized date are also retained so a typo cannot destroy data. Manual
deletion enforces the same Keep flag on the server, in addition to disabling
the button in the browser.

Test the cleanup command manually at any time:

```sh
sudo -u bulletin BULLETIN_DB=/var/lib/bulletin/bulletin.sqlite3 \
    /opt/bulletin-generator/.venv/bin/python \
    /opt/bulletin-generator/manage.py purge --months 13
```

## Backups and recovery

Automatic backups are written under `/var/lib/bulletin/backups/`. Monitor that
directory and copy backups to a different machine or storage volume; an onsite
backup alone does not protect against VM/disk loss.

Create an extra backup at any time:

```sh
sudo -u bulletin BULLETIN_DB=/var/lib/bulletin/bulletin.sqlite3 \
    /opt/bulletin-generator/.venv/bin/python \
    /opt/bulletin-generator/manage.py backup
```

Verify the live database and render path:

```sh
sudo systemd-run --quiet --wait --pipe --collect \
    --property=User=bulletin --property=Group=bulletin \
    --property=WorkingDirectory=/opt/bulletin-generator \
    --property=EnvironmentFile=-/etc/bulletin-generator.env \
    --setenv=BULLETIN_DB=/var/lib/bulletin/bulletin.sqlite3 \
    /opt/bulletin-generator/.venv/bin/python \
    /opt/bulletin-generator/manage.py check --render
```

To restore, stop the service, preserve the failed database separately, copy a
chosen backup to `/var/lib/bulletin/bulletin.sqlite3`, restore ownership to
`bulletin:bulletin`, and start the service. Run `manage.py check --render`
before reopening access.

## Network boundary

Port 8000 is intended only for the trusted LAN/VPN. Restrict it at the host and
network firewalls and do not forward it from the public internet. nginx adds
HTTPS access through `https://home.grace/bulletin/` while Gunicorn keeps its
`0.0.0.0:8000` bind for existing direct LAN access. Both entry points serve the
same database and retain the app's existing access model.

### Add the home.grace nginx route

Deploy the application update first using the normal workflow above. The app
serves both `/` and `/bulletin/`; its WSGI dispatcher sets `SCRIPT_NAME` from
the actual path so links, form actions, redirects, static files, ESV requests,
and downloads keep the correct prefix. It does not trust forwarded host or
prefix headers from direct clients.

On the existing VM (`lherzog@10.20.30.45`), run:

```sh
cd /opt/bulletin-generator
sudo bash deploy/install-nginx.sh
```

The installer verifies the mounted app is healthy, backs up the nginx site and
any prior bulletin snippet, installs `deploy/nginx-home.grace.conf` as
`/etc/nginx/snippets/bulletin-generator.conf`, and includes it alongside the
announcements snippet in the existing home.grace TLS server. It validates nginx
before reloading and checks both HTTPS and direct health endpoints. The HTTPS
check retries while nginx's new workers take over after the reload. A failure
restores the previous nginx configuration. Re-running the installer does not
duplicate the include. It uses the existing home.grace certificate and local CA.

`/bulletin` redirects to `/bulletin/`. The proxy preserves the `/bulletin` path
and Host header, disables caching and upstream retries, and allows up to 300
seconds for rendering (Gunicorn's worker timeout remains 120 seconds).
The request limit remains 1 MiB; if raising `BULLETIN_MAX_CONTENT_LENGTH`, raise
`client_max_body_size` in the snippet as well. Keep `proxy_pass` without a
trailing slash so nginx preserves the prefix.

Check from a LAN client that trusts the church's CA:

```sh
curl --fail https://home.grace/bulletin/healthz
curl --fail http://10.20.30.45:8000/healthz
```

The app rejects browser requests marked cross-site and POST requests whose
Origin/Referer host differs from the requested host. The default JSON request
limit is 1 MiB (`BULLETIN_MAX_CONTENT_LENGTH=1048576`).

## Troubleshooting

| Symptom | Check |
|---|---|
| Service will not start | `sudo journalctl -u bulletin -n 50 --no-pager` |
| Native-library error | Confirm the Pango/Cairo packages above are installed |
| Font/layout drift | `fc-list \| grep -i liberation` |
| PDF returns HTTP 422 | Shorten the section named in the layout error |
| PowerPoint returns HTTP 422 | Complete the missing creed, lesson, sermon, hymn, or baptism field named on the error page |
| Gunicorn reports a `/home/bulletin` control-server error | Deploy the current systemd unit, which disables the unused Gunicorn control socket |
| Update refuses to run | `git status`; production tracked files must be clean |
| Preflight fails | Run pytest and `manage.py check --render` manually |
| Rollback also fails | Inspect the journal and verify DB ownership/path |
| Port conflict | `sudo ss -ltnp \| grep :8000` |
