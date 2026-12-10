# Changelog

What changed, newest first. Every improvement adds an entry here and updates the documents it
affects (see "Keeping the docs current" in [`PROJECT_GUIDE.md`](PROJECT_GUIDE.md)).



## 2026-12-10

### Changed
- **Exams Scan page works on slow or broken internet.** Photos are sent at 1600 px, JPEG 0.80
  (about 200–300 KB instead of 600 KB–1 MB; same reading on simulated photos, including faint,
  ticked and crossed marks), set by `WS_EXAM_UPLOAD_MAX_SIDE` / `WS_EXAM_UPLOAD_QUALITY`. Every
  photo is kept on the phone until the server has it and is retried without limit (5 s, 10 s, 30 s,
  then every minute; paused while offline; one at a time on a slow line), with a bar showing how
  many are waiting. A reload or crash no longer loses photos.

### Added
- **Exams module (offline rounds marked from phone photos).** Dashboard → *Exams*, built as the
  `apps/exams` module of this site (no subdomain) between 6 and 10 December 2026; the dates below
  say when each part was added. Plan and research: `docs/EXAM_OMR_PLAN.md`; what is
  built: `PROJECT_GUIDE.md` section 2.
  - **Roles:** the exam admin is the existing Super Admin (`exams.manage`); a new role **Examiner**
    (`exams.work`) sees only the Exams menu and only the exams it is assigned to (404 otherwise). One
    examiner per exam is the lead and submits.
  - **Answer sheet:** one customisable design in the site's look (title, 5–100 questions, ক খ গ ঘ or
    A B C D, rose / marigold / grey drop-out ink), live preview, print-ready A4 PDF, `WS-2027-`
    printed with the six ID digits as bubbles, handwritten name / school / class / roll / SID. *Test a
    photo* and *Lock* before the bulk print; each version carries its number on the sheet.
  - **Question paper:** upload an `.xlsx` (Question, A, B, C, D, Answer; template offered), checked
    and turned into a black-and-white PDF with no answers. Questions and key are stored encrypted,
    versioned, never deleted.
  - **Time lock:** the answer key is shown to nobody and no sheet can be scanned until the exam's end
    time by the server's clock.
  - **Scanning:** in-page camera on a phone (or the phone's camera app), one photo per sheet, read on
    the server in about a second. Sure marks are accepted; faint, erased or double marks and unclear
    ID digits are left for a person; bad photos are refused; the same sheet twice is not counted twice.
  - **Deciding and results:** examiners decide only what the reader flagged and choose the student
    when the ID is unclear (from this exam's list only); a Super Admin can correct anything with a
    reason. The lead submits with a hand count of sheets; results (rank with shared ties, marks, the
    students' details from registration) download as Excel or CSV; a Super Admin makes them final or
    reopens the exam.
  - **Messages to an exam's students** (added 9 Dec): a *Messages* tab on each exam sends one email
    or SMS to everyone on the list, those present / absent / not marked, everyone with a result, or
    the top N by rank. It goes out as a normal named batch of the Messages module (same providers,
    chunked sending, delivery status, resend failed, recipients CSV), with `{exam}`, `{venue}`,
    `{date}`, `{time}` filled in beside `{name}` and `{wikischolar_id}`. Super Admin only. 4 tests.
  - **Setup order** (9 Dec): answer sheet (OMR) → exam and questions → students → examiners. *New exam
    with this sheet* on an answer-sheet page; a new exam opens on its Question paper tab; tabs and the
    overview's step list follow the same order.
  - **Exams of up to 100 questions, straight from the exam form** (9 Dec): the form asks for the
    number of questions (5–100) and the answer sheet can stay at *Make a fitting answer sheet for
    me*; the exam then gets a sheet for exactly that many questions (reused if one exists, otherwise
    made in the look of the default sheet). Before, a new exam offered only the 60-question sheet.
  - **Sets** (9 Dec): the exam form has *Number of sets* (1–4). With 2–4 sets the Question paper tab
    gives one PDF per set (ক খ গ ঘ or A B C D): the same questions and options, the questions in a
    different order, the set in a box at the top and at the foot of every page. The orders are made
    once and never change when a corrected file is uploaded. The answer sheet gets a **set code**
    box (write the set, fill its bubble) left of the ID bubbles; sheets without sets are unchanged.
  - **No wrong result because of sets** (9 Dec): each sheet is marked with the key of its own set
    and only once the set is known. An empty, double or unclear set bubble, a set the exam does not
    have, and two photos that disagree wait under *Choose the set* for a person; a clear bubble is
    also checked against the answers, and a sheet that fits another set far better waits too (never
    changed by the software). Submitting and making results final check all sheets again and refuse
    while one waits. Results show each student's set; the answer-key page lists the key of each set.
    Migration `exams.0003` (existing papers get their orders). 19 tests.
  - **Boxes to write in on the answer sheet** (9 Dec): name, school, class, roll / SID, date and the
    two signatures were a label over a loose line, and the next label sat right under that line, so
    it was not clear where to write. Each is now a closed box with its label inside. Nothing the
    reader measures has moved: sheets already printed are read as before.
  - **Attendance at the door of the hall** (9 Dec): the Attendance page is used as students come in,
    the register PDF for signatures in the room. The page has *With guardian* beside Present / Absent
    (only for a student who is present), shows **who marked each student and when** (every change is
    also in the Audit log; a second Present for the same student does not overwrite the first), has a
    small count on top (present of total, with a guardian, absent, not marked yet), keeps several
    people's phones in step every 20 seconds, and stacks into one block per student on a phone. A
    student who forgot the ID is found by the guardian's **phone number or email address**: the
    whole number or address must be typed, and the page never shows either. **The set code is gone
    from both the Attendance page and the register** (at the door nobody has a paper yet), and with
    it the check of a sheet's set bubble against a set typed in from the register, added earlier the
    same day: a clear set bubble is now checked against the answers only. Migrations `exams.0004`
    and `exams.0005` (`guardian_present`; a guardian only with a present student). 5 tests.
  - **Shared hosting** (9 Dec): PDFs failed on the cPanel test site because Typst started one thread
    per CPU core (40) and the host refused. Typst now uses 2 threads and the photo reader 1; a
    crash inside Typst shows as a normal error instead of taking the page down.
  - **Blank and cleanly filled bubbles no longer go to a person** (10 Dec). The first four real
    photos of a test print left 24 rows for a person at their first reading (43, with the ID or the
    set unreadable on three, when the stored images are read again with that reader); almost none
    needed anybody. Measured on those photos, the causes were: paper that is not flat puts a
    bubble up to 1.7 mm from where the edge marks say; a tinted band or a shadow lifts an empty bubble
    over a sheet-wide threshold; the "pen stroke" measure counted the printed ring and letter; a bowed
    top edge moved the version cells; a corner square seen at an angle was not taken for a square.
    The reader now follows the printed rings (and measures each bubble where it really is), compares
    a bubble with the empty bubbles around it, counts only pen-dark strokes inside the bubble, finds
    the version cells from the start cell, and accepts a leaning four-sided corner square. On the
    same four photos 4 rows are left for a person, all really doubtful (crossed-out and half-filled
    bubbles), and every ID and set is read. The rule is unchanged: **the reader never guesses**; what
    it is not sure of still waits for a person. The simulator (`tests/omr_sim.py`) can now make such
    prints (patchy heavy ink, bulged paper, a bowed top edge); the reader before this change fails
    the new tests. 4 tests.
  - **A decision button no longer reloads the page** (10 Dec). On a sheet's page ক / খ / গ / ঘ / Blank
    / Several saved the choice and loaded the whole page again, jumping back to the top each time.
    The choice is now saved in the background (`static/exams/sheet.js`): the row folds away showing
    the choice, the count, the answers table, the status and the history update, the next row gets
    the focus, and after the last one the page goes on to the next waiting sheet. Without JavaScript
    the buttons work as before. 1 test.
  - **Scanning: the photo is taken by itself** (10 Dec). The Scan page looks at the live camera,
    turns its four corner marks green as it finds the sheet's black corner squares, says on the
    picture what is missing (*Show the whole sheet*, *Move closer*, *Hold the phone flat*, *Hold
    still…*) and takes the photo with a click when all four are in view and the phone is still;
    then *Done. Put the next sheet under the camera*, and it waits for the next sheet. *Take photo*
    still works; *Automatic: on / off* is remembered on the phone; a refused automatic photo is tried
    once more by itself. The live view now shows the camera's whole frame. New
    `static/exams/corners.js` only decides when to take the photo: every reading is still made on
    the server from the full photo. The upload answer has a `reason` for a refusal. Tried with a
    simulated camera in a browser, **not yet on a phone**.
  - **Answer sheet: easier to read and quicker to fill** (10 Dec). Labels, instructions, notes and
    footer are **black** and slightly larger (the light ink stays for boxes, bubbles and their
    letters); the logo is one **solid black** (`omr/logo-black.png`), so the blue and green parts no
    longer print grey; the instructions speak **impersonally** ("কালো কালির বলপয়েন্ট কলম দিয়ে বৃত্ত
    সম্পূর্ণ ভরাট করতে হবে।", "শিট ভাঁজ করা যাবে না…"); the field **এসআইডি is now স্টুডেন্ট আইডি**
    ("রোল / স্টুডেন্ট আইডি"); answer bubbles are **4.4 mm** instead of 5.0 mm at the same centres, about
    a fifth less to ink. The reader finds which size a sheet was printed with, so **sheets printed
    before still read** exactly as before. Migration `exams.0006` rewords the old standard lines in
    stored designs and leaves a line somebody wrote themselves alone. A locked design keeps its
    version number and its layout: its PDF now prints the new wording and the smaller bubbles, and
    sheets already printed from it stay valid. Decided the same day: the sheets are printed **in
    colour**. 3 tests.
  - **Students on an exam** are added by WikiScholar ID; their details are copied from registration.
    Attendance page and attendance register PDF (see *Attendance at the door of the hall* above).
    Archived records and test registrations (the form's test mode, `TEST-…` IDs) cannot be added or
    found by a guardian's phone or email: a test registration can be deleted for good. 1 test.
  - **Safeguards:** database triggers forbid deleting exams, papers, scans and sheets; decisions are
    append-only; photos are kept in a private `exam-scans/` folder and shown only to people on that
    exam; each photo is read in a separate short-lived process; every sensitive action is in the
    Audit log (`exam.*`).
  - **Setup:** `requirements-exams.txt` (numpy, opencv-python-headless, typst), installed by the
    Docker image; settings `WS_EXAM_KEY`, `WS_EXAM_SCANS_DIR`, `WS_EXAM_READER_SUBPROCESS`,
    `WS_EXAM_MAX_PHOTO_MB`; `docker-compose.prod.yml` keeps the photos in the `examscans` volume;
    migrations `core.0004`, `exams.0001` to `exams.0006`. Without the extra packages the rest of the
    site is unchanged and the Exams pages say what is missing.
  - **Tested** with 65 new tests and simulated phone photos (320 photos, a tenth of the marks made
    deliberately bad: no wrong answer or ID accepted silently; doubtful ones flagged), and since
    10 Dec on four real photos of a test print. **A proper trial with real printed sheets, pens and
    phones is still to do** before the first round.

### Changed
- **The Overview sends a person without statistics access to their first menu item** instead of
  answering 403 (an Examiner lands on Exams after signing in). Other roles see no difference.

### Fixed
- **The form and the dashboard said different things about when registration closes.** The dashboard
  showed "12 Dec, 23:59 (2 days 8 h left)" while the form showed "12 Dec 2026, 11:59 PM (2 days left)",
  dropping the hours. Both now use the same words and format, e.g. "Sat 12 Dec 2026, 11:59 PM (2 days 8
  hours left)", in English and Bangla (`registration.services.time_left`, `WINDOW_DATE_FORMAT`). The
  form's banner counts down live, from the server's time, so a wrong phone clock doesn't matter. Below a
  day it shows hours and minutes, then minutes. `{opens}` / `{closes}` in the closed-page messages
  include the weekday too.
- **Bangla dates and numbers.** The Bangla line of the banner reads "নিবন্ধন শেষ হবে শনিবার, ১২ ডিসেম্বর
  ২০২৬, রাত ১১:৫৯ (আর ২ দিন ৮ ঘণ্টা বাকি)।": Bangla weekday, month, digits and part of day
  (`core.utils.bn_datetime`). New placeholders `{opens_bn}` / `{closes_bn}` for the Bangla part of the
  closed-page messages; the default messages use them.

## 2026-12-09

### Added
- **MiM SMS balance warning.** On 9 Dec the SMS balance ran out at 09:55 and 400 confirmation SMS failed
  unnoticed for 8 hours. Now the worker reads the balance every 30 minutes, and Email & SMS settings shows
  it with its expiry date and "about N SMS left (≈ X days)".
  - **Warnings:** the Overview shows a warning when the balance is below the warning level (default
    ৳1,000, settable), when it expires within 14 days, and at once when an SMS fails with "Insufficient
    Balance". Each also emails the Super Admins, at most every 6 hours; the email can be turned off.
  - **Resend them:** the Overview counts the students who missed their registration SMS because of the
    empty balance. *Resend them* sends their confirmation SMS again (once each, to their current phone);
    it is audited.
  - 13 new tests.

- **Registration window.** Dashboard → Students → *Registration window* sets when the public form opens
  and closes (Bangladesh time), with an *Open now* / *Closed now* switch for emergencies. Nothing changes
  until times are saved: with no times the form stays open as before.
  - **Before the open and after the close** `/` shows a message the admins write in a small rich-text
    editor (bold, italic, underline, headings, lists, alignment, 5 font sizes, font and highlight colours,
    links, undo/redo), with `{opens}` / `{closes}` filled in, and *Preview as students see it*. The HTML is
    cleaned on the server with `nh3` (`apps/core/richtext.py`): only what the toolbar makes is kept.
  - **Every step is refused outside the window** (send code, verify, submit, the typo check: 403
    `not_open_yet` / `registration_closed`), so the API can't be used to get round it.
  - **15-minute grace time** (settable): someone who opened the form before the close can still send the
    code, verify and submit for that long, with a countdown bar. *Closed now* gives the grace time from
    that moment. A new visitor after the close gets the closed page straight away.
  - **"Registration closes on …"** banner on the form from 3 days (settable) before the close.
  - **Test mode** (Admins and Super Admins, new permission `registration.test`): opens the real form in the
    admin's own browser for 2 hours, even while closed. Test registrations get `TEST-2027-…` IDs from their
    own counter, `[TEST]` email subjects and no SMS, and are hidden from every list, statistic, export,
    message and duplicate check (`Student.objects` leaves them out). *Test registrations* lists them and
    *Delete all test registrations* deletes them for good, the one hard delete of students (migration
    `registration.0016` lets the database delete only `is_test` rows; audited).
  - **Late-registration links** (Super Admin): a link (`/?invite=…`) with a note, an expiry and a number of
    uses lets a student register after the close. The registration is real and records the link; links can
    be revoked. All changes are audited.
  - The Overview shows the window's state, and Students has a *Registered after the close* filter.
  - 21 new tests.

- **Sortable columns on Schools.** Click any column header on Dashboard → Schools (School, EIIN, Thana,
  District, Status, Source, Students) to sort, and click again to reverse. The sort covers the whole
  list, not just the page on screen: it runs in the database before paging, keeps the filters, search
  and advanced search, and the CSV export follows it. Students sorts most first; schools without an
  EIIN or thana come last. The helpers (`sort_headers`, `order_by_sort` in `views/_util.py`) can be
  reused for other tables. 5 new tests.
## 2026-12-08

### Fixed
- **The dashboard lost the email cooldowns a day after the first one.** The list of providers with a
  cooldown was only stored when a new provider was added, so it expired 24 hours after the first Gmail
  cooldown. After that, Email & SMS settings and the Overview showed no cooldown (and no *End now*), and
  "2 providers at once" couldn't count them. Sending was not affected. The list is now renewed with every
  cooldown, and the named providers (Gmail, Yahoo, Outlook / Hotmail) are always checked.
## 2026-12-07

### Added
- **Previous / Next on the student page.** The student page (e.g. `/dashboard/students/WS-2027-007174/`)
  has *← Previous* and *Next →* buttons with "12 of 340", and the ← and → keys do the same. They follow
  the list you opened it from, with its filters, search and sort (carried in `?list=`). Opened directly,
  they go through all students in the default order. "Students" goes back to that same list.
- **Inbox full again and again: longer waits, then the bounced list.** In 24 hours 19 addresses bounced
  "inbox full" more than once (one 5 times): students waited the 4 minutes and sent again without freeing
  space. Now the wait grows with each bounce (4, 15, then 60 minutes, counted from the bounce report),
  the 2nd bounce says "still full… use a different email address", and after 5 bounces within 24 hours
  the address is added to Bounced emails with the reason and the form asks for a different address
  (English and Bangla). All numbers are settings on Dashboard → Bounced emails (audited). 5 new tests.
- **Postmark cooldown after repeated ISP blocks.** On 7 Dec Gmail blocked 69 codes between 12:56 and
  14:27 (in the 14:00 hour all 29 Gmail codes), because a block arrives by webhook after Postmark
  accepted the email and new codes kept going to Postmark. Now 5 blocks from one provider within 10
  minutes send that provider's emails through the backup only for 30 minutes; 2 providers at once, or 8
  blocks in all, cool down Postmark for everyone. Late reports don't count, the cycle repeats, and the
  numbers, status and *End now* are on Email & SMS settings (audited). 13 new tests.

## 2026-12-06

### Added
- **Email domain rules, managed from the dashboard.** New misspelt domains keep turning up in hard bounces
  (today `gemail.com`), and each one used to need a code change and a deploy. Messaging → *Email domain
  rules* now lists them: Block (must fix) or Warn ("Did you mean …?"), with `*` for any letters
  (`*gmail.com` catches `12gmail.com`). It suggests domains from the last 30 days of hard bounces that no
  rule covers (one-click Block / Warn), has a "Test an address" box, and counts how often each rule caught
  an address. The old hard-coded lists (`KNOWN_TYPOS`, `PROBABLY_MEANT`) moved into the table, plus
  `gemail.com`. A rule that would catch a real domain like gmail.com is refused. 6 new tests.

### Changed
- **A bounced code email is now impossible to miss, and a full inbox waits before a new code.** On 5–6 Dec
  18 addresses bounced "inbox full" again and again (one 7 times): 16 had seen the message and simply
  pressed send again. Now a bounce opens a big "Error / ত্রুটি" popup (red bar, icon, large text, English
  and Bangla, one OK button) as well as the red line under the email field. For a full inbox the popup has
  a "How to free up space?" tip, and the same address can't get a new code for 4 minutes: the send
  button counts down ("Try again in 3:59"), and the server refuses it too (`inbox_full_wait`, 429 with
  `retry_after`). A different address works at once. Plain-words message reworded to put "delete some
  old emails first" first.
- **The code screen listens longer for a bounce.** 5 of 51 hard bounces arrived after the old 3-minute
  window. It now checks every 20 s for 2 minutes, then every minute up to 10 minutes, and at once when
  the student comes back to the page (e.g. from the Gmail app, where a background page's timers stop).

## 2026-12-05

### Added
- **The code screen says when the code email bounced.** A student who typed a non-existent address (14
  of 24 hard bounces on 3–5 Dec looked fine but didn't exist) or whose inbox is full used to wait for a
  code that never came. The form now checks a few times in the first 3 minutes
  (`/api/registration/email/status/`) and, on a hard or soft bounce, closes the code box and explains in
  plain English and Bangla ("this email address doesn't exist…", "this email inbox is full…"), never the
  server's technical reply. ISP blocks are not shown (the code is resent through the backup). 3 new tests.

### Added
- **A verification code Gmail blocked is resent through the backup service.** Postmark accepted these
  emails, and Gmail's block ("suspicious", 132 times on 3–5 Dec) came later by webhook, so the failover
  to the Gmail Workspace backup never ran and the student waited for a code that never came. Now the
  worker sends a new code for the same verification through the backup only, within a minute of the
  block (the form needs nothing new). Only once, only for the address's newest code with more than 2
  minutes left, never for the backup's own emails. The resent log shows `django-mail-backup` and links
  to the blocked one. Other bounces (e.g. inbox full) are not resent. 4 new tests.

### Changed
- **Stronger email checks on the registration form**, from Postmark's hard bounces of 3–5 Dec (9 of 24
  had a wrong domain, 1 an impossible Gmail name):
  - An address that can't be real is refused, even after "Keep this address": a known misspelling of a
    popular domain (`gamil.com`, `gmail.con`, …) or text after it (`gmail.compaulbd`). The form offers
    the corrected address.
  - `email.com` and `mail.com` now ask "Did you mean gmail.com?" (a warning; the address can be kept).
  - Gmail addresses must follow Gmail's rules: letters, numbers and dots only, at most 30.
  - A domain that doesn't exist in DNS is refused before a code is sent. A slow or failing DNS lookup
    never blocks registration; answers are cached for a day; popular domains aren't looked up.
  - 4 new tests.

## 2026-12-04

### Added
- **Confirmation emails that didn't arrive are logged and sent again.** Some students never got their
  registration confirmation because the receiving server bounced it for now (a full mailbox) or blocked
  it (Gmail: "suspicious due to the nature of the content"). Postmark reported these, but only hard
  bounces were recorded, so the confirmation still showed as "sent".
  - Postmark's temporary failures and blocks (SoftBounce, Blocked, SpamNotification, DMARCPolicy,
    SMTPApiError, Unknown) now mark the message **failed**, with the type and reason. The address is not
    suppressed. Transient (Postmark still trying) is still ignored, and a late failure report never undoes
    a delivery or a hard bounce.
  - A failed confirmation is sent again automatically, to the student's current address, 30 minutes,
    2 hours, 8 hours and 24 hours after each failure, then given up. Hard-bounced addresses and archived
    students are skipped. Each retry is its own message log, linked to the one before (`resend_of`). The
    retries run in `send_queued`, so the worker or the existing cron job runs them: no new job.
  - New page **Messaging → Undelivered confirmations**: every such incident of the last 30 days with
    each try, the reason, and how it ended, filterable by status. Admins who can send messages have
    **Resend now** (audit `messages.confirmation_resent`). 11 new tests.

### Changed
- **The verification code email carries no URL at all, and says what the code is for.** Gmail kept
  rejecting code emails sent through Postmark as "suspicious due to the nature of the content and/or
  the links" after the links were removed (#40).
  - No logo image: the header shows the text wordmark "WikiScholar" instead, so the image's address
    is gone too. Other emails keep the logo.
  - The subject carries the code: "Your WikiScholar verification code is 984465".
  - The text opens with "Use this code to complete your WikiScholar registration for {email}." (new
    `{email}` placeholder). Migration `registration 0012` puts the line in a customised code email
    saved before (replacing the old "Your WikiScholar verification code is:" opening, or at the top), and
    the code in its subject if that still reads the old default.
  - The code email's wording can't be saved with a web address in it (`https://`, `www.` or a domain
    with a path); email addresses are still allowed. A web address in wording saved before this is
    left out when sending.
  - DNS (outside the code): `registration.wikischolar.bd` had two DMARC records, which counts as none;
    they were merged into one. 2 new tests.

## 2026-12-03

### Added
- **Postmark message stream setting.** The Postmark server uses its own transactional stream
  (`wikischolar-registration-otp-a`), and Postmark's webhooks report only on their stream. Email & SMS
  settings now has a **Message stream** field (shown for Postmark, main and backup service) with the
  stream ID; blank means `outbound`, the server's default stream, so existing settings send as before.
  Migration `notifications 0012`. 1 new test.

### Fixed
- **The registration form survives Facebook's in-app browser restarting.** Students from Facebook ads
  switch to their email app to copy the code; the phone often stops Facebook meanwhile, and on return
  it opens the page as a new tab, which found no draft (it was kept in sessionStorage, one tab only), so
  the form was empty.
  - The draft is now kept in localStorage for 8 hours (as long as the session) and cleared after a
    successful registration. A draft saved the old way is still picked up once. No browser shows a
    permission prompt for this.
  - A code that was sent but not yet entered comes back: the code box reopens with the time left.
  - `verify-otp` accepts the right code even when the browser lost its session cookie, then adds the
    code to the new session. Only a code still waiting to be entered can be taken up this way, and wrong
    codes still count towards the lock. 3 new tests.

## 2026-12-02

### Added
- **Postmark (HTTPS API) email provider.** Verification codes sent through Brevo were soft-bouncing at
  Gmail in bursts (up to every Gmail code for an hour), so a Super Admin can now choose **Postmark** on
  Dashboard → Email & SMS settings:
  - Only the Postmark **Server API token** is needed (no username); a Brevo key pasted by mistake is rejected.
  - Sends over port 443 (`apps/notifications/backends.py`, `PostmarkApiBackend`) on the default `outbound`
    transactional stream with **open and link tracking off**, plain text plus the HTML email, and the Reply-to.
  - Postmark's own error is shown on a failed test or send (e.g. an unconfirmed From address).
  - **Delivery reports**: Postmark's Delivery and Bounce webhooks work on the existing
    `/notifications/webhook/email/?token=…` URL; hard bounces mark the message bounced, temporary ones are
    ignored (Postmark retries them).
  - Migration `notifications 0011` adds the choice (together with the bounced-emails table below). 3 new tests.
- **Bounced emails: no more email to an address that hard-bounced.** When the Postmark (or Brevo) webhook
  reports a hard bounce, usually a mistyped address or a mailbox that doesn't exist, the address goes on a
  suppression list (`EmailSuppression`, table `email_suppressions`, migration `notifications 0011`):
  - Every later email to it (verification code, confirmation, change notice, bulk) is not sent; its log shows
    "Not delivered" with "Not sent: this address hard-bounced on …". Temporary (soft) bounces are not listed.
  - The registration form refuses a bounced address before sending a code: "Emails to this address bounce
    back: it may be mistyped or may not exist…" (with Bangla).
  - New page **Messaging → Bounced emails** (anyone who can see Messages): search by address or WikiScholar ID,
    the provider's reason, the student. Admins can **Allow again** (audit log `messages.suppression_removed`).
  - 4 new tests.

## 2026-12-01 (3)

### Added
- **Backup email service: registration keeps working when the main email service is blocked.**
  On Dashboard → Email & SMS settings a Super Admin can save a second service (*Backup email service*).
  - **When it is used:** whenever the main service fails to send: an SMTP refusal such as Google's `550`
    (sending limit reached) or `421` (try again later), a refused login, a timeout or network error.
  - **What happens:** the same email is sent again through the backup at once, so the registrant still gets the
    verification code. If both services fail, the email is marked failed with both reasons.
  - **Rest:** after a failure the main service rests for 10 minutes (`WS_EMAIL_FAILOVER_REST_MINUTES`).
    Registration emails go straight to the backup, so nobody waits for a blocked service. Then the main service
    is tried again by itself, and one success ends the incident. While it rests, the main service is still tried
    as the last resort if the backup fails.
  - **Which emails:** verification codes, registration confirmations and change notices always. Bulk messages
    only when *Also use it for bulk messages* is ticked. It is off by default, so a large batch that hits the
    main service's limit can't use up the backup's daily quota that registration needs; those bulk messages are
    marked failed and can be resent from the batch page.
  - **Sender and replies:** emails sent by the backup use its own verified From address and the main service's
    Reply-to. The log row records `django-mail-backup`; Brevo delivery reports keep working.
  - **Dashboard:** a notice on Email & SMS settings and on the Overview while the main service is failing (its
    last answer, and when it is tried again), with *Try the main service again now*. Saving the main settings also
    ends the rest. Each service has its own *Send test* button, and tests never fail over.
  - **Safeguards:** the console can't be a backup, the backup can't be the main service's own account, and a
    cache outage only means the main service is tried first.
  - 27 new tests (370 in total). On the settings page, changing one form's provider no longer hides the other
    forms' notes.

### Upgrade notes
- New migration `notifications.0010_email_backup_service`: one new column on `email_settings`
  (`backup_for_bulk`, default false, added instantly). Azure runs it on deploy; on cPanel run `migrate` and
  `collectstatic --noinput`, then Restart.
- **Nothing changes until a backup service is saved and switched on.** To set it up: Dashboard → Email & SMS
  settings → *Backup email service* → save a different service or account from the main one → *Send test through
  backup* → tick *Use this service when the main email service fails*.
- Optional `.env` setting `WS_EMAIL_FAILOVER_REST_MINUTES` (default 10).

## 2026-12-01 (2)

### Changed
- **The verification code (OTP) email has no links at all.** Codes were soft-bouncing through Brevo; as an
  immediate measure the HTML part of the code email now has no `<a>` links: the footer keeps only
  "WikiScholar · A Wikimedia Bangladesh programme" (no website or contact link), and any address typed into
  its wording on Dashboard → System emails stays plain text. Other emails are unchanged. A system email
  opts out with `links=False` on its `SystemEmail` registration.
  - 1 new test, 1 extended.

## 2026-12-01

### Changed
- **Emails: web addresses in the text become an "Open link" link instead of showing the address.**
  - Brevo rewrites links into its click-tracking address, so a link whose text showed one web address but
    pointed somewhere else looked like phishing to readers and spam filters. In the HTML part of every email
    (system emails and Messages) a typed address like `https://wikischolar.bd/...` now shows as "Open link".
    The plain-text part still shows the full address; email addresses are unchanged.
- **Email footer: the website link reads "Visit WikiScholar" instead of "wikischolar.bd".**
  - Brevo rewrites links into its click-tracking address, so a link whose text showed one web address
    but pointed somewhere else looked like phishing to readers and spam filters. Every email's footer
    now has the words "Visit WikiScholar" (still linking to `WS_SITE_URL`). The contact address is unchanged.

## 2026-11-23

### Changed
- **Registration form: "Have a question?" points to the WikiScholar 2027 page first.**
  - Families were emailing questions that the programme page already answers. The line under the form and on
    the success screen now reads "Have a question? Most answers are on the WikiScholar 2027 page. Still need
    help? Email info@wikischolar.bd", with a Bangla line.
  - The link is the new setting `WS_INFO_URL` (default `https://wikischolar.bd/wikischolar-2027/`), so a new
    programme year only needs a `.env` change. The confirmation email and the SMS are unchanged.
  - 1 new test.
### Added
- **Email the student about a change.** The dashboard's student editor has an **Email the student about this
  change** box, unticked by default, just above *Save changes*. When ticked and something changed:
  - **What the student gets:** the new **Registration details changed** system email. It lists each change as
    "Class: Class 9 (was: Class 8)", with names rather than IDs (a table in the HTML email), then all their
    details as they are now.
  - **Editable:** a Super Admin can change the wording on Dashboard → System emails (`{changes}` is required).
  - **Address:** the email address as saved, so after an email correction the new address gets it and the old
    one does not.
  - **Not included:** the *Reason for change* (staff only).
  - **Nothing changed:** nothing is sent.
  - **Records:** a *Change notice* under the student's messages (new `notification_logs.kind` value `change`,
    migration `notifications.0009`) and an audit entry `student.notified`.
  - **If sending fails:** the edit is still saved, and the dashboard shows a warning with the reason.
  - `registration.services.update_student` now returns the list of changes instead of a count.
  - Tests: `tests/test_change_notice.py` (13 tests). Test count in the docs updated to 337.

## 2026-11-22

### Added
- **Statistics page** (Dashboard → Statistics, `/dashboard/stats/`), in the style of Google Analytics. Open to
  every role with `stats.view`, Organisers included.
  - **Date range:** Today, Yesterday, Last 7 / 28 / 30 / 90 days, This month, Last month, This year, All time,
    or custom dates. Registrations are grouped by day, week or month (Auto picks one from the length).
  - **Compare:** with the previous period, the same period last year, or custom dates. Every figure and
    breakdown row shows the other period's number and the change; the chart draws it as a dashed line.
  - **Filters:** region, district and class, applied to both periods.
  - **Breakdowns:** gender, class, region, top districts (thanas when one district is picked), guardian's
    relation (with the "other" relations typed in), who filled in the form, photo permission, email updates,
    how they heard, day of the week and hour of the day.
  - **Privacy:** counts only. Links into the student list (same period and filters) appear only for roles that
    can open it. School names are never shown.
  - Charts are SVG drawn on the server: no new libraries, and they work without JavaScript. The Overview links
    to the new page.
  - **Hour by hour:** a single day (Today, Yesterday or one custom date) is charted per hour, in Bangladesh time
    (UTC+6), to show when in the day people register. Today's line stops at the current hour. The compare
    options work here too: the previous day, the same day last year, or any other day. The headline tiles then
    show the busiest hour and an hourly average. "Hour" can also be picked for ranges of up to 7 days.
  - 23 new tests (314 in total).

### Changed
- **Advanced search: "Guardian relation (typed, when “Other”)".** A new student field: the text a guardian types
  after choosing Relation = Other, for example "Guardian relation (typed, when “Other”) is husband". Matching
  ignores case. Before, the only option was "Guardian relation is any of Other", which lists every "Other"
  guardian.
  - On Statistics, each row of "“Other” relations typed in" now links to those students, using this condition
    and the page's period and filters (roles that can open the student list only).
  - 2 new tests.

### Fixed
- **Advanced search: text boxes missing for admins with an ad blocker.** With uBlock Origin, Adblock Plus or
  any blocker using EasyList, text conditions ("is", "contains", …) showed no box to type in, and with two or
  more groups the "Match ALL/ANY of these groups" line was hidden. EasyList hides any element with the class
  `adv-text` or `adv-top` on every site, and the query builder used those names. Its classes and ids now use
  `qb-…` ("query builder") instead of `adv-…`. Nothing else changes: the `adv` link parameter, old links and
  saved searches work as before.
  - A new test fails if a CSS class or id in the CSS, JS or templates starts with `adv` or is an ad-like word
    (`ad`, `ads`, `banner`, `sponsor`, …), so it can't happen again. 3 new tests.
- **Registration form: browser autofill turned off.**
  - "Student's full name" was marked as the device owner's own name, so the browser put the guardian's saved
    name there.
  - On shared phones and tablets, browsers offered earlier students' names, rolls, schools, phones and emails.
  - Now the form and every field have `autocomplete="off"`, and the inputs tell password managers (1Password,
    LastPass, Dashlane) to stay out. Only the 6-digit email code keeps `one-time-code`, so a phone can still
    fill it from the message that just arrived.
  - No field names, ids or API changes. 1 new test.
- **Registration form: guardian's name asked first, same name refused.**
  - Turning off autofill didn't help. In the 172 registrations after it went live, the student's name was still
    exactly the guardian's name in 9.9% of them, against 9.4% the week before. The cause was the layout: the
    guardian ticks "I am the guardian", and the very next box was "Student's full name".
  - Step 1 now asks "Your name (guardian)" first, then "Student's full name — not your own name"
    (also in Bangla), then the student's gender and the relation.
    The two name boxes have Bangla placeholders ("এখানে আপনার নাম (অভিভাবক) ইংরেজিতে লিখুন",
    "এখানে শিক্ষার্থীর নাম ইংরেজিতে লিখুন").
  - If the student's name is the same as the guardian's name (ignoring case, spaces and punctuation), step 1
    won't continue, and the server refuses it too, with an English and Bangla message. This applies only to the
    public form; admin edits are not affected.
  - Step 4 shows the student's name, the guardian's name, the school and the class to check before submitting,
    with a link back to change them.
  - The two name boxes use non-standard `autocomplete` tokens (`ws-student-name`, `ws-guardian-name`), which
    Chrome on Android doesn't map to the owner's saved name the way it sometimes did with `off`.
  - No field name or API changes. 4 new tests.

## 2026-11-18

### Added
- **Meta Pixel and Microsoft Clarity on the public form**, each on only when its ID is set
  (`WS_META_PIXEL_ID`, `WS_CLARITY_ID`). Both load from `templates/_analytics.html` on the public pages only,
  never the dashboard.
  - **Meta events:** `PageView` on every public page, `ViewContent` when the registration form opens, and
    `CompleteRegistration` once a registration is saved (in `register.js`, after the success screen shows).
  - **No personal data:** no advanced matching. Names, email addresses and phone numbers are never sent to
    Meta or Clarity.
  - **Clarity:** was pasted into `public_base.html` by hand on the server; it now lives in the repo.
  - 3 new tests (294 in total).

### Upgrade notes
- **Before `git pull` on the server:** discard the hand-made Clarity edit with
  `git checkout templates/public_base.html`.
- **Set in `.env`:** `WS_CLARITY_ID=yteui02fzf` and `WS_META_PIXEL_ID=2052258688818579`, then restart `web`.
  No migration.

## 2026-11-05

### Added
- **Organiser role (statistics only).** A Super Admin can create an admin with the role "Organiser (statistics
  only)" on Dashboard → Admins.
  - **What an Organiser sees:** only the Overview: totals, registrations per day, by region, top districts and
    "how they heard".
  - **What stays hidden:** no student records, names, contact details, school lists, messages or settings.
    The Overview hides its links and to-do notices for them, and every other dashboard page answers 403.
  - **Other roles:** unchanged; they keep the Overview through the new `stats.view` permission.
  - **Migration:** `core.0003_organiser_role` only records the new choice; it is a no-op in the database.
  - 5 new tests (291 in total).

### Changed
- **"Thana / Upazila"** (থানা / উপজেলা) instead of "Thana" on the registration form, the success summary and the
  confirmation email, since outside the city corporations the list's areas are upazilas. The picker title, the
  school box's "Choose the thana / upazila first" and the district-mismatch error say the same. The plain group
  is headed "Thanas & upazilas" · "থানা ও উপজেলা" (public form, dashboard, and the Group column of the
  district & thana list CSV). Labels only: no data, links or field names change; "Other thana (not listed)"
  keeps its name.

### Fixed
- **Place names are no longer machine-translated.** A guardian reported choosing Jatrabari and then seeing a
  different name. The live data (Jatrabari / যাত্রাবাড়ী) and the picker code are correct, and the saved
  registration holds the right thana. The likely cause is the browser's "Translate page" rewriting the chosen
  name. The pickers' chosen value and list, the region, the school suggestions, the WikiScholar ID and the
  success summary now carry `translate="no"`.
- 1 new test (286 in total).

### Upgrade notes
- The thana wording and translation fix need no migration and no settings (templates, scripts, wording).
- The Organiser role adds `core.0003_organiser_role`, which changes nothing in the database; Azure runs it on
  deploy. On cPanel: `migrate`, `collectstatic --noinput`, Restart.

## 2026-10-17

### Added
- **Photo permission checkbox** on the last step (Youth Safety Policy 4.5): "Under section 4.5 of the policy, I give
  permission for my child to be photographed at offline events." / "নীতিমালা ৪.৫ অনুচ্ছেদ অনুযায়ী অফলাইন ইভেন্টে
  আমার সন্তানের ছবি তোলার অনুমতি দিচ্ছি।" Optional (unticked by default), without saying so on the form.
  - **Storage:** `students.photo_consent` and `photo_consent_at` (when it was given). A DB check keeps the two
    together. Existing students: not given.
  - **Dashboard:**
    - Student page: "Photos at offline events: Permitted (date) / Not permitted".
    - Students filter: "Photos allowed at offline events"; also in advanced search.
    - CSV export: `photo_consent` and `photo_consent_at` columns.
    - Student editor: a checkbox to record a guardian giving or withdrawing permission later. The change is in
      the edit history, and the date is set or cleared.
  - 5 new tests (285 in total).

### Upgrade notes
- New migration `registration.0011_photo_consent` (adds the two columns and the check). It depends on
  `registration.0010` from the "check your email regularly" change, so that one must be merged first.
  Azure runs both on deploy; on cPanel run `migrate` and `collectstatic --noinput`.

## 2026-10-15

### Fixed
- **The advanced-search date test failed from 00:00 to 06:00 Dhaka time.**
  `test_text_choice_bool_and_number_operators` built "today" from the UTC datetime, which is still
  yesterday then. It now uses the Dhaka date (`timezone.localtime`). The search itself was already
  right: "Registered on" / "Added on" compare Dhaka days.
- **Schools → Export CSV: `added_on` is the Dhaka date.** A school added between 00:00 and 06:00
  Dhaka time showed the day before, so it disagreed with the "Added on" filter.
- New test: a student registered at 00:30 Dhaka time on 10 March is found by "Registered on
  10/03/2026", not 09/03/2026. Another pins the export's `added_on`. 3 new tests (278 in total).
- `PROJECT_GUIDE.md` §2 now says how to turn a datetime into a date (`timezone.localdate`, never
  `.date()`).
### Added
- **"Check your email regularly" reminder** (exam announcements are sent by email):
  - **Success page:** a highlighted note under the email/SMS line: "Check your email regularly. Exam
    announcements and other WikiScholar updates will be sent to this address. Also check your Spam/Junk folder
    from time to time." (with Bangla; printed too).
  - **Confirmation email:** "Please check this email address regularly: exam announcements and other WikiScholar
    updates will be sent here." (before "Questions?").
  - **Confirmation SMS:** "WikiScholar registration successful. Your ID: WS-2027-000001. Check your email
    regularly for exam announcements. Questions? Email info@wikischolar.bd" (149 of 160 characters; a too-long
    contact address is dropped, never the ID or the reminder).
  - 2 new tests (277 in total).

### Upgrade notes
- New data migration `registration.0010_exam_reminder_in_saved_email`: if the confirmation email was customised
  on Dashboard → System emails, the same line is added to the saved text (before the "Questions?" / contact line,
  or at the end; skipped if it already mentions exam announcements). Azure runs it on deploy; on cPanel run
  `migrate` and `collectstatic --noinput`.
- Only new registrations get the new texts.

## 2026-10-13

### Changed
- **Database backups are compressed with zstd** (`deploy/pg_backup.sh`, setting `COMPRESS`, default
  `zstd:9`): about 12% smaller than pg_dump's default gzip at the same speed. `zstd:19` is about 21%
  smaller but about 10x slower. Restoring is unchanged (`pg_restore` detects it; needs PostgreSQL 16+).

### Added
- **School & college institutions from the second BANBEIS sheet.**
  - `import_banbeis_schools` takes `--type "SCHOOL & COLLEGE"` to import only rows of that
    institute type (repeatable, ignores case). Other rows are counted as "other types left out".
  - New values: institute type *School & college* (and *College*), and education levels *Higher
    secondary*, *Degree (pass)*, *Degree (honours)*, *Masters* (`reference.0012`). They show up in
    advanced search and the exports.
  - The "School and College" sheet has 1,514 of them, all with a thana and none already listed.
- **Dhaka's New Market thana is back** (নিউ মার্কেট). It wasn't in the first sheet, so it had been
  retired, but 3 school & colleges are there. `reference.0013` restores the archived row; the seed now
  has 667 thanas.
- **Schools → Export CSV.** It downloads exactly the schools the list shows, across all pages,
  following the status, district and thana filters, the search box, an advanced search or a saved
  search.
  - Columns: id, EIIN, name, status, source, region, district, division, thana, post office,
    institute type, education level, management, MPO, institute for, geographical position, area
    status, email, number of students, date added.
  - Excel-friendly (UTF-8 with BOM). Audited as `schools.exported`, with the filter and the row
    count. Locally, all 19,720 schools export in about 3 s.
- **Students → Export CSV** (which already followed the advanced search) now includes the school's
  EIIN, management, education level, MPO, institute for and area status.
- 10 new tests (275 in total).

### Changed
- **District and thana are searchable pickers** instead of long dropdowns, on the registration form
  and in the dashboard.
  - **On a phone**, tapping the field opens a full-screen list with a search box on top. Typing a
    few letters in English or Bangla ("dha", "ঢাকা") narrows it.
  - **On a computer**, the same list opens as a panel under the field.
  - Rows are large, and the Bangla name shows on the right. The headings stay (Cantonments, "Not
    in the list"). When nothing matches, the form points to "Other thana (not listed)".
  - **Where:** dashboard student editor (district, thana, school), Add school, Set thana, and the
    Schools / Students / duplicates / import filters.
  - **How it works:** `static/js/picker.js` and `picker.css` upgrade any `<select data-picker>`.
    The select stays the real field, so nothing else changed and the form still works without
    JavaScript.

### Fixed
- **Bangla names of 12 thanas** that kept the Bangla of their old name. For example "Mirpur" showed
  "মিরপুর মডেল", "Uttara" showed "উত্তরা পূর্ব", and "Chittagong Port" showed only "বন্দর".
  Migration `reference.0011` corrects existing databases, and the seed is fixed too.
- 7 new tests (262 in total).

## 2026-10-12

### Added
- **The government's school list** (BANBEIS institution list, e-survey 2024: 19,718 schools).
  - `manage.py import_banbeis_schools FILE.xlsx [--dry-run]` loads it. Every row resolves to a thana
    through `data/thana_mapping.csv`.
  - Schools now carry their **EIIN** (6 digits, unique) and the government data: division, institute
    type, education level, management, MPO, institute for (co-education / girls / boys), geographical
    position, area status, post office and email. The sheet's spelling slips are cleaned up
    (CRISTIAN, SEPERATE, HAOR/BILL).
  - Existing schools are matched by EIIN, then by name in the same thana (keeping their students);
    the rest are added as verified "BANBEIS list" schools. Re-running changes nothing.
  - The school page shows the government data, and admins can edit it (audited). The Schools list
    has an EIIN column, and typing a 6-digit EIIN finds the school in the list search and the
    typeahead.
- **Advanced search** on the Students and Schools lists: conditions (field → operator → value) in
  groups, each matching ALL or ANY, and the groups combined with ALL or ANY.
  - Students can be searched by student, guardian, contact and place details, registration date,
    and their school's government data.
  - Schools can be searched by name, alias, status, source, number of students, place and
    government data.
  - The search is shown in plain English above the results. On Students, Export CSV, batches and
    *Message this group* follow it.
  - Only known fields and operators are accepted (no SQL from text). Limits apply, an invalid
    condition is left out with a notice, and a search stops after 5 seconds.
- **Saved searches, shared with every admin.**
  - Save the current conditions under a name, and run any saved search from the *Saved searches*
    dropdown or from **Students → Saved searches**. It always runs its latest version.
  - The admin who saved it (or a Super Admin) can update it with the current conditions, or delete
    it.
  - Audited, and archived rather than deleted.

- **`manage.py undo_school_import`** takes back a wrong school import. `--list` shows the 20 most
  recent imports (audit id, date, who, how many schools, verified/pending, and whether it was already
  undone). `undo_school_import ID --dry-run` lists what would be removed, and without `--dry-run` it asks you
  to type REMOVE (`--yes` skips the question). The import's schools are removed in the same way as a school
  page's *Remove school* (archived, so they can be restored from Schools → Removed). They leave the list,
  suggestions and duplicate checks, so the corrected file imports cleanly. Schools that students are
  linked to, or that other schools were merged into, are kept and listed with the reason. One
  `school.import_undone` audit entry records it. Works for schools imported without an area.
  4 new tests (218 in total).

### Changed
- **School names are stored in capitals**, whether a school comes from the public form, *Add
  school*, a rename, an import or a merge (existing names converted by `reference.0010`). What a
  student typed is still kept exactly as typed.
- **Districts and thanas now follow the government's list** (the BANBEIS institution list, e-survey
  2024). "Upazila / Area" is now **"Thana" / "থানা"** everywhere: the public form, the dashboard, the
  CSV import, emails and the code and database.
  - Districts use the government's spelling: Barishal, Bogura, Chattogram, Cumilla, Jashore,
    Khagrachhari, Maulvibazar, Netrakona, Norail. Three typos in the sheet are corrected to
    Brahmanbaria, Cox's Bazar and Chapainawabganj.
  - The thana list has 666 entries:
    - the sheet's 560 thanas, with names cleaned up ("Kaptai  Upazila" becomes "Kaptai");
    - the 11 upazilas created after the survey (Eidgaon, Matamuhuri, Bangra, …);
    - 31 cantonments;
    - one "Other thana (not listed)" per district.

    All have Bangla names, carried over from the old list.
  - City-corporation groups are gone. Cities are listed by their government thanas instead (e.g.
    Dhaka's Mirpur, Uttara Paschim).
  - 42 old city-corporation areas the government list doesn't have are retired. Their students and
    schools move to the sadar thana that covers them, or to "Other thana" where that isn't clear.
    `data/thana_mapping.csv` lists every old area, the thana that replaces it and why;
    `scripts/build_thana_seed.py` rebuilds the seed from the sheet.
- What keeps working from before the rename:
  - dashboard links with `?upazila=`;
  - saved batch filters;
  - CSV files headed `Upazila / Area`, `Upazila` or `Area`;
  - `{upazila}` in saved email wording.
- 4 new tests (222 in total).

### Upgrade notes
- **Back up the database first.** The migrations:
  - `reference.0006` and `registration.0009` rename the `upazilas` table to `thanas` and the
    `upazila_id` columns to `thana_id`, in place;
  - `reference.0007` renames the districts and swaps in the thana list (rows are renamed in place,
    so linked students and schools keep their links; retired rows are archived, not deleted);
  - `reference.0008` renames the generated index and constraint names.

  0007 can't be undone except by restoring the backup. It prints what it changed and writes one
  `reference.thanas_replaced` audit entry. On Azure they run on deploy; on cPanel run `migrate` and
  `collectstatic --noinput`.
- Then `reference.0009` (school government data), `reference.0010` (names in capitals) and
  `dashboard.0001` (saved searches) run.
- After deploying, copy the BANBEIS .xlsx to the server and run `manage.py import_banbeis_schools
  FILE.xlsx --dry-run`, then without `--dry-run` (on Azure: `dc exec web python manage.py …`, with the
  file inside the container, e.g. `docker compose cp`).
- 33 new tests (255 in total).

## 2026-10-09

### Changed
- **School suggestions start from the 3rd letter.** One or two letters matched almost every school, so the
  registration form and the dashboard's Add school box now wait for 3 letters, showing a hint until then
  ("Type at least 3 letters to see suggestions", with Bangla on the public form). The API returns no schools
  for a 1–2 character query; a request without a query (the student editor's list) is unchanged.

### Fixed
- **Messages about a school without an area.** They said "is already listed in ." or ", Gazipur". They now
  name the district: "already listed in Gazipur (area not known)" (Add school, *Set area*, restoring a
  school). Review duplicates shows each school's own area, and the import preview shows where an
  already-listed or similar school is.

## 2026-10-08

### Changed
- Registration step 2: shorter hint under the school box: "Start typing: approved schools in the district are
  suggested. If yours isn't listed, add it as new." (Bangla shortened to match). Behaviour unchanged.
### Added
- **Import schools without an upazila / area.** In Schools → Import CSV (and `import_schools`) the Upazila / Area
  cell may be blank, or the column left out; District and School name are still required, and a misspelt area
  is still an error. A school without an area belongs to its whole district until an admin sets it:
  - **Public form:** suggested from every area of the district, shown without an area label. A name typed in
    any area matches it instead of creating a pending duplicate.
  - **Duplicate checks:** the import, Add school and Review duplicates compare it with every school in the
    district.
  - **Merging:** allowed within the district. A kept school without an area takes the area of the duplicate.
  - **Dashboard:** "Not known" in the Schools list, an *Area not known* filter, *Set area* on the school page
    (audited; refused when that area already lists the name), and the student editor's school list includes
    such schools.
  - 10 new tests (212 in total).

### Upgrade notes
- New migration `reference.0005_school_area_optional` (makes `schools.upazila_id` nullable; no data changes).
  Azure runs it automatically on deploy; on cPanel run `migrate` and `collectstatic --noinput`.

### Fixed
- **Region names renamed in the dashboard reverted on every deploy.** The Azure web container runs
  `seed_reference` on each start, and it overwrote existing region (and district) names with the seed's.
  `seed_reference` now only adds missing regions/districts and never renames existing ones; the compose file
  runs it with the new `--if-empty` flag (skips when regions exist). The six renamed regions were restored on
  the live server from the audit log. 1 new test.

## 2026-10-07

### Fixed
- **Check MiM SMS balance** showed an empty "MiM SMS balance:" message: the live API returns the balance in
  `data[0].balance` (with `expair_Date`), not `responseResult`. It now shows e.g. "205.5 (valid until 26/01/2027)",
  still accepts the old `responseResult` shape, and reports a reply without a balance as an error.

### Added
- **Confirmation SMS** after registering, besides the confirmation email: "WikiScholar registration successful.
  Your ID: WS-2027-000001. Questions? Email info@wikischolar.bd" (98 of 160 characters, plain letters so it stays
  one SMS; the address is `WS_CONTACT_EMAIL`). Verification stays email-only. Sent after commit independently of
  the email; a failed SMS (gateway down, IP not whitelisted, unreadable credentials) is logged as Failed on the
  student page and never blocks registration. The success screen says an SMS was sent to the phone number.
  3 new tests (201 in total).

### Upgrade notes
- No migrations, no new settings. Real SMS need MiM SMS chosen in Dashboard → Email & SMS settings and the
  server's IP whitelisted in the MiM panel (without SMS settings the SMS only goes to the server log; with a
  non-whitelisted IP it is logged as Failed).

### Changed
- Git workflow: never push directly to `main` (the Azure VM runs `main`; merged code goes live at the next
  manual deploy); use a branch and a pull request (PROJECT_GUIDE "Source code and git").

## 2026-10-06

### Added (Azure deployment)
- **Production stack for one Linux VM behind Cloudflare** ([`docs/DEPLOY_AZURE.md`](docs/DEPLOY_AZURE.md)):
  `docker-compose.prod.yml` (only Caddy publishes ports; gunicorn `gthread`; PostgreSQL 16 tuned for
  8 GB; Redis as a bounded cache), `deploy/Caddyfile` (Cloudflare Origin certificate; trusts only
  Cloudflare IPs and replaces `X-Forwarded-For` with the verified visitor IP, so per-IP rate limits
  can't be dodged with a forged header) and `deploy/pg_backup.sh` (daily verified `pg_dump` to S3).
- Docker image: `collectstatic` now runs with DEBUG off, so static files really get hashed names
  and gzip/brotli copies; the `app` user has a home directory (needed by gunicorn 26).

### Changed
- This app's address is now **`registration.wikischolar.bd`** (was `register.wikischolar.bd`): the
  `WS_PUBLIC_URL` default and every `.env` template and guide.

### Changed (school suggestions)
- **School suggestions cover the whole district**, not just the chosen upazila / area: a student
  may attend a school in another upazila or thana of their district, and a school filed under a
  neighbouring area (e.g. a Sadar upazila next to a city thana) is now found. Each suggestion shows
  its area, so schools with the same name can be told apart, and schools in the student's own area
  rank first. A picked school may be in any area of the district; a typed (not picked) name is still
  matched only within the chosen area, and a new school is filed there.
- Dashboard: the student editor accepts a school anywhere in the student's district and always
  lists the current school (with its area if elsewhere), so saving other changes never switches it;
  the Add school typeahead searches the whole district and shows each school's area.
- API: `/api/reference/schools/?district=&upazila=&q=`; `?upazila=` alone still lists one area.

### Added
- **Cloudflare Turnstile (optional).** With `WS_TURNSTILE_SITE_KEY` and `WS_TURNSTILE_SECRET_KEY`
  set, a Turnstile check (usually invisible) appears above "Send verification code" and on the
  dashboard sign-in; the server verifies it with Cloudflare before sending a code or checking a
  password, and refuses if the check fails or Cloudflare can't be reached. The form resets the widget
  after each code (a token works once). Without the keys nothing changes. No new Python package.
  Setup: `docs/DEPLOY_CPANEL.md` → "Cloudflare Turnstile".
- **Change password** for every admin (sidebar link under your name): current password plus the new
  one twice, with the password rules shown; other sessions are signed out.
- **Super Admins can set a new password** for another admin (Admins page → "Set new password"),
  e.g. when someone forgets theirs. Both actions are audited; passwords are never logged.

### Changed
- The form's Section label says "(if any)" (Bangla "যদি থাকে") instead of "(optional)".
- Survey option "Banner" is now "Banner / leaflet etc." (ব্যানার / লিফলেট ইত্যাদি); stored value
  unchanged (`banner`), label-only migration `registration.0008`.

## 2026-10-05

### Added
- **Upazila / Area: city corporations, cantonments and "Other area".** After choosing a district the
  list now also holds the **thanas of the district's city corporation(s)** (metropolitan police
  thanas, Dhaka's split between Dhaka North and Dhaka South), the **cantonments**, and one
  **"Other area (not listed)"** per district, each under its own heading, before/after the upazilas
  (thanas, cantonments, upazilas, Other area). All 13 city corporations are covered (105 thanas; Bogura City
  Corporation was gazetted in May 2026); Mymensingh, Narayanganj, Cumilla and Bogura, which have no
  metropolitan police, appear as one option each. 31 cantonments. A hint
  explains it in English and Bangla. These are rows of the existing `upazilas` table with a new
  `group` / `group_bn` (blank = upazila), so students, schools, school search and the CSV import
  work as before. **Nine missing upazilas are added (503 now):** Shayestaganj
  (Habiganj, 2017), the five gazetted on 4 June 2026 (Mokamtola, Matamuhuri, Chandraganj, Ruhia, Bhully)
  and the three notified on 8 July 2026 (Fatikchhari North, Bangra, South Gafargaon). Migration `reference.0004` adds the new areas
  to an existing database from `data/reference_seed.json`; `seed_reference` loads them on a new one.
  A test checks the seed covers 503 upazilas, all 13 city corporations, the cantonments and an
  "Other area" in every district.
- Dashboard: area dropdowns are grouped the same way; the student page and filter say "Upazila /
  Area"; a new **Area type** filter (upazila / city-corporation thana / cantonment / Other area); the
  Overview warns when students chose "Other area"; a district's page shows each area's group and can
  add one with a group; the export has an `area_group` column; the school import accepts an
  "Upazila / Area" (or "Area") column and its location list includes thanas and cantonments.
- **Bangla beside every English text on the registration form**: labels, hints, step names,
  buttons, chips, dropdown options ("Class 8 · অষ্টম শ্রেণি", "Dhaka · ঢাকা") and every error or
  status message, in a smaller, quieter font so the page stays clean. Answers are still typed in
  English. Server and script messages get their Bangla from `apps/registration/bangla.py`; a test
  fails if a message has no translation.
- **Section** (optional) in step 2, with instructions: write it if the class has sections,
  otherwise leave it empty. Shown in the summary, the confirmation email (`{section}`), the
  dashboard (detail, edit) and the CSV export.
- **"How did you hear about WikiScholar?"** dropdown (required) in step 4: Social media, Google or
  YouTube ad, Notice on Wikipedia, Teacher or school announcement, Banner, Wikipedia volunteers
  came to our school, Somewhere else. Stored as `students.heard_from` (DB check), shown on the
  student page, exported, and counted on the dashboard Overview.
- **HTML emails.** Every email (OTP, confirmation, bulk messages, test emails) now goes out as a
  designed HTML email (logo, card, footer) together with the plain text. The OTP code sits in a
  large box, the WikiScholar ID is highlighted and the registration details are a table. Admins
  still edit plain text; the System emails page previews the HTML version.
- **New logo and site icon**: the English logo in the form header, on the dashboard sidebar,
  sign-in page and emails (the Bangla logo is kept in `docs/brand/`); favicon and app icons on every
  page (`/favicon.ico` too). Originals in `docs/brand/`.
- `WS_PUBLIC_URL` (default `https://register.wikischolar.bd`): this app's address, used for the
  logo in emails.

### Changed
- Guardian declaration: "I am the **guardian** of the student named below…" (was "guardian
  (parent)"); the note above it says "guardian" too.
- **Class roll accepts numbers only**: Bangla digits become 0–9, anything else is dropped as you
  type with a note, and the server refuses it ("Write the class roll in numbers only"). Admin
  edits follow the same rule.
- Youth Safety Policy link: **`https://wikischolar.bd/youth-policy`** (`WS_POLICY_URL` default and
  both env templates). A server whose `.env` sets the old URL must be updated.
- **Dashboard sidebar grouped into collapsible sections**: Overview; Students (All students,
  Archived records); Schools & places (Schools, Duplicate schools, Regions & districts); Messaging
  (Messages, System emails, Email & SMS settings); Administration (Admins, Audit log). The current
  page's group opens by itself. `register_nav(..., group=…)`.
- The OTP email's default text puts the code on its own line.
- `docs/schema.sql` regenerated (it was missing tables added since September).

### Added (success screen)
- **Print / Save as PDF** button on the success screen. It opens the browser's print dialog
  (where "Save as PDF" is offered, on phones too); a print stylesheet prints just the logo and the
  registration card, and the file name defaults to "WikiScholar registration WS-…". The summary now
  shows **Registered on** (dd/mm/yyyy).

### Fixed (form design review)
- The success screen's "← Back to wikischolar.bd" button was broken (a link holding the stacked
  Bangla line); every `.btn` is now an inline-flex box, so links and buttons look the same.
- The success card and the HTML emails lost their coloured top strip: the card now has a check-mark
  heading and the ID in a quiet panel; emails are a plain white card under the logo.
- The guardian relation chip "Other" showed the Bangla for "Somewhere else"; each choice list now has
  its own translations.
- Opening a step (or restoring a draft) drew a thick yellow focus box around the step heading.
- Step 2 reads in order: district and region, upazila / area, school, class with section, roll with
  student ID; the section and roll hints sit under their pair of fields instead of in a narrow column.
- All dropdowns start with the same "Choose · বেছে নিন"; the school box's placeholder is short enough
  not to be cut off; the student-ID Bangla label fits on one line so the roll and ID boxes line up.
- Bangla second lines are never smaller than about 13px (hints, errors and the header were ~12px).
- Guardian name and relation take the full width, so the relation chips sit on one line.
- The success screen uses the full width and the WikiScholar ID no longer breaks across two lines.

### Removed
- **Date of birth**, everywhere: the form, the server, the summary, the confirmation email
  (`{date_of_birth}` placeholder; lines using it in a customised email are removed by migration
  `registration.0007`), the dashboard detail/edit pages and the CSV export. Migration
  `registration.0006` **drops the column and its stored values**: back up before migrating.

## 2026-10-03

### Changed
- **Dates are British style (dd/mm/yyyy) and look the same on every browser and phone.** The
  registration form's date of birth, the dashboard's student editor and the "Registered between"
  filter no longer use the browser's own date picker (which differs per phone and shows US order
  on some). Each is now a text box (number keypad on phones, slashes added while typing, Bangla
  digits accepted) with a calendar button that opens Air Datepicker 3.6.0 (MIT, vendored in
  `static/vendor/air-datepicker/`). The birth-date calendar starts on a year grid.
- The server reads dd/mm/yyyy (`apps.core.utils.parse_date`, `BritishDateField`) and still accepts
  yyyy-mm-dd, so old dashboard links keep working. A wrong date gets "Enter the date as dd/mm/yyyy,
  for example 14/03/2012."
- The registration summary and confirmation email show the date of birth as dd/mm/yyyy
  (`{date_of_birth}` placeholder). CSV exports keep yyyy-mm-dd.
- Registration step 2: the label is now **"Student ID (SID) (if any)"** and the hint below says "Fill in at
  least one. If the school hasn't given the student an ID, the class roll is enough.", so students
  without an SID aren't held up looking for one.
- Registration step 3: **one clear next action**. "Send verification code" and then "Verify code" are the solid
  green buttons; "Next step" is hidden until the email is verified (the bar says "Verify your email to
  continue.") and then gets focus. Enter in the phone or email box sends the code instead of showing an
  error. Changing a verified email hides "Next step" again.
- Registration step 3: after "Send verification code" a **countdown** under the code box shows
  "Code expires in 9:59" (from `WS_OTP_TTL_MINUTES`), turning red in the last minute. At zero, "Verify
  code" is disabled, the message "This code has expired. Send a new one." appears and "Send a new code"
  is enabled at once. Verifying, or changing the email, removes the countdown.
- Dashboard **Schools: add and remove schools.** *Add school* (header button, also offered when a
  list is empty) replaces the small form that only appeared after picking a district. Choose district
  and upazila, then type the name: schools already listed in that upazila appear as you type (like
  the registration form, but including pending ones), and picking one opens it. The server refuses
  the same name or an alias in the upazila, and asks for confirmation when a name is as similar as
  the duplicate review would flag. Each school page has **Remove school** (with a reason), allowed
  only when no active students or merged schools point to it; removed schools are listed under
  *Removed* and can be restored. Removed schools no longer catch registrations through their
  aliases. 10 new tests (131 in total).
- Dashboard **Schools → Import CSV**: download the **template** (headings *District, Upazila, School
  name*), fill in one school per row, and upload it. A separate **district & upazila list** (all
  districts or one, English and Bangla) gives the spellings the import recognises. A
  **preview** shows what happens to each row (will be added / similar to a listed school, added only
  if ticked / already listed / repeated in the file / error with the reason) and nothing is saved
  until you confirm. Schools can be added as verified or pending. `manage.py import_schools` now
  uses the same checks (it also catches aliases and reports each bad row). 8 new tests (139 in total).
- Dashboard **Students**: a **"Hide filters"** button next to Export CSV folds the filter panel away so
  the list uses the full width. While hidden it reads "Show filters (2 on)", counting the filters that
  narrow the list (not sort or batching). The choice is remembered in that browser. 1 new test (122 in total).

## 2026-09-25

### Added
- `docs/CHAT_SUMMARY.md`: summary of the development chats (requests, decisions, deployment lessons), without secrets.

## 2026-09-24 (fifth update)

### Added
- **Email already registered** warning: "Send verification code" refuses an address that an active student already
  uses ("This email address is already registered for another student. Please use a different email address.",
  HTTP 409, no code sent). Re-checked on submit (two tabs); archived students free their address. Checked after
  the rate limit, so the form can't be used to probe many addresses quickly. 3 new tests (118 in total).

### Upgrade notes
- No migrations. Upload, `collectstatic --noinput`, Restart.

## 2026-09-24 (fourth update)

### Changed
- **Guardian declaration is required** (Youth Safety Policy): the checkbox is mandatory in the browser and on the
  server; the "leave unticked if you are the student" text is gone; the section explains the policy and the
  guardian-name field reads "Guardian's name (your name)". Existing registrations keep `filled_by = student`.
- **New header design**: slim white bar, logo 44 px high (36 px on phones), "A Wikimedia Bangladesh programme"
  and a pill-shaped "← Back to wikischolar.bd" button, all on one centre line; the logo has fixed width/height
  attributes so it stays small even before the CSS loads.
- Static files get **content-hashed names** (`apps/core/storage.py`, WhiteNoise manifest storage): browsers load
  new CSS/JS immediately after an update. If `collectstatic` is forgotten, the page falls back to the plain file
  name instead of an error.

### Fixed
- System emails page: the subject box (and other form rows) stretched to the height of the preview column.
- The logo appeared huge on the live site because browsers kept the old cached stylesheet (see above).

### Added
- The code is in a **private GitHub repository** (see PROJECT_GUIDE "Source code and git"); `.gitignore` extended
  (zips, logs, `.claude/`, `.env.bak`) and `.gitattributes` added (LF line endings).

### Upgrade notes
- No migrations. Run `collectstatic --noinput` (required from now on after every upload), then Restart.

## 2026-09-24 (third update)

### Added
- **Guardian declaration** at the start of the form (first optional; required since the fourth update): "I am the guardian (parent) of the student
  named below, and I am filling in this form on their behalf." Stored as `students.filled_by` (`student` /
  `guardian`) and `guardian_declared_at` (DB check keeps them consistent); shown in the success summary,
  the confirmation email and the student page; Students filter "Form filled in by"; exported in the CSV.
- **System emails** page (Super Admin, Dashboard → System emails): edit the subject and text of the OTP email and
  the registration confirmation with placeholders; required/unknown placeholders are checked; preview with sample
  data; "Send test to me"; "Reset to default" (no delete); all changes audited (`email_templates` table).
- System email registry (`notifications.services.register_system_email`), so future modules can make their own
  emails editable the same way; registration's defaults live in `apps/registration/emails.py`.
- `tests/test_system_emails.py` (13 tests; 115 in total).

### Changed
- OTP and confirmation emails are built from the registry instead of `templates/registration/email/*.txt`
  (removed). Default wording unchanged, plus a "Form filled in by" line in the confirmation.

### Not changed (checked)
- The **Brevo HTTPS API** email option that fixed sending on the live server is intact; the provider saved on
  the server is not touched by uploads.

### Upgrade notes
- New migrations `registration.0005_guardian_declaration` and `notifications.0008_email_templates`: run
  `migrate`. New CSS/JS: run `collectstatic --noinput`. No new packages, no new `.env` settings.

## 2026-09-24 (second update)

### Added
- **Logo** in the public header and on the dashboard sign-in (`static/img/wikischolar-logo.png`, also the favicon).
- **"Back to wikischolar.bd"** link in the header and on the success screen (`WS_SITE_URL`).
- Email step: the code is sent **by email only**; students are told to check **Spam/Junk**.
- **Named message batches** (name required, English); Messages list search by name/code/subject, channel
  filter, "only batches with undelivered messages", per-status counts.
- Batch page: recipient filter incl. **Not delivered** (failed or bounced), recipient search, **recipients CSV**
  (audited), "Show these students", "Send the remaining N now" with automatic continuation.
- Students → **Message history** filter: received / not sent yet / not delivered, for any batch.
- **Brevo delivery webhook** support (`/notifications/webhook/email/?token=`): delivered / bounced per message;
  the Brevo API's own `messageId` is stored so webhooks can match.
- Settings `WS_REPLY_TO`, `WS_SITE_URL`, `WS_INLINE_DISPATCH_SECONDS`, `DB_DISABLE_SERVER_SIDE_CURSORS`.
- `tests/test_messaging.py` (30 tests; 102 in total).

### Changed
- **Reply-to on every email** (OTP, confirmation, bulk, test): Email settings' Reply-to, pre-filled with
  `info@wikischolar.bd`; blank falls back to `WS_REPLY_TO`.
- Public school typeahead suggests **approved (verified) schools only**; the dashboard editor still lists pending.
- Bulk sending is chunked (`WS_INLINE_DISPATCH_SECONDS`) and claims each message with `SKIP LOCKED`, so the
  browser, the button and `send_queued` never send twice; `dispatch_batch` returns how many are still queued.
- Compose explains when there are 0 recipients (nobody opted in) and keeps typed text when switching channel.

### Fixed
- **Bulk email failing while OTP worked** (reported from the cPanel install; the server's exact error wasn't
  captured, so every cause found in the bulk path was fixed): bulk sending held a server-side cursor open,
  which pooled database connections (Neon `-pooler`) reject, so server-side cursors are now off automatically
  for pooled hosts and sending no longer depends on them; message text containing `{` or `}` crashed
  rendering; a request timeout mid-send left the batch stuck on "Sending"; provider errors
  (e.g. `535 Authentication failed`) are now shown with a hint.

### Upgrade notes
- New migration `notifications.0007_batch_name`: run `migrate`. New static files (logo, CSS, JS): run
  `collectstatic --noinput`. No new Python packages.
- Optional `.env` additions: `WS_REPLY_TO`, `WS_SITE_URL`, `WS_CONTACT_EMAIL=info@wikischolar.bd`, and
  `NOTIFY_WEBHOOK_TOKEN` for the Brevo webhook.

## 2026-09-24

### Added
- **Brevo HTTPS API** email provider (`apps/notifications/backends.py`): sends over port 443 for hosts
  that block outgoing SMTP; uses a Brevo API key (`xkeysib-…`), no username. Rejects an SMTP key by mistake.
- **Reply-to address** in Email settings: used by every email (SMTP and Brevo API).
- `manage.py check_host` also checks that migrations are applied, the cache works and the cache table exists.
- 500 errors are logged with tracebacks to stderr (`stderr.log` on cPanel), even with debug off.
- `scripts/build_cpanel_zip.py`: builds `dist/wikischolar-cpanel.zip` without local or secret files.
- `PROJECT_GUIDE.md` (handover + AI prompting guide) and this changelog.

### Changed
- `check_host` requires **PostgreSQL 13+** (what Django 5.1 actually needs) and points to the
  external-PostgreSQL route when the host's is too old.
- `docs/cpanel.env.example`: console email until the dashboard is configured, external database
  (Neon) block, explicit "no Redis".
- `.env.example` is marked **Docker only**.
- `docs/DEPLOY_CPANEL.md`: external PostgreSQL section, exact virtualenv command, order of commands,
  troubleshooting for every error met during the first cPanel install.
- Roadmap: implementation status, update notes, and "Built after the original spec".

## 2026-09-23

### Added
- **MiM SMS** provider (API v2, transactional `/V2/SMS`), SMS credentials on the dashboard, test SMS,
  balance check; delivery-report call wrapped (`delivery_status`) but not polled yet.
- **Email & SMS settings** page (Super Admin): Brevo SMTP, Google Mail, other SMTP, console; secrets
  encrypted with `WS_CREDENTIALS_KEY`; test email; warnings when mail isn't really delivered.
- **Student batches** on the Students page: split the filtered list into batches of N; per-batch view,
  CSV and message.
- Guardian relation **"Other"** requires a typed relation (`guardian_relation_other`).
- **Instant email typo hint** (`/api/registration/email/check/`), including missing or wrong dots.
- **Draft + history** on the public form: Back (form or browser) and reload never lose answers.
- `find_non_english` command; `check_host` command; `passenger_wsgi.py`; `.env` loading; database cache
  option (`DJANGO_CACHE=db`); `docs/DEPLOY_CPANEL.md`.

### Changed
- Public form, messages and emails in **English**; all stored free text must be English.
- Classes limited to **6–10** (form + DB constraint, `NOT VALID` so older rows are kept).
- Student IDs use the programme year: `WS-2027-000001` (`WS_ID_YEAR`).

### Fixed
- "Oldest first" ordering broke ties the wrong way (affected batch membership).

## Phase 1 MVP (before 2026-09-23)
Registration form with email OTP, reference data (regions, districts, upazilas, schools with trigram
matching and merge), admin dashboard (filters, edit history, archive/restore, CSV export, audit log,
admins), bulk email/SMS with batches and delivery status, Docker setup. Built from
[`WikiScholar Registration & Database Platform — Complete Roadmap.md`](WikiScholar%20Registration%20%26%20Database%20Platform%20%E2%80%94%20Complete%20Roadmap.md).
