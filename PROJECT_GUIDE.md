# WikiScholar Registration Platform: Project Guide

> **Read this first.** It explains what the app does, how it is built, how to install it
> anywhere, and the rules any change (by a person or an AI assistant) must respect.
> Deeper references: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md),
> [`docs/DATABASE.md`](docs/DATABASE.md), [`docs/DEPLOY_CPANEL.md`](docs/DEPLOY_CPANEL.md).
> The original product spec and what was built beyond it:
> [`WikiScholar Registration & Database Platform — Complete Roadmap.md`](WikiScholar%20Registration%20%26%20Database%20Platform%20%E2%80%94%20Complete%20Roadmap.md).
> What changed when: [`CHANGELOG.md`](CHANGELOG.md).
> How it was built (summary of the AI chats): [`docs/CHAT_SUMMARY.md`](docs/CHAT_SUMMARY.md).

---

## 1. What it is

**WikiScholar** is Wikimedia Bangladesh's student programme for school students in
**classes 6–10**. This app is its **registration system and central student database**:

* **Public registration form** (English, 4 steps) where a student signs up and receives a
  permanent **WikiScholar ID** such as `WS-2027-000001`.
* **Admin dashboard** where staff search, filter, edit, export and message students, manage
  schools and locations, and review an audit log.
* **Email and SMS messaging** (email OTP, confirmation email + confirmation SMS, bulk email/SMS) through
  providers configured from the dashboard: Brevo (SMTP or HTTPS API) or Google Mail for email,
  MiM SMS for SMS.

It is Phase 1 of a larger platform; later modules (Exams, CRM, Volunteers, Call-centre,
Analytics) will plug into the same app.

---

## 2. Features at a glance

### Public registration form (`/`)
| Step | Collects | Rules |
|---|---|---|
| 1. Student & guardian | **required guardian declaration** (Youth Safety Policy: the guardian fills in the form: "I am the guardian of the student named below and I am filling in this form on their behalf"), name, gender, guardian name, relation (Father / Mother / Other + typed relation). **Date of birth is not collected** (removed in October 2026, column dropped) | "Other" requires the typed relation; the declaration is stored as `filled_by = guardian` + `guardian_declared_at` |
| 2. School details | district → region (automatic) → **thana / upazila** (labelled "Thana / Upazila" · থানা / উপজেলা: the list holds metropolitan thanas in the cities and upazilas elsewhere; the plain group is headed "Thanas & upazilas"; the code and database still call every row a `thana`), school (typeahead), class + **section** (labelled "(if any)": "only if the class has sections"), class roll and/or student ID (labelled "(if any)": many students have none) | the thana must be in the district; class 6–10 only; roll **or** SID required; **class roll is numbers only** (Bangla digits become 0–9, other characters are dropped as you type and refused by the server); section is English text; while typing (from the **3rd letter**; with 1–2 letters a hint asks for more), **only approved (verified) schools** are suggested, from **the whole district** (a student may attend a school in another thana), each with its thana, the student's own thana first; a school picked from the list may be in any thana of the district, but a typed name is matched only within the chosen thana (common names repeat across thanas); a school not in the list is added as *pending* for staff to approve |
| 3. Contact & email | BD mobile number, email + 6-digit OTP | phone `^01[3-9]\d{8}$` (accepts `+880`, spaces, dashes, Bangla digits); instant email typo hint ("Did you mean …@gmail.com?", also for `gmailcom`, `gmail,com`, `email.com`, `mail.com`); addresses that can't be real are refused, not just warned about (`gamil.com`, `gmail.con`, `gmail.compaulbd`, a Gmail name with `_` or `-`, a domain that doesn't exist in DNS); the code is sent **by email only** and the form tells students to check Spam/Junk; if the code email hard- or soft-bounces (address doesn't exist, inbox full), the code screen says so in plain words within about a minute and reopens "Send verification code" (ISP blocks are not shown: the code is resent through the backup); after an **inbox-full** bounce the same address waits before the next code, longer each time (4, 15, then 60 minutes, counted from the bounce report, with a stronger "use a different email address" message from the 2nd), and after **5** such bounces within 24 hours it goes on the bounced list with the reason "Inbox full: …" and the form asks for a different address (all set on Dashboard → Bounced emails, `inbox_full_settings`); **one action at a time**: "Send verification code", then "Verify code", is the solid button, and "Next step" only appears once the email is verified (until then the bar says "Verify your email to continue.", and Enter sends the code); **one email per student**: an address already used by an active student is refused on "Send verification code" ("already registered… use a different email address") and again on submit |
| 4. Consent & submit | **"How did you hear about WikiScholar?"** dropdown (Social media · Google or YouTube ad · Notice on Wikipedia · Teacher or school announcement · Banner / leaflet etc. · Wikipedia volunteers came to our school · Somewhere else), Youth Safety Policy consent (links to `WS_POLICY_URL`, default `https://wikischolar.bd/youth-policy`), **photo permission** (Youth Safety Policy 4.5: "I give permission for my child to be photographed at offline events", unticked by default and not marked optional), optional email updates opt-in | survey answer and consent required; photo permission is stored as `photo_consent` + `photo_consent_at` (DB check keeps them together), shown on the student page ("Photos at offline events"), filterable ("Photos allowed at offline events", advanced search), exported, and editable by admins when a guardian gives or withdraws it later (edit history); the survey answers are counted on the dashboard Overview |

* **Thana: the government's list.** Districts and thanas come from the BANBEIS institution list
  (e-survey 2024; `data/reference_seed.json`, built by `scripts/build_thana_seed.py`): the 64 districts
  in the government's spelling (Barishal, Bogura, Chattogram, Cumilla, Jashore…; three typos in the
  sheet fixed: Brahmanbaria, Cox's Bazar, Chapainawabganj) and their **560 thanas**, which include the
  metropolitan thanas of the cities. On top: the **11 upazilas created after that survey** (Eidgaon,
  Matamuhuri, Bangra…), the **cantonments** (31) and last **"Other thana (not listed)"** (one per
  district) so nobody is blocked; staff then move those students (dashboard Overview warns, *Thana
  type* filter finds them). All are rows of the `thanas` table told apart by `group` (blank = thana,
  `Cantonment`, `Other`), grouped in the dropdown (`<optgroup>`). This replaced the "Upazila / Area"
  list in October 2026 (migration `reference.0007`, from the reviewed `data/thana_mapping.csv`: each
  old row was renamed in place or retired, moving its students and schools to the thana that covers
  it). A hint under the field explains "Other thana" in English and Bangla.
* **English only.** Every free-text value must be English letters, digits and basic punctuation.
  Bangla digits are converted to 0–9 automatically; other scripts are refused, in the browser
  and on the server.
* **District and thana are searchable pickers** (`static/js/picker.js`, `<select data-picker>`).
  * On phones, a full-screen list with a search box on top; on wider screens, a panel under the
    field.
  * Search matches English or Bangla.
  * The `<select>` stays the real field: its value is sent, and choosing fires `change`.
  * The dashboard uses the same picker for district, thana and school fields.
* **Bangla beside the English.** Every label, hint, button, option and message on the public form
  has a smaller Bangla line (`.bn`, own line) or note (`.bn-inline`, buttons and chips) in natural
  Bangla; dropdown options read "English · বাংলা" (districts and thanas use their `name_bn`).
  Labels in `register.html` carry their Bangla in the template. Messages from Python (form and API
  errors) and those built in `register.js` are looked up by their exact English text in
  `apps/registration/bangla.py`, which the page embeds as `#bnMessages`. **Adding a message?** Add
  its Bangla to `bangla.MESSAGES`; `tests/test_form_update_oct2026.py` fails if a server or script
  message has none.
* **Dates are British style, dd/mm/yyyy, everywhere** (the dashboard's "Registered between"
  filter; the form no longer asks for a date). Browsers' own date pickers look
  and behave differently on every phone, so each date is a plain text box (number keypad on
  phones, slashes added while typing, Bangla digits accepted) with a calendar button that opens
  [Air Datepicker](https://github.com/t1m0n/air-datepicker) (MIT, no dependencies, copied into
  `static/vendor/air-datepicker/`, no CDN) as the same centred popup on every device. Mark an input with `data-datefield` (optional `data-min`/`data-max`
  = `today`, `yesterday` or a date; `data-view="years"`) and include `_datefield_assets.html` in the
  page's `{% block head %}`; `static/js/datefield.js` does the rest. On the server,
  `apps.core.utils.parse_date` / `BritishDateField` read dd/mm/yyyy (and still yyyy-mm-dd, so old
  links keep working). CSV exports keep ISO dates (yyyy-mm-dd) for spreadsheets.
  **A date is a day in Dhaka.** Datetimes are stored in UTC (`USE_TZ = True`, `TIME_ZONE =
  "Asia/Dhaka"`), and from 00:00 to 06:00 in Dhaka it is still the day before in UTC. Filter with
  `created_at__date` (Django converts to Dhaka time first). To get a datetime's date or format it,
  use `timezone.localdate(dt)` or `timezone.localtime(dt)`, never `dt.date()` or `dt.strftime(...)`.
* **No data loss on Back or a browser restart.** Answers are kept as a draft in the browser's
  localStorage for 8 hours (no permission prompt), so they survive Back, a reload and the browser being
  closed and reopened, as Facebook's in-app browser often is while the student copies the code from
  their email app. A code that was sent but not yet entered comes back with the time it has left, and
  the server accepts it even if the browser lost its session cookie (only for a code still waiting to be
  entered). The browser/phone Back button moves between steps; finished steps can be clicked to reopen.
  The draft is cleared after a successful registration.
* **No browser autofill.** The form and every field have `autocomplete="off"`, and the inputs carry
  `data-1p-ignore`, `data-lpignore` and `data-form-type="other"` for password managers. The browser
  never fills in a saved name, phone or email, and on a shared phone or tablet it doesn't offer
  earlier students' details. Only the email code keeps `one-time-code`, so a phone can fill it from
  the message that just arrived. `tests/test_registration.py` (`AutofillOffTests`) keeps it that way.
* **Guardian's name first.** Step 1 asks for the guardian's own name before the student's, because about 1 in
  10 guardians typed their own name as the student's when the student's box came first. The two name boxes
  use the tokens `autocomplete="ws-guardian-name"` and `"ws-student-name"`. A student name equal to the
  guardian's name (ignoring case, spaces and punctuation) is refused in `register.js` (`normName`) and in
  `RegistrationForm.clean` (`same_person_name` in `forms.py`); keep the two in step. Step 4 shows the names
  again to check before submitting. Tests: `GuardianNameMixupTests`.
* **Anti-abuse:** honeypot field, rate limits (OTP per email/IP, registrations per IP, logins),
  OTP stored only as an HMAC, 10-minute expiry, lockout after 5 wrong codes, and optionally
  **Cloudflare Turnstile** (`apps/core/turnstile.py`): when `WS_TURNSTILE_SITE_KEY` and
  `WS_TURNSTILE_SECRET_KEY` are set, a Turnstile widget (usually invisible, at most one click) sits
  above "Send verification code" and on the dashboard sign-in, and the server checks its token with
  Cloudflare before sending a code or checking a password. A token works once, so the form resets
  the widget after each code. If Cloudflare can't be reached the check fails and the person tries
  again. Without the keys nothing is shown or checked.
* **Header:** slim white bar with the English WikiScholar logo
  (`static/img/wikischolar-logo-en.png`; the Bangla logo is kept in `docs/brand/`), "A Wikimedia
  Bangladesh programme" (with Bangla) and a **"← Back to wikischolar.bd"** pill button
  (`WS_SITE_URL`; shortened to "← wikischolar.bd" on phones); the success screen has the same link.
* **Success screen**: a check mark and "Registration complete", the WikiScholar ID in a quiet panel
  ("Keep this ID safe"), the note that a confirmation email and an SMS were sent, a highlighted
  **"Check your email regularly"** reminder (exam announcements are sent by email; check Spam/Junk
  too; English + Bangla, printed too), every detail (with "Registered on") and two
  buttons: **Print / Save as PDF** (`window.print()`; a print stylesheet in `public.css` prints only
  the logo and this card, and the page title `WikiScholar registration WS-…` becomes the PDF's file
  name; phones offer "Save as PDF" in their print dialog) and "← Back to wikischolar.bd". No PDF
  library or server work is involved.
* **No machine translation of names**: the district and thana pickers (`static/js/picker.js`: the
  chosen value and the list), the region, the school suggestions, the WikiScholar ID and the success
  summary carry `translate="no"`, so a browser's "Translate page" can't turn a place name into other
  words (a guardian chose Jatrabari and saw a different name). The rest of the page may still be
  translated; it already shows Bangla next to every English label.
* **Confirmation SMS**: besides the confirmation email, the student's mobile number gets one SMS
  (verification stays email-only): "WikiScholar registration successful. Your ID: WS-2027-000001.
  Check your email regularly for exam announcements. Questions? Email info@wikischolar.bd"
  (149 characters; the address is `WS_CONTACT_EMAIL`; an unusually long one is left out rather than
  the ID or the reminder). It must
  stay one 160-character SMS in plain English letters (a Bangla or curly character turns it into a
  70-character Unicode SMS); a test checks this. Text in `registration/services.py`
  (`confirmation_sms_text`); sent through the active SMS settings (MiM SMS) after commit,
  independently of the email, and logged on the student page. A failed SMS never blocks registration.
* **Confirmation email** also asks students to check that address regularly, because exam
  announcements are sent by email (`registration/emails.py`, `EXAM_EMAIL_LINE`, before "Questions?").
  Migration `registration.0010` added the same line to a confirmation customised on System emails
  before this change.
* **Government school list (BANBEIS).** `manage.py import_banbeis_schools FILE.xlsx [--dry-run]`
  loads the government's institution list (e-survey 2024: 19,718 schools). Each school gets its
  **EIIN** (6 digits, unique) and government data: division, institute type, education level,
  management (government / non-government / …), MPO, institute for (co-education / girls / boys),
  geographical position, area status (rural / city corporation / paurashava…), post office and email.
  Thanas resolve through `data/thana_mapping.csv`. A row matches an existing school by EIIN, then
  by name in the same thana (a school without an EIIN keeps its id and students), else it is added
  as a verified "BANBEIS list" school. Removed schools are not brought back, and running it again
  changes nothing. The school page shows the government data, and *Edit government data* changes it
  (`schools.edit`, audited `school.details_updated`). The Schools list shows the EIIN, and its search
  and the typeahead (public form too) find a school by its 6-digit EIIN.
* **School names are in CAPITALS** everywhere: `School.save()` and `SchoolAlias.save()` uppercase
  them, whether a school comes from the public form, *Add school*, a rename, an import or a merge
  (migration `reference.0010` converted the existing ones). Matching ignores case. A student's
  `school_name_as_entered` stays exactly as typed.
* **Approving schools** makes them suggestible: Dashboard → Schools → a pending school → *Mark
  verified* (or bulk-load a verified list with `import_schools CSV --status verified`).
* **Adding and removing schools** (Dashboard → Schools, needs `schools.edit`): *Add school* picks
  district → thana → name; as the name is typed, schools already in that thana (verified and
  pending) are listed, and picking one opens it. On submit the same name or an alias in the
  thana (after normalising, so "Govt" = "Government") is refused, and a name as similar as
  *Review duplicates* would flag (`WS_SCHOOL_DUPLICATE`) needs "It's a different school". A school
  page's *Remove school* archives it (soft delete, reason in the audit log); it is refused while
  active students or merged schools point to it. *Removed* in the status filter lists them with
  *Restore* (refused if the same name was added since).
* **Importing schools from CSV** (Dashboard → Schools → *Import CSV*, needs `schools.edit`):
  *Download template* gives the headings `District,Thana,School name` (older templates'
  `Upazila / Area`, `Upazila` or `Area`, and a lower-case `name` column also work); fill in one school
  per row; rows without a school name are ignored. **Thana is optional**: leave it blank when it isn't
  known, or leave the column out (District and School name are required); see *Schools without a
  thana* below. *District & thana list* (all districts or one) lists
  every thana, cantonment and "Other thana" with its district and group in English and
  Bangla, spelled as the import expects. Upload (≤ 1 MB, ≤ 2000 schools, UTF-8 or Excel CSV,
  district/thana matched in English or Bangla ignoring case) and choose *Verified* or *Pending*.
  A preview shows each row as *will be added*, *similar* (added only if ticked), *already listed*,
  *repeated in the file* or *error* (unknown district, misspelt thana, not English, too long). Nothing is
  saved until *Import N schools*; the rows wait in the session and are checked again then. One
  `school.imported` audit entry records the count and the new school IDs; source is *Bulk import*.
  A wrong import is undone on the server with `manage.py undo_school_import --list`, then
  `undo_school_import ID --dry-run`, then without `--dry-run`. Its schools are removed (restorable) except ones
  students or merges point to.
* **Schools without a thana** (`schools.thana_id` blank, e.g. imported from a list with districts
  only) belong to their **whole district** until an admin sets the thana:
  * Suggestions: offered to students from every thana of the district, shown without a thana label.
  * Typed names: a name typed on the form in any thana of the district matches them, so no pending
    duplicate is created.
  * Duplicate checks: the import, *Add school* and *Review duplicates* compare them with every school
    in the district. A row without a thana repeats any same-name row of that district.
  * Merging: allowed within the district. A kept school without a thana takes the thana of the
    duplicate merged into it.
  * Dashboard: *Thana* shows "Not known", and the thana filter has a *Thana not known*
    option. The school page has *Set thana* (audited as `school.area_set`); it is refused when that
    thana already lists the name, in which case merge the two schools instead.

### Admin dashboard (`/dashboard/`)
* **Sidebar**: the WikiScholar logo, then the tools in **collapsible groups** (*Overview*; *Statistics*;
  *Students*: All students, Archived records; *Schools & places*: Schools, Duplicate schools,
  Regions & districts; *Messaging*: Messages, System emails, Email & SMS settings;
  *Exams*: Exams, Answer sheets; *Administration*: Admins, Audit log). The group holding the current page opens by itself; a
  group the admin can open only one tool of shows as a plain link. Modules choose the group with
  `register_nav(..., group="…")` (`apps/core/registry.py`).
* **Overview**: totals, daily registrations, students per region/district, **how students heard
  about WikiScholar** (survey answers), warnings (e.g. "Emails are not being delivered"), and a
  link to Statistics.
* **Statistics** (`/dashboard/stats/`, `stats.view`): registrations for any **date range** (presets
  from Today to All time, or custom dates) grouped by hour, day, week or month (Auto picks one; a
  single day is shown hour by hour, and Hour is offered for ranges of up to 7 days), with an
  optional **comparison** (previous period, same period last year, or custom dates), narrowed by
  region, district and class. Headline figures with changes; a line chart (compare period dashed);
  breakdowns by gender, class, region, top districts (thanas when one district is picked),
  guardian's relation (and the "other" relations typed in), who filled in the form, photo
  permission, email updates, how they heard, day of the week and hour of the day. Counts only, so
  Organisers can use it; links into the student list (same period and filters) only for roles that
  can open it. Charts are server-drawn SVG (`apps/dashboard/charts.py`); numbers come from
  `apps/dashboard/stats.py`. Days and hours are Bangladesh time (Asia/Dhaka, UTC+6, set explicitly
  in every query); archived students are not counted.
* **Students**: filters (region, district, thana, **thana type** (thana, cantonment, "Other
  thana"), school, class, gender, date range, opt-in, text search, sort), **split into batches** of N students (view / CSV / message each batch),
  CSV export (Excel-friendly), student detail with full edit history, edit, archive/restore.
* **Telling the student about an edit**: the edit page has **Email the student about this change**
  (unticked by default) just above *Save changes*. When ticked and something changed, the student gets
  the *Registration details changed* system email: each change as "Class: Class 9 (was: Class 8)",
  with names rather than IDs (a table in the HTML email), then all their details as they are now.
  * **Address:** the email address as saved, so a corrected address gets it and the old one does not
    (an old address may be a typo that belongs to someone else).
  * **Not included:** the *Reason for change*, which is for staff only.
  * **Nothing changed:** no email.
  * **Records:** it shows as a *Change notice* under the student's messages, and is audited as
    `student.notified` (fields, address, status).
  * **If sending fails:** the edit is still saved, and the dashboard says the email was not sent and
    why.
  * Code: `registration.services.update_student` returns the changes and `send_change_notice` sends
    them.
* **Advanced search** (Students and Schools lists, above the results): a query builder.
  * **Conditions:** field → operator → value. Text fields take is / contains / starts with / is
    empty; lists take is any of / is none of; numbers and dates take = / < / > / between; yes/no
    fields take yes or no.
  * **Groups:** each group matches ALL or ANY of its conditions, and the groups are combined with
    ALL or ANY.
  * **Student fields:** student, guardian and contact details (including **Guardian relation (typed,
    when “Other”)**, e.g. "is husband"), place, registration date, the school and the school's
    government data (EIIN, management, MPO, …).
  * **School fields:** name and alias, status, source, number of students, date added, place,
    division, the government data, post office and email.
  * **It combines with everything else:** the other filters still apply. On Students the query is
    the `adv` filter param, so Export CSV, batches, *Message this group* and a batch's saved filter
    follow it.
  * **Export CSV:** both lists download exactly what they show, across all pages, including an
    advanced or saved search. On Schools this is `views/reference._filtered_schools`, shared by the
    list and `school_export`; it includes the government data and student counts, and is audited as
    `schools.exported`. The Students export includes the school's EIIN and government data.
  * **Safe to run:** `apps/dashboard/advanced.py` allows registered fields and operators only, and
    no SQL is built from text. Limits: 10 groups, 20 conditions, 200-character text. An invalid
    condition is left out and shown as a notice, never run. A search stops after 5 s
    (`statement_timeout`). Each search is described in plain English above the results.
* **Registration window** (Students group; Super Admin edits, Viewers and Admins see it): when the
  public form is open. Opening and closing date and time (Bangladesh time, either may be empty), an
  *Open or closed* switch (*Follow the times* / *Open now* / *Closed now*), the grace time (default 15
  minutes), from how many days before the close the form shows "Registration closes on …" (default 3),
  and the two messages shown when it is closed, written in a rich-text editor (`static/js/richtext.js`;
  cleaned by `apps/core/richtext.py` with `nh3`; `{opens}` and `{closes}` are filled in; empty = the
  default bilingual message in `registration/window_defaults.py`). Saved in `registration_window` (one
  row, cached 30 s); every change is audited (`registration.window_changed`).
  * **The server decides** (`registration.services.form_access`): the page and every API step
    (check, send code, verify, submit) answer *open*, *test*, *invite*, *grace*, *before* or *after*.
    Outside the window the page is `registration/closed.html` (noindex) and the APIs return 403
    `not_open_yet` / `registration_closed` with the message.
  * **Grace time**: opening the form while it is open stores `ws_form_started` in the session; such a
    browser may finish until the close + grace minutes (a countdown bar shows). *Closed now* counts from
    the moment it was switched (`override_closed_at`).
  * **Test mode** (`registration.test`: Admin, Super Admin): *Open the form in test mode* sets
    `ws_test_until` in the admin's session for 2 hours. Test registrations have `is_test = true`, a
    `TEST-<year>-NNNNNN` ID (own counter, so no `WS-` number is used up), `[TEST]` email subjects and no
    SMS; `Student.objects` leaves them out, so they never count anywhere (`all_objects` includes them).
    *Test registrations* lists them; *Delete all test registrations* (`students.delete`) removes them
    and their emails and edit history for good (audited `registration.test_registrations_deleted`).
  * **Late-registration links** (Super Admin): `registration_invites` rows with a note, expiry and
    number of uses; `/?invite=<token>` keeps the token in the session and opens the form while closed.
    The student records the link (`students.invite_id`). Revocable; audited.
  * The Overview shows the state; Students has *Registered after the close (grace time or invite link)*
    (`?late=1`).
* **Saved searches** (shared): *Save as new search* (name + optional note) stores the current
  conditions (`saved_searches`). Every admin who can see that list sees them in the *Saved searches*
  dropdown and on **Students → Saved searches**, and opening one (`?saved=<id>`) runs its latest
  version. Only the admin who saved it, or a Super Admin, can *Update* it with the current conditions
  or *Delete* it (archived). Audited as `search.saved`, `search.updated` and `search.deleted`. A
  condition whose field no longer exists is left out with a notice.
* **Messages**: compose bulk email/SMS to a filtered group or a batch. Every send is a **named
  batch** (name required, English) with `{name}` and `{wikischolar_id}` placeholders.
  * **Messages list**: search by batch name / code / subject, filter by channel or "only batches
    with undelivered messages"; per batch: recipients, delivered, not delivered, queued.
  * **Batch page**: recipients filtered by status, including **Not delivered** (failed or
    bounced), search by name / WS ID / address, **Download CSV** (filtered, audited),
    **Resend not delivered**, **Show these students**.
  * **Sending**: up to `WS_INLINE_DISPATCH_MAX` (300) recipients start from the browser in chunks
    of `WS_INLINE_DISPATCH_SECONDS` (20 s); the batch page keeps sending automatically until done
    ("Send the remaining N now" also works by hand). Bigger batches go to the `send_queued` cron
    job. Each message is claimed once, so browser and cron can run together without duplicates.
  * **Students → Message history** filter: students who *received* a batch, who *were not sent it
    yet* (e.g. registered later), or who *did not get it* (failed/bounced). Combine with "Message
    this group" to reach only the ones a batch missed.
* **Schools**: verify pending schools, rename (old name kept as an alias), aliases, duplicate
  finder and merge.
* **Regions & districts**: the district → region mapping is data, editable here; a student's
  region is always derived from their district, so a reassignment moves everyone instantly. A
  district's page lists its thanas with their group; *Add* takes an optional group
  (Cantonment, Other, or a custom group already in use).
* **Audit log**: every view of a student record, edit, export, message, login and setting change.
* **Admins** (Super Admin): create admins, change roles, deactivate, and **set a new password**
  for an admin who forgot theirs (signs them out everywhere; audited as `admin.password_reset`,
  the password itself is never logged).
* **Change password** (every admin, link under their name in the sidebar,
  `/dashboard/account/password/`): current password plus the new one twice, checked by the
  password rules (12+ characters, not common, not all digits, not like the name or email). Other
  sessions of that account are signed out; audited as `admin.password_changed`.
* **System emails** (Super Admin): edit the subject and text of the **OTP email**, the
  **registration confirmation** and the **registration details changed** notice, with placeholders
  (`{code}`, `{student_name}`, `{wikischolar_id}`, `{details}`, `{changes}`, …); refuses text without
  required placeholders (`{code}`, `{wikischolar_id}`, `{changes}`) or
  with unknown ones; live preview with sample data (the designed HTML email, plain text below);
  *Send test to me*; *Reset to default* (nothing deleted). Changes are audited. Any language is
  allowed in this text.
* **HTML emails**: every email (OTP, confirmation, bulk messages, test emails) is sent as a
  designed HTML email (logo, white card, footer with a "Visit WikiScholar" link and the contact address) **plus**
  the plain text for mail apps without HTML. Admins still write plain text; links and email
  addresses become clickable (a web link reads "Open link" rather than its address, because Brevo rewrites links to its tracking URL; the verification code email has no links or web addresses at all: no logo image (the header shows the text wordmark), and its wording can't be saved with a web address in it; its subject carries the code ("Your WikiScholar verification code is {code}") and it opens with "Use this code to complete your WikiScholar registration for {email}."). System emails show some placeholders richly: `{code}` in a large
  box, `{wikischolar_id}` highlighted, `{details}` as a table (`html_values` on `SystemEmail`;
  layout in `apps/notifications/html_email.py` and `templates/notifications/email.html`). The logo
  is loaded from `WS_PUBLIC_URL`.
* **Students** also shows and filters **who filled in the form** (student / guardian), and exports it.
* **Email & SMS settings** (Super Admin): email provider (Brevo SMTP relay, Brevo HTTPS API for
  hosts that block SMTP, Postmark HTTPS API, Google Mail/Workspace, other SMTP, console), From name/address,
  **Reply-to** (pre-filled with `info@wikischolar.bd`; every email, including OTP, confirmation and
  bulk, carries it; blank falls back to `WS_REPLY_TO`); MiM SMS credentials. Secrets stored
  encrypted. Test email, test SMS, MiM SMS balance.
* **SMS balance warning** (`apps/notifications/sms_balance.py`; same page, SMS section): the worker
  (`send_queued`) reads the MiM SMS balance every 30 minutes and keeps it in the cache. The card shows the
  amount, the expiry date, and "about N SMS left (≈ X days)", where cost per SMS is the drop in balance
  divided by the SMS sent between two readings.
  * **Levels:** *low* (below `sms_settings.balance_alert_below`, default ৳1,000), *empty* (an SMS failed with
    "MiM SMS 216: Insufficient Balance": noticed at once, ends with the next successful SMS) and
    *expiring* (within 14 days).
  * **Warnings:** each level shows on the Overview and emails every Super Admin (kind `alert`), at most once
    per level every 6 hours (`balance_alert_email` turns the email off). Changes are audited
    (`settings.sms_alert_changed`).
  * **Missed confirmations:** the Overview counts students whose confirmation SMS failed for lack of balance
    and haven't had an SMS since. *Resend them* (`messages.send`) sends their confirmation SMS again to their
    current phone, with `resend_of` set. It runs for up to 60 seconds per click and stops at the first
    failure; audited as `messages.confirmation_sms_resent`.
* **Backup email service** (same page, section *Backup email service*): a second saved service
  (`email_settings` row 2; never the console) that takes over when the main one fails to send.
  * **When:** any error from the main service: an SMTP refusal such as Google's `550` (sending
    limit) or `421` (try again later), a refused login, a timeout, or settings that can't be used.
  * **What happens:** the same email is sent again through the backup at once, from the backup's own
    From address and with the main service's Reply-to. The log row says `django-mail-backup`.
  * **Rest:** after a failure the main service rests for `WS_EMAIL_FAILOVER_REST_MINUTES` (10):
    emails go straight to the backup, then the main service is tried again by itself; one success
    ends the incident. While resting, the main service is still the last resort if the backup fails.
    An address the server refuses (`5.1.x`, 501, 553) is retried but does not start a rest.
  * **Which emails:** verification codes, registration confirmations and change notices always.
    Bulk messages only when *Also use it for bulk messages* is ticked (off by default, so a blocked
    batch can't use up the backup's daily limit that registration needs).
  * **Blocked after sending:** Gmail sometimes refuses mail from the main service (Postmark) as
    "suspicious" (an ISP block) after Postmark accepted it, so the failover never saw a failure. When
    Postmark's webhook reports such a block for a verification code (`Blocked:` on the log), the worker
    (`send_queued`, every minute) sends a **new code for the same verification** through the backup
    only (`retry_blocked_codes`): within 15 minutes of the block, once, only if it is still the
    address's newest code and has more than 2 minutes left. The open form keeps working, and the main
    service is not rested for it.
  * **Cooldown after repeated blocks:** when one receiving provider (Gmail, Yahoo, Outlook / Hotmail,
    or any other domain) blocks 5 emails of the main service within 10 minutes, emails to that
    provider go only through the backup for 30 minutes; other providers keep the main service. When 2
    providers are cooling down at once, or 8 blocks from any providers arrive within 10 minutes, every
    email skips the main service. Afterwards the main service is used again; only blocks of emails
    created after a cooldown ended count, so late reports never extend or restart one. If the backup
    fails during a cooldown the main service is still tried and the page shows "Both services are
    failing". All numbers are set in *Cooldown after repeated blocks* (`email_cooldown_settings`), with
    *End now* per cooldown; nothing happens without a backup. Code: `failover.note_block` (called from
    the webhook), `failover.cooling_for` (used when sending).
  * **Visibility:** a notice on this page and on the Overview while the main service is failing
    (its last answer, when it is tried again, *Try the main service again now*); saving the main
    settings also ends the rest. Each service has its own *Send test* button; tests never fail over.
  * **Code:** `apps/notifications/providers/email.py` (the retry), `apps/notifications/failover.py`
    (the rest, kept in the cache; a cache outage means "try the main service first").

### Exams (`/dashboard/exams/`)
The offline rounds: one printed answer sheet for the whole year, a question paper made from an Excel
file, and results made from **phone photos** of the answer sheets. It is the `apps/exams` module of
this site (no separate site or sign-in). The committee's plan and the research behind it are in
[`docs/EXAM_OMR_PLAN.md`](docs/EXAM_OMR_PLAN.md); what is built is described here.

* **Order of work.** Answer sheet (OMR) first, then the exam with its questions, then students and
  examiners. The pages follow it: an answer-sheet page has *New exam with this sheet*; saving a new
  exam opens its *Question paper* tab; the tabs and the overview's "What to do, in order" list run
  answer sheet → questions → students → examiners. Nothing is locked to that order: questions can be
  uploaded and printed before any student or examiner is added.
* **Who.** A **Super Admin** sets everything up and can open every exam. An **Examiner** (a role of
  its own, created on Dashboard → Admins) sees only the *Exams* menu and only the exams they were
  assigned to; any other exam answers 404, any other dashboard page 403. One examiner per exam is
  the **lead** and is the only one who can submit it.
* **Answer sheet** (Exams → Answer sheets, Super Admin). One design for the year: title, line under
  the title, number of questions (5–100; up to 60 prints 20 rows per column, more prints 25),
  option letters (ক খ গ ঘ with Bangla numerals, or A B C D), bubble colour (rose, marigold or grey:
  light "drop-out" inks the reader ignores), instructions, footer, logo, and a **set code** (none,
  or bubbles for 2, 3 or 4 sets: a small box left of the ID bubbles where the student writes the set
  of their question paper and fills its bubble; nothing else on the sheet moves). The page shows a live
  preview and gives a **print-ready A4 PDF**. Students write name, school, class, roll / student ID
  (রোল / স্টুডেন্ট আইডি) and date
  by hand, **each in its own box** with the label inside the top edge (the two signatures too), so
  nobody has to guess where to write; `WS-2027-` is printed and they write the six digits of their ID
  in six boxes and fill them as bubbles. **Everything a student reads is black**: labels, instructions,
  notes and footer (the light ink is kept for the boxes, the bubbles and their letters), and the logo
  is one solid black (`omr/logo-black.png`), so nothing prints grey. The instructions speak
  impersonally ("…ভরাট করতে হবে", "…করা যাবে না"), never "তুমি করো". Answer bubbles are **4.4 mm**
  across (5.0 mm until 10 December 2026) at the same places, so they fill faster; the reader finds
  out which size a sheet was printed with, and sheets printed before still read. *Test a photo* reads a
  photo of a filled test print and shows what was read. *Lock* the version before the bulk print:
  a locked design can't be changed (copy it to make the next version; each version has its own
  number printed on the sheet as black cells, so an old sheet is never read with the wrong layout).
* **Who can be on an exam's list.** Registered students only. Archived records and **test
  registrations** (made in the form's test mode, `TEST-…` IDs) are not found by ID, by name or by a
  guardian's phone or email: a test registration can be deleted for good, and an exam's list must
  never point at a student who can vanish.
* **An exam** has a name, region (or national), venue, start and end time (Bangladesh time), the
  **number of questions** (5–100), the **number of sets** (1–4), the answer sheet and the marks for
  a correct answer and taken away for a wrong one (0 = no negative marking). The answer sheet can be
  left at *Make a fitting answer sheet for me*: the exam then gets a sheet for exactly that number of
  questions and sets (a sheet with those numbers is reused if there is one, otherwise one is made in
  the look of the default sheet; the page says which). A sheet chosen by hand must have room for the
  questions and set bubbles for the sets; the form says what is wrong otherwise. Once sheets are
  scanned, the sheet and the number of questions are fixed, an exam without sets stays without, and
  an exam with sets keeps at least two.
* **Students.** Paste WikiScholar IDs (a column from Excel works; `789` means this year's
  `WS-2027-000789`). Only registered students can be added; name, class, section, roll, SID, school,
  district and region are **copied from registration** at that moment (*Refresh details from
  registration* copies them again).
* **Attendance** is taken on the Attendance page **at the door of the hall** (on a phone it shows one
  block per student with large buttons): *Present* / *Absent*, and *With guardian* for a student who
  is present (marking the student absent, or taking the mark off, takes the guardian off too). The
  page keeps **who pressed it and when**: shown beside the student, and every change is in the Audit
  log (`exam.attendance.marked`, `exam.attendance.guardian`). Pressing Present for a student who is
  already present changes nothing, so the first click keeps its time and name when several people
  mark at the door; the page asks the server again every 20 seconds and shows the others' marks. A
  small count on top shows present of the total, came with a guardian, absent and not marked yet. A
  student who **forgot the WikiScholar ID** is found by name, or by the guardian's phone number or
  email address from registration: only a whole number or address matches, it is sent as a POST
  (never in a URL), and the page never shows a phone number or an address. The **attendance
  register** (PDF: ID, name, class, school, signature) is for signing in the exam room. Neither the
  page nor the register carries the set.
* **Messages** (tab on each exam, Super Admin). One email or SMS to a group of the exam's students:
  everyone on the list, marked present, marked absent, attendance not marked, everyone with a result,
  or the top N by rank (ties included; the last two exist after the exam is submitted, and the page
  warns while results are not final). It is sent as a **normal named batch** of the Messages module:
  same providers, chunked sending and the `send_queued` job for large groups, delivery status,
  *Send remaining*, *Resend failed*, recipients CSV, and the Students "Message history" filter.
  `{name}` and `{wikischolar_id}` are filled in per student; `{exam}`, `{venue}`, `{date}` and
  `{time}` from the exam. Addresses and numbers are read from registration when sending (archived
  students get nothing). "Only students who opted in" starts unticked, because an exam notice is
  about an activity the student signed up for. The tab lists what was sent from this exam.
* **Question paper.** Upload one `.xlsx`: headings *Question, A, B, C, D, Answer* (Bangla headings
  and ক/খ/গ/ঘ answers also work; a template is offered). The file is checked (count, empty cells,
  answers outside A–D, formulas, Bijoy-encoded Bangla) and a **black-and-white question paper PDF**
  with no answers is made from it. Questions and answer key are stored **encrypted**, each upload
  is a new version (old versions are kept), and every download is audited.
* **Sets** (2–4, chosen on the exam form). Every set has the same questions and the same options;
  only the **order of the questions** differs. Options are never shuffled, so a question's correct
  letter is the same in every set. The orders are made once, when the first question file is
  uploaded (no question sits at the same number in two sets), stored with the paper, and **carried
  over unchanged** to every later version of the file, so a corrected file never moves a question.
  Sets are named with the sheet's option letters (ক খ গ ঘ or A B C D). The Question paper tab gives
  **one PDF per set**: the set is printed in a box at the top and, with the paper's version, at the
  foot of every page ("সেট ক · v1"), and the first instruction tells the student to write that set on
  the answer sheet and fill its bubble. The upload warns about a question that points at
  another one ("উপরের প্রশ্ন…", "the passage above"), because its neighbour is somewhere else in the
  other sets. With one set the paper is printed in the order of the file, as before.
* **Marking with sets, and what stops a mistake.** A sheet's answers are stored as marked (numbered
  as on the sheet) and are put back into the order of the uploaded file through *that sheet's set*
  before they meet the key; the result keeps the set. The set is read like an answer and **never
  guessed**: no bubble, two bubbles, an unclear mark, a set this exam does not have, or two photos of
  one sheet that disagree all put the sheet under **Choose the set**, and it is not marked until a
  person chooses (the page shows the set box cut from the photo; the question paper the student
  handed in settles it). A clear bubble is also **checked against the
  answers**: when another set gives far more correct answers than the marked one (12 more for 60
  answered questions, 16 for 100, never fewer than 5), the sheet waits for a person. That catches a
  student who filled the wrong bubble; nothing is ever changed on the strength of it. It cannot catch
  a wrong bubble on a weak sheet that scores near chance in every set: there the clear bubble
  stands. So the invigilator should look at the set box against the student's question paper when
  collecting each sheet. (The set is not recorded anywhere else: attendance is taken at the door,
  before anyone has a paper, and the register has no Set column.) A person's choice is kept
  in the decisions history and noted in the results ("set chosen by a person"); only a Super Admin,
  with a reason, can change a set that is already settled. Submitting and making the results final
  check every sheet again and refuse while one is waiting. *Answer key and question statistics* lists
  the **key of each set** for checking a sheet by hand; the statistics are per question as uploaded,
  over all sets. An exam without sets ignores the set box.
* **The answer key is hidden until the exam's end time** by the server's clock: before it, no page
  shows it and no sheet can be scanned (so nothing can be marked early). After it, a Super Admin can
  open *Answer key and question statistics* (each opening is audited).
* **Scanning** (examiners, after the end time, on a phone). *Start the camera* opens the camera in
  the page (needs HTTPS or localhost); *Use the phone's camera app* works everywhere. **The photo is
  taken by itself:** hold the phone over a sheet, the four marks on the picture turn green as the
  page finds the sheet's black corner squares, a line on the picture says what is missing (*Show the
  whole sheet*, *Move closer*, *Hold the phone flat*, *Hold still…*), and when all four squares are
  in view and the phone is still the photo is taken with a click. The page then says *Done. Put the
  next sheet under the camera* and waits for the next sheet, so a pile is scanned without touching
  the screen. *Take photo* still works at any time, and *Automatic: on / off* switches the automatic
  photo off (the choice is remembered on that phone). **Slow or no internet in the hall:** each
  photo is sent at 1600 px on its long side, JPEG 0.80 (about 200–300 KB; `WS_EXAM_UPLOAD_MAX_SIDE`,
  `WS_EXAM_UPLOAD_QUALITY`), and is kept on the phone (IndexedDB) until the server has answered. A
  photo that does not get through is tried again after 5, 10, 30, then every 60 seconds, sending pauses
  while the phone is offline, and a bar says how many photos are waiting. Scanning can go on meanwhile;
  a reload, a crash or a locked screen loses nothing (the page sends what is waiting when it is opened
  again, also after signing in again). A photo sent twice is recognised and not counted twice. One sheet per
  photo; each photo is uploaded and read in about a second with a sound and a line on screen:
  **Ready**, **Marks need a person**, **ID needs a person**, **Set needs a person**, *already scanned*, or *photo refused,
  take it again* (blurred, cut off, wrong sheet version; a refused automatic photo is tried once
  more by itself, and if that is refused too the picture says in red that this sheet was not read
  until it is lifted or *Take photo* is tapped). The reader never guesses: a faint,
  half-erased or double mark is left for a person. What it no longer sends to a person: an empty or
  cleanly filled bubble on paper that is not flat, under uneven light, or on a print with a tinted
  band (see *First real photos* below).
* **Deciding** (Sheets). For each waiting sheet the examiner sees the handwritten name block and the
  ID block cut from the photo, chooses the student (type the ID digits or the name; only students on
  this exam's list), and for each doubtful question sees that row and presses ক / খ / গ / ঘ / Blank /
  Several. **A button saves without loading the page again**: the row folds away with the choice
  shown, the count, the answers table and the history update, the next row gets the focus, and after
  the last one the page moves to the next waiting sheet. Examiners can decide **only what the reader flagged**; a Super Admin can change any
  answer or the student, with a written reason. A sheet can be *set aside* (with a reason) and
  restored. Every decision is kept forever with who and when.
* **The same sheet twice** is recognised (same ID, same marks) and not counted twice; a second,
  different sheet for the same student is held as a conflict for a person.
* **Submit** (lead examiner): the page lists what is still open (sheets waiting, students without
  a sheet who are not marked absent) and asks for the **number of paper sheets counted by hand**;
  a note is required when the numbers don't match. Submitting marks every sheet and closes scanning.
* **Results.** Rank, WikiScholar ID, name, class, section, roll, SID, school, district, region,
  the set (exams with sets only), correct / wrong / blank, marks and a notes column (ID chosen by a
  person, set chosen by a person, marks decided by a person, changed by a Super Admin). Equal marks **share a rank**; the tie-break is the committee's
  decision and is not automated. Download as **Excel or CSV** (audited); the Super Admin's Excel can
  also include guardian phone and email. Results are **provisional** until a Super Admin presses
  *Make the results final*; a Super Admin can *Reopen* an exam with a reason.
* **What protects it:** exam-scoped access, the time lock, encryption of questions and key, no
  deleting of exams, papers, scans or sheets (database triggers), an append-only decisions table,
  photos kept in a private folder (`exam-scans/`, never under `static/`) and shown only through a
  signed-in, exam-scoped page, a separate short-lived process for reading each photo, and an audit
  entry for every sensitive action (`exam.*` in the Audit log).
* **Needs** the packages in `requirements-exams.txt` (numpy, OpenCV, Typst). Without them the rest
  of the site works and the Exams pages say what is missing.
* **First real photos (10 December 2026).** Four photographed sheets of a test print (100 questions,
  5.0 mm bubbles) sent many rows to a person that needed nobody: empty bubbles, and cleanly filled
  ones. The causes were measured on those photos and the reader was changed (ring following, local
  baseline, a pen-stroke measure that ignores the printed ring and letter, version cells on a bowed
  edge, corner squares at an angle; `docs/ARCHITECTURE.md`). On the same four photos the rows left
  for a person went from 24 at their first reading on the test site (43 when the stored images are
  read again with the old reader, which then also lost the ID or the set on three) to 4, all really
  doubtful (one crossed-out bubble seen on two photos of the same sheet, another crossed-out bubble
  and a half-filled one), with the ID and the set read on all four. Four photos are a start, not a trial.
* **Still to do before the first round:** print the sheet as it is now (4.4 mm bubbles, black text)
  on the real printer **in colour** (decided 10 December: the light rose ink stays), fill 20–30 with
  the pens students will use, photograph them with the examiners' phones through the Scan page and
  check every read. The automatic photo was tested with a simulated camera only, not yet on a phone.

### Roles
| Role | Can |
|---|---|
| **Examiner** (assigned exams only) | the Exams pages of the exams a Super Admin assigned them to: attendance, scanning, deciding flagged marks, results of that exam; the lead examiner also submits (`exams.work`). No student list, schools, messages, statistics or settings; never the question paper or the answer key |
| **Organiser** (statistics only) | the Overview and Statistics pages only: totals, registrations over time, breakdowns by region, district, gender, class, guardian and consent (`stats.view`). No student records, names, contact details, schools, messages or settings; the Overview hides links and to-do notices for them, and every other page answers 403 |
| **Viewer** | + read and filter students, schools, locations, messages |
| **Admin** | + edit/archive/export students, edit schools & locations, merge schools, send messages, read audit log, test the form in test mode |
| **Super Admin** | + manage admins, email & SMS settings, system email wording, the registration window and late-registration links; set up exams, answer sheets, question papers and examiners, see the answer key after the exam, change a read answer with a reason, make results final or reopen an exam (`exams.manage`) |

---

## 3. Technology

| Layer | Choice |
|---|---|
| Language / framework | Python 3.12, **Django 5.1** |
| Database | **PostgreSQL 13+** (16 recommended) with the **`pg_trgm`** extension. PostgreSQL only: integrity rules are DB triggers and constraints |
| Front end | Server-rendered Django templates + small vanilla JS (`static/js/register.js`, `static/js/cascade.js`, `static/js/datefield.js`); one vendored library, Air Datepicker (`static/vendor/`); no build step |
| Static files | WhiteNoise with content-hashed names (`apps/core/storage.py`), so browsers load new CSS/JS right after an update; **run `collectstatic` after every upload** (if forgotten, pages still work, but may look old) |
| Cache / rate limits | Redis if `REDIS_URL` is set; else database cache (`DJANGO_CACHE=db`); else in-process memory (single process only) |
| Encryption of stored secrets | `cryptography` (Fernet) |
| App server | gunicorn (Docker/VPS) or Phusion Passenger (cPanel, via `passenger_wsgi.py`) |
| Email | Django email: SMTP (Brevo relay, Gmail, any SMTP) or the Brevo / Postmark HTTPS APIs (`apps/notifications/backends.py`, port 443) |
| SMS | MiM SMS API v2 (`/V2/SMS`, transactional) |

Python dependencies (`requirements.txt`): Django, psycopg[binary], gunicorn, whitenoise,
cryptography, redis (optional). The Exams module adds `requirements-exams.txt`: numpy,
opencv-python-headless (reads the photos) and typst (typesets the answer sheet, question paper and
register PDFs; Hind Siliguri fonts, OFL, are bundled in `apps/exams/omr/fonts/`). The Docker image
installs both files; on cPanel install the second one only if the host can (the site runs without it).

---

## 4. Architecture: a modular monolith

One deployable Django project. **Each feature is its own Django app ("module") that owns its
tables and migrations.** Modules talk to each other through each other's `services.py`
functions, not by writing to another module's tables.

| Module | Folder | Owns (tables) | Responsibility |
|---|---|---|---|
| Core | `apps/core` | `admins`, `audit_logs`, `id_sequences` | admin accounts, roles & permissions (`permissions.py`), audit (`audit.py`), ID generator (`ids.py`), soft-delete base model, DB trigger helpers (`sql.py`), shared utils (`utils.py`: English-only rule, digit conversion), encryption (`crypto.py`), nav registry (`registry.py`) |
| Reference data | `apps/reference` | `regions`, `districts`, `thanas`, `schools`, `school_aliases` | locations, school matching (trigram), merge, public lookup API |
| Registration | `apps/registration` | `students`, `email_verifications`, `edit_history` | public form, OTP, registering and editing students |
| Notifications | `apps/notifications` | `email_batches`, `sms_batches`, `notification_logs`, `email_settings`, `sms_settings`, `email_templates` | providers (email/SMS), transactional + bulk sending, delivery webhooks, credentials, **system email registry** (editable wording) |
| Dashboard | `apps/dashboard` | *(none)* | staff UI only, built on the other modules' services |
| Exams | `apps/exams` | `exam_sheet_designs`, `exam_events`, `exam_staff`, `exam_candidates`, `exam_papers`, `exam_scans`, `exam_sheets`, `exam_decisions`, `exam_results` | offline rounds: answer-sheet design and PDF (`omr/spec.py`, `omr/render.py`), question paper from Excel (`xlsx.py`), encrypted papers and keys (`crypto.py`), reading phone photos (`omr/read.py`), decisions, marking, results. Its own pages under `/dashboard/exams/`, templates and static files inside the app |

Dependency direction: `dashboard → registration → reference → core`, and
`registration → notifications → core`; `exams → registration, notifications, reference, core` (it
reads students only through `registration.services` (the lists for an exam, and
`student_ids_by_contact` for the attendance search) and keeps its own copy of the details on
`exam_candidates`; it sends messages only through `notifications.services.create_batch` /
`dispatch_batch`). No module depends on `exams`. **Core depends on no feature module.**

### Rules that keep modules from breaking each other
1. A new feature goes in the module that owns the data, or in a **new app** under `apps/`.
2. Cross-module work goes through `services.py` (example: a school merge lives in
   `reference.services`, but moving the students is delegated to
   `registration.services.reassign_school`).
3. Dashboard menu items are registered with `apps.core.registry.register_nav(...)` (optionally with a
   `group=` name, shown as a collapsible sidebar section) in the
   module's `AppConfig.ready()`; permissions are codes in `apps/core/permissions.py`.
4. Every state change writes `audit_logs` (via `apps.core.audit.record`); student field changes
   also write `edit_history`.
5. Each app keeps its own migrations; never edit an applied migration, add a new one.
6. Shared rules (like English-only text) live in `core` so every module uses the same rule.
7. A module that sends **system emails** registers them in its `AppConfig.ready()` with
   `notifications.services.register_system_email(SystemEmail(key=..., subject=..., body=...,
   placeholders=..., required=..., sample=...))` (see `apps/registration/emails.py`) and sends with
   `render_system_email(key, values)`. They then appear on Dashboard → System emails automatically.

---

## 5. Data rules (invariants)

These are enforced in code **and** in the database; changes must keep them true.

* **Nothing is hard-deleted.** Students, schools, locations and admins are soft-deleted
  (`is_deleted`); DB triggers refuse `DELETE` on key tables. `audit_logs` and `edit_history`
  are append-only (triggers refuse `UPDATE`/`DELETE`).
  The one exception: test registrations (`students.is_test`, made with the form's test mode) and their
  emails and edit history may be deleted (migration `registration.0016`).
* **WikiScholar ID**: `WS-<year>-<6-digit sequence>`, e.g. `WS-2027-000001`. The year is the
  programme year `WS_ID_YEAR` (default 2027; empty = calendar year). Allocated atomically from
  `id_sequences`; never changes once issued.
* **Class** is `"6"`–`"10"` (DB check constraint `student_class_6_to_10`).
* **Guardian relation** `father` / `mother` / `other`; `guardian_relation_other` must be filled
  exactly when relation is `other` (DB check).
* **Roll or SID**: at least one of `class_roll`, `student_id_sid` (DB check). New rolls are
  digits only (form check; older rows may still hold letters).
* **Survey answer** `heard_from` is one of the `HeardFrom` choices, or empty for students who
  registered before the question existed (DB check `student_heard_from_valid`).
* **Phone** matches `^01[3-9][0-9]{8}$` (DB check); stored without country code.
* **Thana belongs to the district** (composite foreign key `students_thana_in_district`). `group` is
  blank for a thana, `Cantonment`, or `Other` ("Other thana (not listed)", one per district). Names are
  unique per district.
* **English-only text**: `apps.core.utils.english_text()`; `manage.py find_non_english` lists
  older non-English values.
* **Region is never stored on a student**; it is derived from `district.region` at read time.
* **Guardian declaration** is required for every new registration (form + server). `filled_by =
  'guardian'` exactly when `guardian_declared_at` is set (DB check `student_guardian_declaration`);
  students registered before the rule keep `filled_by = 'student'`. Not editable afterwards.
* **Email is verified** by OTP before a student row can exist, and is **unique among active
  students** (checked on send-code and on submit; archiving a student frees the address).
* **Secrets** (SMTP password, SMS API key) are stored encrypted with `WS_CREDENTIALS_KEY`
  (or a key derived from `DJANGO_SECRET_KEY`) and never written to the audit log.
* **School resolution** on submit: picked ID (any school in the student's district) → exact
  normalised name → alias → trigram match ≥ 0.8 (these three within the chosen thana)
  → new *pending* school in the chosen thana. So a student's thana and their school's thana may
  differ (both in the same district); the dashboard editor only requires the same district.

---

## 6. URL map

| URL | What |
|---|---|
| `/` | public registration form |
| `/api/registration/email/check/?email=` | instant typo hint (GET, stores nothing) |
| `/api/registration/email/status/?verification_id=` | did the code email bounce? `hard_bounce` / `soft_bounce` (with a plain-words message) or `waiting`; a soft bounce also gives `tip` and `retry_after` (seconds before the same address can get a new code). The code screen checks it every 20 s for 2 min, then every minute up to 10 min, and when the page becomes visible again (GET, stores nothing) |
| `/api/registration/email/send-otp/`, `/verify-otp/`, `/api/registration/submit/` | form JSON API (POST, CSRF) |
| `/api/reference/districts/`, `/districts/<id>/thanas/`, `/schools/?district=&thana=&q=` (whole district, that thana first; `?thana=` alone: one thana) | lookup API |
| `/notifications/webhook/<email|sms>/?token=` | provider delivery reports (generic JSON or Brevo transactional events) |
| `/dashboard/…` | staff dashboard (login required) |
| `/dashboard/messages/?q=&channel=&problems=1` | Messages list and its filters |
| `/dashboard/messages/<code>/?status=not_delivered&q=` | batch page; `…/recipients.csv` (same filters), `…/send/` (POST, next chunk), `…/resend/` (POST) |
| `/dashboard/students/?msg_batch=<code>&msg_batch_mode=sent\|not_sent\|not_delivered` | students by message history (also `&filled_by=student\|guardian`) |
| `/?invite=<token>` | late-registration link: opens the form after the close (kept in the session) |
| `/dashboard/registration-window/` | Registration window; `…/preview/` (POST), `…/test/start/` (POST), `…/test/stop/`, `…/test-registrations/` (+ `delete/`, POST), `…/invites/new/`, `…/invites/<id>/revoke/` (POST) |
| `/dashboard/settings/system-emails/` | System emails (Super Admin) |
| `/dashboard/account/password/` | change your own password (any admin) |
| `/dashboard/exams/` | exams the signed-in person may open; `new/`, `<id>/` (overview), `<id>/edit/`, `<id>/candidates/`, `<id>/register.pdf`, `<id>/attendance/`, `<id>/examiners/` |
| `/dashboard/exams/<id>/paper/` | upload the questions (Super Admin); `paper/questions.pdf` (an exam without sets), `paper/questions-set-<n>.pdf` (set 1–4 of an exam with sets), `paper/key/` (after the end time only); `/dashboard/exams/questions-template.xlsx` |
| `/dashboard/exams/<id>/message/` | email or SMS to a group of the exam's students (`?group=all\|present\|absent\|unmarked\|result\|top&top=10&channel=email\|sms`); needs `exams.manage` and `messages.send` |
| `/dashboard/exams/<id>/scan/` | scan page (live corner finder, automatic photo); `scan/upload/` (POST one photo, JSON answer; a refusal carries `reason`), `scan/stats/` |
| `/dashboard/exams/<id>/sheets/` | scanned sheets; `sheets/next/` (next one waiting), `sheets/<n>/` (decide; a decision posted with `X-Requested-With: fetch` is answered in JSON, so the page does not reload), `sheets/<n>/image.jpg` (the photo, signed-in and exam-scoped) |
| `/dashboard/exams/<id>/submit/`, `<id>/results/`, `<id>/results/download.xlsx` or `.csv` | submit, results, downloads (`?contacts=1` adds guardian phone and email for those who may export students) |
| `/dashboard/exams/sheets-design/` | answer-sheet designs (Super Admin): `new/`, `<id>/`, `<id>/sheet.pdf`, `<id>/sheet.png`, `<id>/test/` |

---

## 7. Installation

Pick one. All need **PostgreSQL 13+ with `pg_trgm` available** (the `migrate` step creates the
extension; on PostgreSQL 13+ a database owner is allowed to).

### A. Local development: Linux / macOS
```sh
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
createdb wikischolar                      # PostgreSQL 16 running locally
export DJANGO_DEBUG=1 WS_OTP_DEBUG_ECHO=1 DJANGO_SSL_REDIRECT=0
export DB_USER=$USER DB_PASSWORD= DB_HOST=localhost
python manage.py migrate
python manage.py seed_reference
python manage.py create_super_admin --email you@example.org --name "You"
python manage.py runserver
```
Open http://127.0.0.1:8000/ and http://127.0.0.1:8000/dashboard/. In development, emails
(OTP codes) print in the terminal and the OTP is also shown on the form.

### B. Local development: Windows
1. Install Python 3.12 and PostgreSQL 16 (official installer, or the portable
   "binaries" zip from EnterpriseDB unpacked to `.pgsql\`).
2. Create a database `wikischolar` owned by user `wikischolar` / password `wikischolar`
   (the app's defaults), on port 5432.
3. In PowerShell:
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\pip install -r requirements.txt
   $env:DJANGO_DEBUG="1"; $env:WS_OTP_DEBUG_ECHO="1"; $env:DJANGO_SSL_REDIRECT="0"
   .\.venv\Scripts\python manage.py migrate
   .\.venv\Scripts\python manage.py seed_reference
   .\.venv\Scripts\python manage.py create_super_admin --email you@example.org --name "You"
   ```
4. Start with `powershell -ExecutionPolicy Bypass -File .\run-dev.ps1` (it starts a portable
   PostgreSQL in `.pgsql\`/`.pgdata\` if present, then the dev server).

### C. VPS / any Linux server with Docker (simplest production)
```sh
cp .env.example .env          # set DJANGO_SECRET_KEY, DB_PASSWORD, domain, email settings
docker compose up -d --build  # PostgreSQL 16 + Redis + app + queue worker; migrates and seeds
docker compose exec web python manage.py create_super_admin --email you@example.org --name "You"
```
Put a TLS-terminating proxy (Caddy / nginx) in front and set `DJANGO_BEHIND_PROXY=1`.

### D. cPanel shared hosting
Full steps: [`docs/DEPLOY_CPANEL.md`](docs/DEPLOY_CPANEL.md). The short version, including
the traps we already hit:

1. **Check the database first.** Many cPanel hosts only have MySQL or an old PostgreSQL (9.x);
   Django 5.1 refuses anything below 13. If so, keep the app on cPanel and use an **external
   PostgreSQL 16** (e.g. Neon, in the region nearest your server). Prefer its **direct** host
   (no `-pooler` in the name); a pooled host also works, because the app then turns off
   server-side cursors automatically. Set `DB_SSLMODE=require`.
2. **Setup Python App** → Create: Python 3.12, application root = your folder, startup file
   `passenger_wsgi.py`, entry point `application`.
3. Upload the code into that folder (no `.venv`, `.pgsql`, `.pgdata`, `.env`).
4. Create `.env` from **`docs/cpanel.env.example`**, not the root `.env.example` (that one is
   for Docker and points at hosts `db` and `redis`). Fill in secret keys, domain, database. Check
   Setup Python App → *Environment variables* has no old values (they override `.env`).
5. In Terminal, **first** run the exact "Enter to the virtual environment" command shown in
   Setup Python App (the path contains *your* folder name). Then, one at a time:
   ```sh
   pip install -r requirements.txt
   python manage.py check_host          # must end: "This host can run WikiScholar."
   python manage.py migrate             # before anything else touches the DB
   python manage.py createcachetable
   python manage.py seed_reference
   python manage.py collectstatic --noinput
   python manage.py create_super_admin --email you@example.org --name "You"   # asks for the password
   ```
6. **Restart** the app in Setup Python App. Add a once-a-minute cron job for `send_queued`.
7. Forgot the dashboard password: `python manage.py changepassword you@example.org`.

### After installing (every environment)
1. Sign in at `/dashboard/`.
2. **Email & SMS settings**: choose a provider, save its credentials → *Send test* → tick
   *Use these settings*. Until then emails are **not delivered** (a red warning says so).
   * **Brevo (SMTP relay)**: SMTP login (`…@smtp-brevo.com`) + SMTP key (`xsmtpsib-…`).
   * **Brevo (HTTPS API)**: only an API key (`xkeysib-…`). Use it when the test email fails with a
     timeout or "Network is unreachable": many shared hosts block outgoing SMTP.
   * **Postmark (HTTPS API)**: only the Server API token (Postmark → your server → API Tokens). Sends over
     port 443 on the default `outbound` transactional stream with open and link tracking off. Verify the
     From domain in Postmark (DKIM + Return-Path DNS records) first; new Postmark accounts need approval
     before they can send to other addresses.
   * **Google Mail**: full address + App password (needs 2-Step Verification); ~500/day (Workspace ~2,000).
   * **Backup service (recommended):** in the *Backup email service* section save a second, different
     service (for example Google Mail as the main one and Brevo's API as the backup) → *Send test
     through backup* → tick *Use this service when the main email service fails*. Registration then
     keeps working when the main service is blocked.
   * In every case the **From address must be verified** with the provider. *Reply-to* is
     pre-filled with `info@wikischolar.bd`.
   * If a send fails, the batch page shows the provider's exact error (e.g. `535 Authentication
     failed` = wrong SMTP login or key).
   * **Delivery reports (Brevo)**: without them, emails stay "Sent" and only failures at sending time
     show as "Not delivered". Set `NOTIFY_WEBHOOK_TOKEN` (a long random string) in `.env`, restart,
     then in Brevo add a transactional **webhook** with URL
     `https://<your-domain>/notifications/webhook/email/?token=<NOTIFY_WEBHOOK_TOKEN>` and the events
     *Delivered, Hard bounce, Invalid email, Blocked, Error*. Brevo then marks each message
     delivered or bounced.
   * **Delivery reports (Postmark)**: same URL, added under the server's **Webhooks** with *Delivery* and
     *Bounce* ticked. Hard bounces (HardBounce, BadEmailAddress, DnsError, ManuallyDeactivated) mark the
     message bounced. Temporary failures and blocks (SoftBounce, Blocked, SpamNotification, DMARCPolicy,
     SMTPApiError, Unknown: a full mailbox, or Gmail rejecting it as suspicious) mark it failed with the type
     and reason, and don't suppress the address. Transient is ignored (Postmark is still trying). A late
     failure report never undoes a delivery or a hard bounce.
   * **Bounced emails**: every hard bounce reported by either webhook puts the address on the suppression list
     (Messaging → *Bounced emails*). Nothing more is sent to it (the log says why), and the registration form
     asks for a different address. Admins can *Allow again* once the address is fixed.
   * **Email domain rules** (Messaging → *Email domain rules*, `EmailDomainRule`): misspelt domains the
     registration form catches, e.g. `gemail.com` → gmail.com. *Block* = the code isn't sent until it's
     fixed; *Warn* = "Did you mean …?" (the student may keep it, for real providers like email.com). `*`
     stands for any letters (`*gmail.com` catches `12gmail.com`); a pattern that would catch a real popular
     domain is refused. The page suggests uncovered domains from the last 30 days of hard bounces with
     one-click Block / Warn, has a "Test an address" box, and counts how often each rule caught an address.
     Rules are cached for 60 s (cleared on save). Changes are audited. Structural checks (text after
     ".com", edit-distance guesses, Gmail name rules) stay in `apps/registration/validators.py`.
   * **Undelivered confirmations** (Messaging → *Undelivered confirmations*): a registration confirmation
     email that failed (rejected when sending, or a temporary failure or block reported later) is sent again
     automatically, to the student's current address, 30 minutes, 2 hours, 8 hours and 24 hours after each
     failure (`CONFIRMATION_RETRY_WAITS` in `apps/registration/services.py`), then given up. Each retry is a
     new message log linked to the one before (`resend_of`). The page lists every such incident of the last
     30 days with each try, its reason and outcome (will try again, sent again, gave up, address doesn't
     exist, student archived), and admins who can send messages have *Resend now* (audit:
     `messages.confirmation_resent`). Hard bounces are never retried: fix the student's email, then resend.
     The retries run in `send_queued` (the worker, or the once-a-minute cron job), so no new job is needed.
3. For MiM SMS: whitelist the server's public IP and domain in sms.mimsms.com → Utility →
   Developer, save the API username, key and Sender ID, send a test SMS, activate.
4. Create accounts for teammates under **Admins** (don't share logins).
5. Set up database backups and test a restore.

---

## 8. Configuration reference (environment variables / `.env`)

The app reads real environment variables first, then a `.env` file next to `manage.py`.

| Variable | Default | Meaning |
|---|---|---|
| `DJANGO_DEBUG` | `0` | `1` only for local development |
| `DJANGO_SECRET_KEY` | *(required in production)* | long random string |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | comma-separated domains |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | *(empty)* | e.g. `https://register.example.org` |
| `DJANGO_SSL_REDIRECT` | on when not debug | force HTTPS |
| `DJANGO_BEHIND_PROXY` | `0` | `1` behind a TLS proxy (fixes redirect loops, real client IP) |
| `DJANGO_CACHE` | *(empty)* | `db` = shared database cache (run `createcachetable`) |
| `REDIS_URL` | *(empty)* | Redis cache (preferred with several workers) |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` / `DB_HOST` / `DB_PORT` / `DB_SSLMODE` | `wikischolar` / `wikischolar` / `wikischolar` / `localhost` / `5432` / `prefer` | PostgreSQL |
| `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` | console backend | fallback email transport (dashboard settings override) |
| `WS_CREDENTIALS_KEY` | derived from secret key | Fernet key encrypting stored passwords/API keys; keep it safe |
| `NOTIFY_SMS_PROVIDER`, `SMS_API_URL`, `SMS_USERNAME`, `SMS_API_KEY`, `SMS_SENDER_ID` | console SMS | fallback SMS config (dashboard settings override) |
| `NOTIFY_WEBHOOK_TOKEN` | *(empty)* | shared secret for delivery-report webhooks (empty = webhooks refused) |
| `DB_DISABLE_SERVER_SIDE_CURSORS` | on when `DB_HOST` contains `pooler` | needed behind PgBouncer-style pooled connections |
| `WS_ID_PREFIX` / `WS_ID_YEAR` | `WS` / `2027` | student ID format `WS-2027-000001` |
| `WS_CONTACT_EMAIL`, `WS_POLICY_URL`, `WS_POLICY_VERSION` | `info@wikischolar.bd`, `https://wikischolar.bd/youth-policy`, `2026-01` | shown on the form / stored with consent |
| `WS_INFO_URL` | `https://wikischolar.bd/wikischolar-2027/` | programme page with common answers; the form's "Have a question?" line (side column and success screen) links here before the contact email. Change it for a new programme year |
| `WS_REPLY_TO` | `info@wikischolar.bd` | Reply-to of every email when Email settings has none |
| `WS_SITE_URL` | `https://wikischolar.bd` | target of the form's "Back to …" link |
| `WS_TURNSTILE_SITE_KEY` / `WS_TURNSTILE_SECRET_KEY` | *(empty: off)* | Cloudflare Turnstile on "Send verification code" and the dashboard sign-in; both needed. Cloudflare's always-pass test keys `1x00000000000000000000AA` / `1x0000000000000000000000000000000AA` work on localhost |
| `WS_PUBLIC_URL` | `https://registration.wikischolar.bd` | this app's own public address; the logo in HTML emails is loaded from here (empty = text wordmark instead) |
| `WS_OTP_TTL_MINUTES` / `WS_OTP_MAX_ATTEMPTS` / `WS_OTP_VERIFIED_WINDOW_MINUTES` | `10` / `5` / `60` | OTP rules |
| `WS_OTP_DEBUG_ECHO` | `0` | dev only: show the OTP on the form |
| `WS_SCHOOL_AUTO_RESOLVE` / `WS_SCHOOL_DUPLICATE` | `0.8` / `0.5` | trigram thresholds |
| `WS_INLINE_DISPATCH_MAX` | `300` | bulk batches up to this size are sent from the browser; bigger ones by `send_queued` |
| `WS_INLINE_DISPATCH_SECONDS` | `20` | seconds of sending per browser request (keeps requests under host timeouts) |
| `WS_EMAIL_FAILOVER_REST_MINUTES` | `10` | after the main email service fails, emails that may use the backup service go straight to it for this long before the main one is tried again (`0` = always try the main service first) |
| `WS_EXAM_KEY` | derived from secret key | Fernet key that encrypts stored questions and answer keys. Set it once and keep it with the backups: papers saved under another key cannot be opened |
| `WS_EXAM_SCANS_DIR` | `exam-scans/` next to `manage.py` | private folder for photos of answer sheets (personal data). Must survive updates and be backed up; never put it under `static/` |
| `WS_EXAM_READER_SUBPROCESS` | `1` | read each photo in a separate short-lived Python process (`0` = inside the web process; used by the tests) |
| `WS_EXAM_MAX_PHOTO_MB` | `12` | largest photo the scan page accepts |
| `WS_EXAM_UPLOAD_MAX_SIDE` | `1600` | long side, in pixels, of the photo the scan page sends |
| `WS_EXAM_UPLOAD_QUALITY` | `0.80` | JPEG quality of the photo the scan page sends |
| `LOG_LEVEL` | `INFO` | |

Templates: `.env.example` (Docker), `docs/cpanel.env.example` (cPanel).

---

## 9. Management commands

| Command | Purpose |
|---|---|
| `check_host` | pre-flight: Python, PostgreSQL version (13+), `pg_trgm`, production settings, migrations, cache |
| `migrate` | create/update tables (run after every code update) |
| `createcachetable` | needed once when `DJANGO_CACHE=db` |
| `seed_reference [--reset-region-assignments]` | load 6 regions, 64 districts and 666 thanas (the government's list, newer upazilas, cantonments, "Other thana"; idempotent; keeps dashboard edits). On an existing database, migration `reference.0007` applies the list by itself |
| `import_schools CSV [--status verified\|pending]` | bulk-load schools (`district,thana,name`, English; the thana may be blank or the column left out); same checks as the dashboard import (`apps/reference/importer.py`), similar names are added |
| `import_banbeis_schools XLSX [--type TYPE] [--dry-run]` | load the government's school list (BANBEIS .xlsx): EIIN, name, thana and government data; matches by EIIN, then by name in the thana; safe to re-run (`apps/reference/banbeis.py`). `--type "SCHOOL & COLLEGE"` imports only that INSTITUTE_TYPE_NAME (used for the School and College sheet) |
| `undo_school_import [ID] [--list] [--dry-run] [--yes]` | undo one wrong school import: removes (archives) the schools its audit entry lists, keeping ones with students or merges (`importer.undo`) |
| `create_super_admin --email --name` | first Super Admin (prompts for password) |
| `changepassword EMAIL` | reset an admin's password |
| `send_queued` | send queued bulk messages and retry undelivered confirmation emails (cron/worker, run one at a time) |
| `find_non_english` | list stored text that isn't English |
| `collectstatic --noinput` | gather CSS/JS for production |

---

## 9a. Source code and git

The code lives in a **private GitHub repository** (`main` branch). Ask the owner for access, then:

```sh
git clone https://github.com/UserYahya/wikischolar.git && cd wikischolar
```

Never commit secrets or local data. `.gitignore` already excludes `.env` (all real settings and
passwords), `.venv`, the portable PostgreSQL (`.pgsql/`, `.pgdata/`), `dist/`, `staticfiles/`, zips
and logs; only the templates `.env.example` and `docs/cpanel.env.example` are tracked. Tests use
made-up accounts only. `.gitattributes` keeps LF line endings (the servers are Linux). Commit with
a clear message, add a `CHANGELOG.md` entry and run the tests.

**Never push directly to `main`.** The Azure VM runs `main`: deploys are manual (a `git pull` and
rebuild on the server, docs/DEPLOY_AZURE.md section F), and each one puts everything merged into
`main` live. Work on a branch and open a pull request; the owner merges it:

```sh
git checkout -b my-change
git commit -m "Describe the change"
git push -u origin my-change
gh pr create            # or open the pull request on github.com
```

## 9b. Packaging a release for upload

```sh
python scripts/build_cpanel_zip.py      # -> dist/wikischolar-cpanel.zip
```
The zip holds code, templates, static files, seed data and docs, and **never** a `.env`,
`.venv`, portable PostgreSQL, caches or other `.zip` files, so extracting it on the server doesn't
overwrite the server's settings. After uploading an update: `pip install -r requirements.txt` (if
requirements changed), `migrate`, `collectstatic --noinput`, then Restart.

---

## 10. Tests

```sh
DJANGO_DEBUG=1 python manage.py test tests
```
544 tests in `tests/`, run against **real PostgreSQL** (the integrity rules live in the
database). They cover the full registration flow, OTP, typo hints, English-only rules, school
resolution, DB constraints and triggers, permissions on every page, edits and history,
archive/restore, filters, batches, CSV export, bulk email/SMS, email & SMS settings (with a
simulated MiM SMS gateway and Brevo API), region reassignment and school merge. `tests/test_messaging.py`
covers the header/logo/back link, approved-only school suggestions, reply-to on every email, named
batches, chunked sending, the send_queued job, braces in messages, pooled connections, the Brevo
webhook, not-delivered filters, recipients CSV and the Message history filter. `tests/test_system_emails.py` covers the guardian declaration (form, DB
check, dashboard, export) and editable system emails (permissions, validation, use in real emails,
reset, test send). `tests/test_form_update_oct2026.py` covers the October 2026 form update: Bangla on
the form (and that every message has a translation), section, numbers-only roll, the survey, no
date of birth, HTML emails, grouped navigation and the favicon. `tests/test_thanas.py` covers
"Thana" (grouped API order, registering with a thana, dashboard grouping, the Thana type filter,
adding a grouped thana, the import), checks that `data/reference_seed.json` has the government's 64
districts and 571 thanas, the cantonments and an "Other thana" in every district, cleaning the sheet's
thana names, the `reference.0007` swap (rename in place, retire and move, restore archived names)
and what keeps working from before the rename (`?upazila=` links, old CSV headings, `{upazila}`).
`tests/test_security_accounts.py` covers Turnstile (off without keys; on: widget shown, missing,
bad or unverifiable tokens refused, a good token sends the code; dashboard sign-in) and password
changes (own password; Super Admin setting another admin's; permissions; audit without passwords).
`tests/test_school_district.py` covers district-wide school suggestions (own thana first, thana
shown, approved only), picks from another thana, typed names matched only in the chosen thana, and
the dashboard editor keeping a school from another thana. `tests/test_school_government_data.py`
covers the BANBEIS import (create, match by name keeping students, update by EIIN with the old name
as an alias, re-run, dry run, skipped rows, value clean-up), EIIN rules (database and form), EIIN in
the typeahead and list search, editing government data, and the capitals migration.
`tests/test_advanced_search.py` covers every operator type, ALL/ANY within and across groups,
invalid conditions and limits, the plain-English description, the Students list, export and
message composer following the search, the Schools list by government data and student count, and
saved searches (save, load, update, delete, shared visibility, owner / Super Admin rights, stale
fields). `tests/test_change_notice.py` covers the *Email the student about this change* box (unticked:
no email; ticked: what changed with names, sent to the new address after an email change, one line for a
relation changed to "other", no reason in the email, nothing when nothing changed, failures keep the edit
and warn, audit) and the notice's editable wording. `tests/test_exams.py` covers the Exams module
(it needs `requirements-exams.txt`): the sheet geometry and version cells (every single wrong cell is
detected), the handwritten fields as separate boxes, the question file (headings, Bangla letters, bad rows, formulas), the reader on simulated
phone photos made by `tests/omr_sim.py` (perspective, uneven light, noise, a phone held sideways or upside down; faint, erased
and double marks flagged, never guessed; photos that are not this sheet refused; **a print as real
ones turned out**: a patchy heavy print on bulged paper sends no blank or filled bubble to a person,
a resting pen is ignored and a stroke is not, the version cells are found on a bowed top edge,
corner squares are found at an angle, and sheets with the older 5.0 mm bubbles still read), the
sheet's wording (impersonal, black labels, the solid black logo, স্টুডেন্ট আইডি) and migration
`exams.0006` (stored old standard lines reworded, a line of one's own left alone), a decision button
that saves without loading the page again, the scan page's parts and the refusal `reason`, the Examiner role
(only its own exams, 404 and 403 elsewhere, the menu), the time lock on the answer key and scanning,
adding students, attendance at the door (who and when, the first click standing, a guardian only
with a present student, finding a student by a whole phone number or email address without showing
either, the refresh feed, nothing after the results are final), the whole path from photos to
results and downloads, examiners deciding only what
was flagged, repeats and conflicts, submit rules, reopen and finalise, marking with negative marks
and ranks with ties, the database refusing deletes and changes to decisions, **sets** (the set code
on the sheet and that sheets without one do not move; a 100-question sheet read with its set; set
orders that never share a place and survive a new paper version; one paper per set; a sheet of each
set marked to the same result as the unshuffled key would give; an empty, double or unclear set
bubble and two photos that disagree waiting for a person; a wrong bubble caught from the answers;
no set code on the Attendance page or in the register;
the check running when the paper arrives after scanning or the number of sets changes; an exam
without sets ignoring the set box; no final results while a sheet waits; the migration giving old
papers their orders), and messages to an
exam's students (groups by attendance and rank, exam words filled in, the opt-in box, a stale count,
archived students left out, Super Admin only). External calls
(SMTP, MiM SMS) are mocked; no real messages are sent.

---

## 11. Project layout

```
manage.py, passenger_wsgi.py      entry points (CLI, cPanel)
scripts/build_cpanel_zip.py       builds the upload package (dist/ is git-ignored)
PROJECT_GUIDE.md, CHANGELOG.md    this guide, dated changes
WikiScholar … Roadmap.md          original spec + status + what was added later
config/settings.py, urls.py       settings (all from env / .env), root URLs
apps/core/                        admins, roles, audit, IDs, shared utils, crypto, nav registry
apps/reference/                   regions, districts, thanas, schools (+ lookup API)
apps/registration/                students, OTP, public form (templates/registration/), emails.py (system email defaults),
                                  bangla.py (Bangla for every form label/message)
apps/notifications/               email/SMS providers, batches, logs, settings, html_email.py + templates/notifications/email.html
apps/dashboard/                   staff UI: views/, templates/dashboard/, filters.py, forms.py,
                                  advanced.py (advanced search), models.py (saved searches)
apps/exams/                       offline rounds: models, services.py (all rules), views, forms, xlsx.py (Excel in/out,
                                  no library), crypto.py, sets.py (question order of each set, the wrong-set check);
                                  omr/spec.py (sheet geometry), omr/render.py (Typst PDFs),
                                  omr/read.py (photo reader, runs on its own), omr/fonts/, omr/logo-black.png; templates/exams/,
                                  static/exams/ (scan.js and corners.js: camera page; sheet.js: decisions without a reload)
requirements-exams.txt            numpy, OpenCV, Typst: needed only by apps/exams
exam-scans/                       photos of answer sheets (git-ignored, private, back it up)
static/css, static/js             public.css, dashboard.css, datefield.css, register.js, cascade.js, datefield.js
static/vendor/air-datepicker/     date picker library (MIT), copied unchanged from npm
templates/public_base.html        public page shell
templates/_favicons.html          site icon links (public pages and dashboard)
static/img/                       logos (English, Bangla) and site icons; full-size originals in docs/brand/
templates/_datefield_assets.html  CSS/JS for dd/mm/yyyy date fields (include in {% block head %})
data/reference_seed.json          regions/districts/thanas seed (sources and rules in its _comment)
data/thana_mapping.csv            old "Upazila / Area" row → thana (reviewed; used by migration reference.0007)
scripts/build_thana_seed.py       builds both from the BANBEIS list
tests/                            test suite (base.py has fixtures and helpers; omr_sim.py makes simulated phone photos)
docs/                             architecture, database, cPanel deployment, env template
```

---

## 12. Known gaps and ideas for next steps

* **Email delivery reports need the Brevo webhook** (see section 7); Gmail/other SMTP give no delivery
  reports, so their emails stay "Sent" unless rejected.
* **SMS delivery reports** are not polled yet: SMS show "sent", not "delivered". A periodic job
  calling `MimSmsProvider.delivery_status()` (MiM `/V2/DlrApi`, ~5 min after sending) would fix it.
* **Duplicate-student detection** (same name + guardian + school, now that date of birth is not
  collected) and a review screen.
* **Paurashavas (municipalities)** could become their own thana group the same way (a `group` value
  plus seed rows), with no code change; they are inside thanas today, so nobody is left out.
* **Schools from the BANBEIS list**: the same sheet lists 19,718 schools with their EIIN; loading
  them (with an EIIN field to prevent duplicates) is the next step.
* **Two-factor login** for admins.
* **Saved queries / query builder** beyond the filter panel.
* **Field-level encryption** of phone, email and guardian name at rest.
* **Background job queue** (Celery/RQ) instead of the cron-driven `send_queued` for large volumes.
* **Guardian phone / consent for minors**: policy decision still open.
* **Exams, still open:** a proper trial with real printed sheets, pens and phones (four real photos
  of a test print so far, 10 December 2026; the automatic photo on the scan page only with a
  simulated camera); shuffling the options as well as the questions between sets; an automatic tie-break (ties share a rank
  today); deleting sheet photos after a retention period (they are kept until someone removes the
  folder's files by hand); two-factor sign-in for examiners; scanning without a connection.
* Phase 2 modules: CRM, Volunteers, Call-centre, Analytics (each as a new app). Exams is built
  (`apps/exams`).

---

## 13. Working on this project with an AI assistant

Paste this section (or the whole file) at the start of a conversation, then describe the change.

### Context prompt
```text
You are working on WikiScholar, a Django 5.1 + PostgreSQL 16 modular monolith for
Wikimedia Bangladesh's student registration (classes 6-10). Read PROJECT_GUIDE.md first.

Hard rules:
- Keep it a modular monolith: each feature is a Django app in apps/ that owns its tables
  and migrations; modules call each other through services.py, never another module's
  tables; core depends on no feature module. Adding a module must not break existing ones.
- Register dashboard menu items via apps.core.registry.register_nav and permissions in
  apps/core/permissions.py. Every state change writes audit_logs via apps.core.audit.record.
- Never hard-delete; keep audit_logs/edit_history append-only; add new migrations, never
  edit applied ones; keep DB constraints and code validation in sync.
- All stored free text is English (apps.core.utils.english_text). UI text is English.
- Secrets are stored encrypted (apps.core.crypto) and never logged or audited.
- Match the existing code style (small functions, comments only where the reason isn't
  obvious, server-rendered templates + vanilla JS, no new frameworks without a reason).
- Add or update tests in tests/ and run: DJANGO_DEBUG=1 python manage.py test tests
  (real PostgreSQL). Mock external services (SMTP, SMS).
- After every change, update the docs it affects (see "Keeping the docs current" in
  PROJECT_GUIDE.md) and add a CHANGELOG.md entry.
```

### Checklist for any change
- [ ] Right module (or a new app) and no reach into another module's tables
- [ ] Migration added if models changed; `makemigrations --check` is clean
- [ ] Validation in the form **and** a DB constraint for hard rules
- [ ] Audit entry for state changes; no secrets in logs
- [ ] Permission code checked on new views; nav registered through the registry
- [ ] English-only for new text fields; English UI text
- [ ] Tests added; full suite passes
- [ ] Docs updated (table below) and a `CHANGELOG.md` entry added

### Example prompts
* "Add a Duplicate students page to the dashboard that lists students with the same name,
  guardian name and school, with a merge action that keeps the older WikiScholar ID. Follow
  PROJECT_GUIDE.md."
* "Add a periodic command that polls MiM SMS delivery reports for SMS sent in the last 24 hours
  and marks notification_logs as delivered or failed."
* "Create a new `exams` module: exam sessions, student enrolment by WikiScholar ID, results.
  Its own app, tables and migrations; dashboard nav via the registry; tests included."
* "Add two-factor authentication (TOTP) for Super Admins."

---

## 14. Keeping the docs current

**Rule: every improvement updates the documents it affects, in the same change.** A newcomer
should be able to read the docs, not the chat history, and start work.

| If you change… | Update |
|---|---|
| anything | `CHANGELOG.md` (dated entry: Added / Changed / Fixed) |
| a feature or user-visible behaviour | this guide (sections 2, 5, 12), the roadmap's status table and Section 10 |
| models, tables, constraints | `docs/DATABASE.md` (diagram, tables, integrity) |
| module boundaries or flows | `docs/ARCHITECTURE.md`, section 4 here |
| settings / env variables | section 8 here, `.env.example`, `docs/cpanel.env.example` |
| install or deployment steps | section 7 here, `docs/DEPLOY_CPANEL.md`, `README.md` |
| commands | section 9 here, `README.md` |
| tests | the count and coverage in section 10 |
