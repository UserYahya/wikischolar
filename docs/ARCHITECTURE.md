# Architecture

## Shape

One deployable Django process (gunicorn, or Passenger on cPanel) + PostgreSQL + a shared cache
for rate limits (Redis, or the database cache `DJANGO_CACHE=db` where there is no Redis) + one
worker loop (or cron job) for queued messages. Email leaves through SMTP or Brevo's HTTPS API;
SMS through MiM SMS; both are chosen on the dashboard (`email_settings`, `sms_settings`). No SPA: pages are server-rendered, with small vanilla-JS
files for the public form (`static/js/register.js`), the dashboard editor
(`static/js/cascade.js`) and dd/mm/yyyy date fields (`static/js/datefield.js` with the vendored
Air Datepicker). This keeps the MVP easy to host and audit; a React front end can
later consume the same JSON endpoints.

```
                ┌──────────────────────── Django (modular monolith) ────────────────────────┐
 Public form ──▶│ registration ──▶ reference (locations, schools) ──▶ core (ids, audit)    │──▶ PostgreSQL 16
 (English)      │      │                                                                     │     + pg_trgm
                │      └──▶ notifications (OTP, confirmation) ──▶ Email / SMS providers     │
 Dashboard ────▶│ dashboard (UI only) ──▶ services of the modules above                      │──▶ Redis (rate limits)
 (English)      └────────────────────────────────────────────────────────────────────────────┘
```

## Module rules

* Each module owns its tables and migrations. Other modules call its **services**
  (`apps/<module>/services.py`), not its tables. Example: a school merge lives in
  `reference.services.merge_schools`, but moving students is delegated to
  `registration.services.reassign_school`, because registration owns `students`.
* The dashboard has no models. Sidebar items go through `apps.core.registry.register_nav`
  (the dashboard registers the Phase 1 items in its `AppConfig.ready()`); the Exams module
  registers its own two items the same way, without editing dashboard templates. An item's
  `group` puts it in a collapsible sidebar section (`nav_groups_for`); a new group appears by
  itself.
* Every state change goes through a service that writes `audit_logs`; student field changes
  also write `edit_history` rows grouped by a `change_set` UUID.

## Registration flow

1. The page loads districts (with their current region) from `/api/reference/districts/`.
   Picking a district shows its region — read from the DB at that moment.
2. Thanas (with cantonments and "Other thana": `thanas` rows with a `group`) load per district,
   grouped and in order (`reference.services.areas_of`); school typeahead queries `/api/reference/schools/?district=&thana=&q=` (from 3 characters; a shorter `q` returns no schools)
   (trigram similarity over normalised names and aliases across the district; the chosen thana's
   schools get a +0.15 ranking bonus, `SAME_AREA_BONUS`; each result carries its thana). The public form
   is offered **verified schools only**; signed-in staff (`?all=1`) also see pending ones. Pending
   schools are still matched on submit (step 5), so two students typing the same new school share
   one pending row.
3. `send-otp` checks the email for likely domain typos first (the user can confirm and
   continue), then creates an `email_verifications` row holding only an HMAC of the code, and
   emails the code. The verification ID is bound to the browser session.
4. `verify-otp` checks the code (constant-time compare; locks after 5 wrong tries).
5. `submit` revalidates everything server-side, requires a verification that is verified,
   for the same email, within 60 minutes, in this session; then in one transaction:
   resolves the school, allocates the WikiScholar ID, creates the student, marks the
   verification used, and writes the audit entry. After commit, the confirmation email and the
   confirmation SMS (ID + contact address) are sent as two independent callbacks.

### School resolution order
`selected` (ID picked from typeahead, must be in the same district) → `exact` (normalised name)
→ `alias` → `auto` (trigram similarity ≥ `WS_SCHOOL_AUTO_RESOLVE`, default 0.8) → `created`
(`exact`, `alias` and `auto` look only in the chosen thana plus the district's schools
whose thana isn't known yet (`reference.services.school_scope`), and `created` files the new school
in the chosen thana: common names such as "Government Girls High School" repeat across thanas)
(new `pending` school). Normalisation lower-cases, strips punctuation and expands common
abbreviations (`govt` → `government`, `h/s` → `high school`, …). Merged schools always
redirect to their canonical row.

## IDs

`WS-YYYY-NNNNNN` from `id_sequences` (one row per scope + year, incremented with
`INSERT … ON CONFLICT DO UPDATE … RETURNING`, so concurrent registrations never collide
and numbering restarts each year). It is independent of the school-issued SID. Batch codes
use the same mechanism (`EB-`, `SB-`).

## Security

* RBAC: `apps/core/permissions.py` — Viewer (read/filter), Admin (+ edit, archive, export,
  message, merge, reference data, audit), Super Admin (+ admin accounts). Checked on every
  view with `@require_perm`; admins cannot change their own role or deactivate themselves.
* Audit: logins, failed logins, logouts, record **views**, exports, edits, archives,
  merges, region changes, batch creation and resends. `audit_logs` is append-only in the DB.
* Public endpoints: CSRF, rate limits (OTP per email/IP, submit per IP, API per IP, login per
  IP), honeypot field, strict server-side validation, and optional Cloudflare Turnstile
  (`apps/core/turnstile.py`, on when its two keys are set) checked by `send-otp` and the
  dashboard sign-in form before anything else. Passwords: every admin can change their own;
  a Super Admin can set another admin's (both audited, passwords never logged).
* Transport/cookies: HTTPS redirect, HSTS, secure + HttpOnly session cookie (8 h), SameSite,
  `nosniff`, same-origin referrer, dashboard pages `noindex`.
* Webhooks require a shared token (`NOTIFY_WEBHOOK_TOKEN`).
* Not yet: field-level encryption, admin 2FA (see README "Deferred").

## Messaging

A batch snapshots the filter used, the message text and the recipient list
(`notification_logs` rows, one per student). `{name}` and `{wikischolar_id}` placeholders
are filled per recipient. The compose screen requires the admin to confirm the recipient
count; if the count changed since the page loaded, sending is refused. Email batches
default to opted-in students only. Delivery webhooks update per-recipient status;
"Resend failed" creates new rows linked by `resend_of`, preserving the original attempt.

Providers are pluggable classes (`NOTIFY_EMAIL_PROVIDER`, `NOTIFY_SMS_PROVIDER`).

## Advanced search and saved searches

`apps/dashboard/advanced.py` holds a field registry per list (`FIELDS["students"]`,
`FIELDS["schools"]`): key, label, type (text / choice / fk / number / date / bool), ORM path, and the
operators that type allows. A query is JSON (`{"match", "groups": [{"match", "conditions": [{"field",
"op", "value"}]}]}`).
- `parse()` checks every part against the registry, converts values by type, and builds `Q`
  objects; no SQL is ever built from the text. It returns `(Q, problems, cleaned query)`: invalid
  conditions are dropped and reported.
- `normalize()` gives the compact JSON used in URLs and saved filters, and `describe()` the plain
  English text.
- On Students the query is the `adv` filter param (`filters.params_from/apply/snapshot/describe`),
  so export, batches and the message composer follow it.
- Lists with an advanced query run under `advanced.time_limit()` (`SET LOCAL statement_timeout`,
  5 s).
- Saved searches (`apps/dashboard/models.SavedSearch`, views in `views/searches.py`) store the
  cleaned query. `?saved=<id>` loads it, and it is parsed again each time, so a field removed later
  is simply left out.

## Extending in Phase 2

New module = new app under `apps/`, own migrations, FK to `students` with `PROTECT`, its own
services, `register_nav(...)` in `AppConfig.ready()`, and permission codes added to
`permissions.py`.

## System emails (editable wording)

Modules register the emails they send by themselves in `AppConfig.ready()`
(`notifications.services.register_system_email`): a key, a default subject/body with
`{placeholders}`, which placeholders are required, and sample values. Registration registers
`registration.otp`, `registration.confirmation` and `registration.changed` (`apps/registration/emails.py`).
The last is the change notice: the dashboard's student editor calls `registration.services.update_student`,
which returns the changes (field, label, old and new value in words), and, when the admin ticked *Email the
student about this change*, `send_change_notice` after the edit has committed. Sending code
calls `render_system_email(key, values)`, which uses the Super Admin's saved wording from
`email_templates` when customised, else the default, and fills placeholders by plain replacement
(no template language, so the text can't run code). Dashboard → System emails lists every
registered email, validates placeholders, previews with the sample values and can send a test.

**HTML part.** Every email leaves as plain text plus a designed HTML version
(`EmailMultiAlternatives`; the Brevo API backend sends it as `htmlContent`).
`notifications.send_system_email(key, kind, to, values)` builds both:
`render_system_email_html` swaps each placeholder for a token, turns the text into paragraphs
(escaped, links clickable) and puts the values back, using ready-made HTML for the placeholders
named in the email's `html_values` (registration: the OTP code box, the highlighted ID, the
details table, the table of changes). Bulk messages and other emails get the same layout from
`DjangoMailProvider`, which builds the HTML from the text when none is given. Layout:
`apps/notifications/html_email.py` + `templates/notifications/email.html` (tables and inline
styles only, for mail apps); the logo URL comes from `WS_PUBLIC_URL`.

## Bulk messaging flow

1. **Compose** (dashboard): a filter (the same one the student list uses, incl. student batches
   and message history) selects recipients; the admin names the batch. `notifications.create_batch`
   stores the batch and one `queued` log per recipient in one transaction.
2. **Dispatch**: `notifications.dispatch_batch(batch, time_limit=…)` claims each queued log with
   `SELECT … FOR UPDATE SKIP LOCKED`, renders `{name}` / `{wikischolar_id}` by plain replacement,
   sends through the provider (email: `DjangoMailProvider` → SMTP or Brevo API with the Reply-to;
   SMS: MiM SMS) and records sent/failed with the provider's error. It returns how many are still
   queued. Up to `WS_INLINE_DISPATCH_MAX` recipients start in the web request and the batch page
   continues in `WS_INLINE_DISPATCH_SECONDS` chunks; bigger batches are sent by `send_queued`
   (cron). Because each row is claimed once, browser and cron can overlap safely.
3. **Delivery reports**: `/notifications/webhook/<channel>/?token=` updates logs to delivered /
   bounced / failed, matched on `provider_message_id` (generic JSON or Brevo events).
4. **Tracking**: the Messages list, the batch page (status incl. "not delivered", CSV) and the
   Students "Message history" filter (`notifications.student_ids_in_batch`) read the logs.

## Exams module (`apps/exams`)

Offline rounds marked from phone photos of a printed answer sheet. It is a module of this site, not
a separate service: same sign-in, same audit log, same database. What it is for and how a round
runs is in `PROJECT_GUIDE.md` (section 2, *Exams*); the committee's plan and the research behind
the choices are in `EXAM_OMR_PLAN.md`.

```
 Super Admin ─▶ answer-sheet design ─▶ omr/spec.py (geometry) ─▶ omr/render.py (Typst) ─▶ sheet PDF
             ─▶ questions .xlsx ─▶ xlsx.py (checks) ─▶ crypto.seal ─▶ exam_papers ─▶ question paper PDF
 Examiner    ─▶ phone photo ─▶ scan_upload ─▶ services.process_photo
                                   │  saves the photo under exam-scans/<exam>/
                                   └─ run_reader: `python -I omr/read.py` (own process, JSON in and out)
                                        ─▶ exam_scans (every photo) ─▶ exam_sheets (one per paper sheet)
             ─▶ decisions (exam_decisions, append-only) ─▶ submit ─▶ exam_results ─▶ Excel / CSV
```

**Boundaries.** The module depends on `core` (accounts, permissions, audit, trigger helpers),
`reference` (regions) and `registration`, the last only through `registration.services`
(`students_by_wikischolar_id`, `students_by_ids`, and `student_ids_by_contact` for finding a student
at the door by the guardian's whole phone number or email address). It copies a student's basic details onto
`exam_candidates`, so a result list does not change when a registration is edited later. Messages
to an exam's students (`views.message`) are not a second sending system: the page picks the students
(`services.message_recipients`), fills in the exam's own words and calls
`notifications.services.create_batch` and `dispatch_batch`; the batch keeps `{"exam": id, …}` as its
filter, which the batch page shows and `notifications.services.batches_from("exam", id)` lists.
Nothing depends on `exams`. Views are thin: every rule is in `apps/exams/services.py`.

**One geometry, two users.** `omr/spec.py` holds every position on the sheet in millimetres. The PDF
generator draws from `layout()` and the reader measures at the same coordinates, so they cannot
drift apart. The layout a sheet was printed with is found from the version number printed on it as
twelve black cells (start cell, 8 data bits, 3 check bits).

**Sets** (`sets.py`, plain Python). An exam with 2–4 sets prints the same questions in a different
order per set. `Paper.orders` holds four permutations (`orders[s][p]` = uploaded question at place
p of set s), made once by `sets.make_orders` (no question at the same place in two sets) and copied
to every later paper version, so a printed set never changes. The sheet's set bubbles sit left of
the ID block on the line of ID row 8, with their own timing tick on the left edge; a sheet design
without a set code has exactly the old layout. Marking goes through one place:
`sets.to_master(sheet.answers, orders[sheet.set_index])`, then the key. A sheet is marked only when
its set is known: `services.refresh_status` puts it in `needs_set` when the bubble is blank, double,
unclear, outside the exam's sets, different between two photos, or when `sets.better_set` finds
another set that gives far more right answers (`max(5, ceil(2.5 · sqrt(0.375 · answered)))` more:
2.5 standard deviations of the difference two unrelated keys give by chance). Only a person's
decision (`services.decide_set`, kept in `exam_decisions`) clears it; the software never changes a
set. On a sheet with few right answers that last check cannot tell the sets apart, and a clear
bubble stands: nothing else records which set a student had (attendance is taken at the door). `refresh_sheets` runs that check for every sheet when a paper is uploaded, the number of sets
changes, and before results are computed, submitted or made final.

**The reader** (`omr/read.py`) imports only numpy and OpenCV, never Django. Steps: find the four
solid corner squares (a square seen at an angle counts when it is a convex four-sided shape),
straighten the photo to 8 px/mm, check every timing tick beside the rows is where it should be
(otherwise the photo is refused: cut off, folded, blurred, wrong sheet), read the version cells
where the start cell really is (a bowed top edge moves them), then **follow the printed rings**:
paper is never flat, so the bubbles sit up to about 1.7 mm from where the ticks put them. A ring
kernel finds each printed bubble, a smooth surface is fitted through the clear ones (quadratic for
the answers, a plane for the ID block, a median for the set bubbles) and every bubble is measured
where that surface puts it. The same step tells which bubble size the sheet was printed with
(`answer_ds`: 4.4 mm now, 5.0 mm before 10 December 2026), so older prints are measured as before.
Then the darkness of every bubble is measured in the red channel (the bubble outlines are printed
in a light ink that drops out there). Thresholds are set per sheet from that sheet's own empty and
filled bubbles, and each bubble is compared with the **empty bubbles around it** (its row and two
rows either side), so a shadow or a tinted band on the paper does not push an empty bubble over a
sheet-wide line. A second measure counts pen-dark pixels inside the bubble, darker than this
sheet's own print, to catch a tick, a cross or a dot without counting the printed ring and letter.
Each question comes back as one option, blank, several, or **unsure**; an ID digit as a digit or
unsure, and the set (when the sheet has a set code) as one set, blank, several or unsure. Unsure
is never turned into an answer by the software.

**The scan page** (`static/exams/scan.js`, `corners.js`). The page looks at the live camera about
seven times a second on a 360-pixel-wide copy of the frame. `WSCorners.find` looks for the four
corner squares (solid dark blobs of the right size, one per quadrant, right angles, A4 proportions,
no larger solid mark left over), and the page takes the photo by itself when they are all in view,
large enough and still for three looks. That finder only decides *when* to take the photo; the
photo is the full-resolution one and every reading is made on the server, so a wrong find costs a
refused photo, never a wrong result. After a photo the page waits until the sheet is taken away or
another slides into place; a refused photo gets one automatic second try (none for a sheet of
another version). The upload answer carries `reason` for a refusal.

**Deciding without a page load.** The decision buttons of a sheet page post with
`X-Requested-With: fetch` and get JSON back (`static/exams/sheet.js`); without JavaScript the same
form posts and redirects as before.

**Access.** `exams.manage` (Super Admin) sets up; `exams.work` (Examiner, Super Admin) works an exam.
`services.get_event(user, pk)` is the only way a view gets an exam and answers 404 unless the user
manages exams or is on `exam_staff` for it. `require_ended` guards the answer key, scanning and
marking with the server's clock; `require_open` stops changes after submit.

**Stored secrets and files.** Questions and the answer key are Fernet-encrypted in separate columns
(`WS_EXAM_KEY`, or a key derived from `DJANGO_SECRET_KEY`); a wrong key raises, it never returns
nothing. Photos live in `EXAMS["SCANS_DIR"]` (default `exam-scans/`), outside `static/`, named by
exam and a random name, and are served only by `views.sheet_image` after the access check and a
path check. Uploads are size-limited, decoded by OpenCV in the reader process, and stored as
re-encoded JPEG.

**What is deliberately not automated:** choosing between two marks, guessing an unclear ID digit,
breaking a tie, and making results final.
