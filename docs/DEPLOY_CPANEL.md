# Deploying WikiScholar on cPanel

WikiScholar is a Django app with a PostgreSQL database. On cPanel it runs through
**Setup Python App** (Phusion Passenger). No Docker, Redis or root access is needed.

## 0. What your hosting must have (ask the host if unsure)

| Need | Where to look in cPanel | Why |
|---|---|---|
| **Setup Python App** with **Python 3.10+** (3.12 best) | Software → Setup Python App | Django 5.1 |
| **PostgreSQL 13+** (16 best), or outbound port 5432 to an external one | Databases → PostgreSQL Databases | the app is PostgreSQL-only (integrity rules are DB triggers); Django 5.1 refuses older servers |
| The **`pg_trgm`** extension | ask the host / run `check_host` (step 5) | school-name matching |
| **SSH / Terminal** access | Advanced → Terminal | to run `migrate` and other commands |
| **SSL** for your domain | Security → SSL/TLS Status (AutoSSL) | the site forces HTTPS |
| **Cron Jobs** | Advanced → Cron Jobs | sends large bulk-message batches |

**MySQL-only hosting will not work.** Many cPanel hosts still ship PostgreSQL 9.x/10: too old.
In that case keep the app on cPanel and use an external PostgreSQL (next section), or use a VPS
(the repo's `docker-compose.yml` runs everything there).

### If the host's PostgreSQL is too old: external PostgreSQL (e.g. Neon)

1. From the cPanel Terminal, check outbound port 5432 is open:
   `python3 -c "import socket; socket.create_connection(('portquiz.net', 5432), 5); print('open')"`
2. Create a PostgreSQL 16 database at neon.tech (or Supabase/Aiven) in the region nearest the
   server (e.g. Singapore for `sg*` servers).
3. Prefer the **direct** connection (turn *Connection pooling* off, or remove `-pooler` from the
   host name). A pooled host also works: when `DB_HOST` contains `pooler` the app turns off
   server-side cursors automatically, which PgBouncer's transaction mode needs for CSV exports and
   bulk sends (`check_host` says so).
4. In `.env`: `DB_HOST=<host>`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_SSLMODE=require`.
   `PGCHANNELBINDING` is not needed. Never paste the password into chats or tickets; if you did,
   reset it in the provider's console.
5. Skip step 1 below (the cPanel database) and continue from step 2.

## 1. Create the database

cPanel → **PostgreSQL Databases**:

1. Create a database, e.g. `wikischolar` (cPanel shows it as `myacct_wikischolar`).
2. Create a user with a strong password (`myacct_wsuser`).
3. **Add the user to the database** with *ALL PRIVILEGES*.

## 2. Create the Python app

cPanel → **Setup Python App → Create Application**:

| Field | Value |
|---|---|
| Python version | 3.12 (or the newest 3.10+) |
| Application root | `wikischolar` (the folder the code goes into) |
| Application URL | your domain or subdomain, e.g. `register.example.org` |
| Application startup file | `passenger_wsgi.py` |
| Application Entry point | `application` |

Click **Create**, then open the app again (pencil icon). At the top it shows
"Enter to the virtual environment…" with a command like
`source /home/myacct/virtualenv/<application root>/3.12/bin/activate && cd /home/myacct/<application root>`.
**Copy that exact command**: the folder is named after *your* application root (for example
`wikischolar.example.org`) and the Python version you picked. Until it runs without an error,
`python` and `pip` don't exist in the Terminal. Your prompt then starts with `(<app root>:3.12)`.

## 3. Upload the code

On your computer, build the upload package:

```sh
python scripts/build_cpanel_zip.py      # -> dist/wikischolar-cpanel.zip
```

It leaves out `.venv`, `.pgsql`, `.pgdata`, caches, other zips and any `.env`. Upload it into the
application root (`/home/myacct/<application root>`) with **File Manager → Upload**, then
**Extract** it there (so `manage.py` sits directly in the application root, not in a subfolder). The folder must contain `passenger_wsgi.py`, `manage.py`, `requirements.txt`,
`apps/`, `config/`, `static/`, `templates/`, `data/`.

## 4. Settings file

Copy **`docs/cpanel.env.example`** (not the root `.env.example`, which is for Docker and
points at hosts `db` and `redis` that don't exist on cPanel) to `.env` in the application root
(File Manager → Copy, then Edit) and fill in:

* `DJANGO_SECRET_KEY` and `WS_CREDENTIALS_KEY`: generate each once (commands are in the file) and
  **keep a copy**. Changing `WS_CREDENTIALS_KEY` later means re-entering the email password and
  SMS API key.
* `DJANGO_ALLOWED_HOSTS` / `DJANGO_CSRF_TRUSTED_ORIGINS`: your real domain.
* `DB_NAME`, `DB_USER`, `DB_PASSWORD`: from step 1, with the cPanel prefix.
* Also open Setup Python App → *Environment variables*: anything set there overrides `.env`.

## 5. Install, check, set up the database

cPanel → **Terminal**, then:

Run these **in this order, one at a time**, and stop at the first error. `create_super_admin`
only works after `migrate` (before it, there is no `admins` table). It asks for the password
twice and shows nothing while you type; that password is your dashboard login.

```sh
source /home/myacct/virtualenv/<application root>/3.12/bin/activate && cd /home/myacct/<application root>
pip install -r requirements.txt
pip install -r requirements-exams.txt  # only for the Exams module; if it fails here, skip it: the rest works
python manage.py check_host            # must end with "This host can run WikiScholar."
python manage.py migrate
python manage.py createcachetable
python manage.py seed_reference        # 6 regions, 64 districts, 666 thanas (government list + cantonments, "Other thana")
python manage.py collectstatic --noinput
python manage.py create_super_admin --email you@wikimedia.org.bd --name "Your Name"
```

If `check_host` says **pg_trgm can't be created**, ask the host's support to run this once as a
PostgreSQL superuser in your database, then run `migrate` again:

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
```

## 6. Start it

Setup Python App → your app → **Restart**. Open `https://your-domain/` (the registration form)
and `https://your-domain/dashboard/` (sign in with the Super Admin from step 5).

After **every** code upload or `.env` change: run `migrate` and `collectstatic` if needed, then
click **Restart** (or `touch tmp/restart.txt` in the app root).

## 7. Cron job for large bulk sends

Batches up to 300 recipients send immediately; bigger ones are queued. cPanel → **Cron Jobs**, *Once
Per Minute*:

```sh
/home/myacct/virtualenv/<application root>/3.12/bin/python /home/myacct/<application root>/manage.py send_queued >/dev/null 2>&1
```

## 8. Email and SMS

Dashboard → **Email & SMS settings**:

* **Email**: Brevo or Google Mail as in the dashboard hints. Many shared hosts **block outgoing
  SMTP** (ports 587/465). If the test email times out or says "Network is unreachable", choose
  **Brevo (HTTPS API)** with a Brevo API key (`xkeysib-…`; it sends over port 443), ask the host to
  allow outgoing SMTP, or use the mailbox cPanel gives you (Email Accounts → *Connect Devices* shows
  its SMTP host, port and login) with the *Other SMTP server* option.
  Every email carries the **Reply-to** from Email settings (pre-filled `info@wikischolar.bd`).
* **Backup email service** (same page): save a second, different service and switch it on. When the
  main service fails to send (a block such as Google's `550` / `421`, a refused login, a timeout),
  registration emails are sent through the backup instead.
* **Delivery reports (Brevo)**: put a long random `NOTIFY_WEBHOOK_TOKEN` in `.env`
  (`python -c "import secrets; print(secrets.token_urlsafe(32))"`), Restart, then in Brevo add a
  transactional-email **webhook**: URL `https://<your-domain>/notifications/webhook/email/?token=<token>`,
  events *Delivered, Hard bounce, Invalid email, Blocked, Error*. The Messages pages then show
  delivered and bounced messages; without it they stay "Sent".
* **SMS (MiM SMS)**: whitelist the hosting **server's IP** (cPanel home → *General Information →
  Shared IP Address*) and your domain in sms.mimsms.com → Utility → Developer, or every SMS is
  rejected. Every registration sends a confirmation SMS (ID + contact address).

* **Wording of the OTP, confirmation and "details changed" emails**: Dashboard → **System emails** (Super Admin).

### Cloudflare Turnstile (optional bot protection)

Turnstile stops bots from using "Send verification code" to send emails, and guards the dashboard
sign-in. Your domain does **not** need to use Cloudflare's DNS.

1. Sign in at dash.cloudflare.com (a free account is enough) → **Turnstile** → **Add widget**.
2. Name it (e.g. WikiScholar), add the hostname of this app (e.g. `registration.wikischolar.bd`), widget
   mode **Managed**, then **Create**.
3. Copy the **Site Key** and **Secret Key** into `.env`:
   `WS_TURNSTILE_SITE_KEY=…` and `WS_TURNSTILE_SECRET_KEY=…`, then **Restart**.
4. Open the form, go to step 3: the check appears above "Send verification code". The sign-in page
   shows it too. To switch it off, empty both values and Restart.

If you sign in from an address Cloudflare isn't set up for, the check fails: add that hostname to the
widget, or empty the keys. Keep the secret key private (never in the repository).

## 8b. Updating an existing install

1. Build a new package (`python scripts/build_cpanel_zip.py`) and upload + extract it over the
   application root. It never contains `.env`, so the server's settings stay.
2. In the Terminal (after the virtualenv command):
   ```sh
   pip install -r requirements.txt     # only needed if requirements.txt changed
   python manage.py migrate
   python manage.py collectstatic --noinput
   python manage.py check_host
   ```
3. Setup Python App → **Restart**. Read `CHANGELOG.md` for what changed and any new `.env` settings.

**Updating to the October 2026 version (2026-10-05):**
* **Back up the database first.** Migration `registration.0006` **drops the date-of-birth column**:
  the stored dates are deleted and cannot be brought back without the backup.
* In `.env`: set `WS_POLICY_URL=https://wikischolar.bd/youth-policy` (an old value there overrides
  the new default) and add `WS_PUBLIC_URL=https://<this app's address>` (e.g.
  `https://registration.wikischolar.bd`) so the logo shows in emails.
* `migrate` also adds the 9 missing upazilas, the city-corporation thanas, the cantonments and an
  "Other area" per district (migration `reference.0004`); no `seed_reference` run is needed.
* `collectstatic` is required (new logo, icons, CSS and JS).

**Then (2026-10-06):** `migrate` (`registration.0008`, a label change only) and `collectstatic`. Optional:
switch on Cloudflare Turnstile (see "Cloudflare Turnstile" above).

**Then (2026-10-12, thanas):** **back up the database first**, then `migrate` and `collectstatic`.
Migrations `reference.0006` / `registration.0009` rename the `upazilas` table to `thanas` (and the
`upazila_id` columns to `thana_id`); `reference.0007` replaces the districts' names and the
"Upazila / Area" list with the government's thana list. It can't be undone except by restoring the
backup.

## 9. Backups

cPanel → **Backup** → download a *PostgreSQL database backup* regularly (or JetBackup if the host
offers it), and test restoring it once. **With an external database (Neon etc.) cPanel backups do
not include it**: use the provider's backups / point-in-time restore, or run `pg_dump` on a schedule. The database holds minors' personal data: keep backups
private.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "Bad Request (400)" | the domain is missing from `DJANGO_ALLOWED_HOSTS` |
| "CSRF verification failed" on sign-in | add `https://your-domain` to `DJANGO_CSRF_TRUSTED_ORIGINS` |
| Page keeps redirecting (http/https loop) | set `DJANGO_BEHIND_PROXY=1` |
| Unstyled pages, or the **old look after an update** (e.g. a huge logo) | run `python manage.py collectstatic --noinput`, then Restart. File names carry a content hash, so browsers then load the new CSS at once (a hard refresh, Ctrl+F5, is only needed if collectstatic was skipped) |
| "Incomplete response" / 500 | `tail -50 stderr.log` in the app root shows the error; `python manage.py check_host` finds most setup problems |
| `pip install` fails building psycopg | ask the host for Python 3.12; wheels exist for it |
| Changes don't appear | click Restart in Setup Python App |
| `activate: No such file or directory`, then `python: command not found` | wrong virtualenv path: copy the exact command from Setup Python App (step 2) |
| `failed to resolve host 'db'` / `'redis'` | `.env` was made from the Docker `.env.example`; use `docs/cpanel.env.example` |
| `PostgreSQL 13 or later is required (found 9.6…)` | host PostgreSQL too old: use an external PostgreSQL (section 0) |
| `relation "admins" does not exist` | run `python manage.py migrate` first |
| Site loads but sign-in gives **500**; log shows `Error -2 connecting to redis:6379` | a leftover `REDIS_URL` (from the Docker `.env.example`) in `.env` or Setup Python App's environment variables: delete it, set `DJANGO_CACHE=db`, run `createcachetable`, Restart |
| Sign-in gives 500; log shows `relation "ws_cache" does not exist` | run `python manage.py createcachetable`, Restart |
| Forgot the dashboard password | `python manage.py changepassword you@example.org` |
| OTP works but **bulk email fails** | open the batch (Messages → batch): the error column / red message shows the provider's reason. `535 Authentication failed` = wrong SMTP login or key; 0 recipients = nobody in the group opted in (untick "Only students who opted in" for essential messages); stuck on "Queued" = keep the batch page open or set up the `send_queued` cron job |
| Emails stay "Sent", never "Delivered" | set up the Brevo webhook (section 8) and `NOTIFY_WEBHOOK_TOKEN`; Gmail/other SMTP give no delivery reports |

## Exams module on cPanel

The Exams pages need `requirements-exams.txt` (numpy, OpenCV, Typst), which some shared hosts
cannot install or run within their memory limit. Without them the site works and the Exams pages
say what is missing. If you do run exams here: set `WS_EXAM_KEY` and `WS_EXAM_SCANS_DIR` in `.env`
(a folder **outside** `public_html`, for example `/home/myacct/exam-scans`), and include that
folder in the backups. The upload package never contains `exam-scans/`.

**Updating an existing install to the Exams version (December 2026):** back up the database, upload
and extract the new package, then `pip install -r requirements.txt -r requirements-exams.txt`,
add the four `WS_EXAM_*` lines to `.env` (see `docs/cpanel.env.example`), `migrate` (adds the nine
`exam_*` tables and the Examiner role), `collectstatic --noinput`, Restart. Done this way on the
test site on 9 December 2026: all three exam packages installed on Python 3.12, an answer sheet PDF
took 0.2 s and one photo 0.7 s.

**Updating to the version with sets (December 2026):** upload and extract the new package, then
`python manage.py migrate` (`exams.0003` and `exams.0004`: new columns, and every question paper
already uploaded gets its set orders), `collectstatic --noinput`, Restart. Existing exams keep one set and their
answer sheets are unchanged. Done this way on the test site on 9 December 2026 (code copy and a
`dumpdata` export first; on the server a 100-question sheet with a set code was made and a
simulated photo of it read with its set).

**Updating to the version with attendance at the door (December 2026):** the same three steps;
`migrate` applies `exams.0005` (a *With guardian* mark on each student of an exam; the set typed in
from the register is dropped). Answer sheets already printed are still read: only the boxes for
handwriting changed on the sheet. Done this way on the test site on 9 December 2026 (code copy and
a `dumpdata` export first; then on the server a 100-question sheet with the boxes was made and a
simulated photo of it read, and attendance, the guardian mark, the phone and email search and the
register were tried on a throw-away exam inside a transaction that was rolled back).

**Updating to the version with the new reader and the automatic photo (10 December 2026):** the
same three steps; `migrate` applies `exams.0006` (the old standard instruction lines stored in a
design are reworded; nothing else changes in the database), and `collectstatic` picks up the new
`exams/corners.js` and `exams/sheet.js`. No new packages. Sheets read before keep their stored
readings: the new reader is used for photos taken from now on. Done this way on the test site on
10 December 2026 (code copy and a `dumpdata` export first; then on the server a 100-question sheet
was made, a simulated photo of a patchy print on bulged paper was read with every row right, and
the four stored photos of the test exam were read again without saving anything: the rows left for
a person at their first reading were 1, 12, 1 and 10, with the new reader 0, 1, 1 and 2).

**Thread limit.** A shared host shows every CPU core of the machine (40 on the test server) but
lets an account start only a few threads. Typst, numpy and OpenCV each start one thread per core by
default and then fail ("Resource temporarily unavailable", "Can't spawn new thread"). The module
therefore limits them itself: Typst to 2 threads (`RAYON_NUM_THREADS`, only if not already set),
the photo reader to 1. Nothing needs to be set in `.env`.
