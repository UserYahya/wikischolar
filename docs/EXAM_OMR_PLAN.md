# WikiScholar Exam & OMR System: plan for the 2027 in-person rounds

**Status:** draft 2 for the organising committee. Written 6 December 2026 and revised the same day after a review from seven angles (section 19.4).

> **What was decided and built after this draft (6 December 2026).** The head of the exam and
> evaluation team decided: **no subdomain** (the system is the `apps/exams` module of the
> registration site, under Dashboard → Exams), and **two roles only**: the existing **Super Admin**
> is the exam admin, and a new **Examiner** role replaces "organiser" (an *Organiser (statistics
> only)* role already existed). A first version is built on those lines; `PROJECT_GUIDE.md`
> section 2 (*Exams*) describes exactly what it does. Where it differs from this plan: the answer
> key is uploaded with the questions and is **locked by the server until the exam's end time**
> (not typed in afterwards by two admins); sign-in is the site's normal one (no authenticator app
> yet); ties share a rank. **Sets were added on 9 December 2026** (item A18 of this plan, brought
> forward): 1–4 sets per exam with the questions in a different order, a set code on the answer
> sheet, and each sheet marked only by its own set. The same day the head of the team decided that
> **attendance is taken on the Attendance page at the door of the hall** (present, with a guardian or
> not, who marked it and when; search by ID, name, or the guardian's phone or email) and that the
> printed register is for signatures in the room; neither carries the set. The handwritten fields of
> the sheet became boxes. **On 10 December 2026**, after the first four real photos of a test print:
> the sheets will be printed **in colour** (the light rose ink stays); the answer bubbles became
> **4.4 mm** (section 7.2 says 5 mm; sheets printed with 5 mm still read); everything a student
> reads is black and slightly larger, the logo is one solid black, the instructions speak
> impersonally ("…করতে হবে", "…করা যাবে না") and the field is called রোল / স্টুডেন্ট আইডি; the
> reader follows the printed rings on paper that is not flat (section 9.3 describes the first
> reader); the scan page takes the photo by itself when the four corner squares are in view and
> still; and a decision button on a sheet's page saves without loading the page again.
> The rest of this document is kept
> as written, as the reasoning and the list of what the committee still has to decide.
**Covers:** the six regional rounds (2 January to 6 February 2027) and the national final (8 May 2027). All dates are the provisional (সম্ভাব্য) ones on the project page.
**Priority order used for every choice in this plan:** security of papers, answer keys and children's data first; correct results second; speed third.

Contents: 1 Summary · 2 Requirements · 3 Toolforge or module · 4 Roles and access · 5 How one event runs · 6 Feature list · 7 Answer sheet · 8 Question paper and answer key · 9 Scanning and reading · 10 Results · 11 Security · 12 Privacy and child safety · 13 Technical design · 14 Exam-day operations · 15 Testing and acceptance · 16 Delivery plan · 17 Risks · 18 Decisions needed · 19 Evidence and sources

**Words used in this plan**

| Word | Meaning |
|---|---|
| Answer key | The list of correct answers for one paper. "Key" alone always means this. |
| Encryption secret | A long random value the server uses to lock stored data. Never called "key" here. |
| Authenticator app | A phone app (Google Authenticator, Aegis and others) that shows a new six-digit code every 30 seconds. Used as the second step of signing in. |
| Fingerprint | A short code calculated from a file (a hash). If one character of the file changes, the fingerprint changes. It proves later that a paper or a result list was not altered. |
| Late key | The answer key is not on the server during the exam. Two admins type it in after the paper ends. |
| Lead organiser | The one organiser of an event who presses Submit. A mark on an organiser for one event, not a third role. |
| Padma release | The smaller set of features needed for the first round on 2 January. |
| Verified mode | For the first round: every sheet is also marked by hand at headquarters before results are made final. |
| Register | The printed list of an event's candidates (ID, name, class, signature) used in the hall. The same people as the event's candidate list on screen. |
| Bench test, spike | A bench test tries the sheet on real phones in the office. The spike is the computer simulation already run for this plan (section 19.1). |
| Check digit | An extra digit calculated from an ID so that a mistyped ID is detected. |

---

## 1. Summary

### 1.1 Recommendation

Build the exam system as a **new module (`apps/exams`) inside the registration platform**, reached at its own address, **`exam.wikischolar.bd`**. Do **not** build it as a Toolforge tool at `ws-exam.toolforge.org`.

The short reason: Toolforge's own Terms of Use do not allow a tool to hold students' personal data, the platform is shared with thousands of other tools and has no uptime commitment (it was switched off for about 42 hours in October 2026), and a separate tool would need a new internet-facing API that hands out minors' records. Inside the registration platform the exam system already has the student records, the roles, the audit log and the backups it needs, and none of that data has to leave the server. Section 3 gives the full comparison and says what Toolforge can still be used for.

### 1.2 What will be built

1. **Events and people.** Admins create an event (for example the Padma regional round), set its times, load its candidate list from the registration database and assign organisers to it. An organiser sees only the events assigned to them, and only during the event's window.
2. **Answer sheet.** One print-ready OMR sheet PDF for every 2027 event. `WS-2027-` is pre-printed; the student writes and bubbles the last six digits. For 2027 the options (titles, number of questions, handwritten fields, instructions) are set once through a small settings form before the sheet is frozen on 20 December. A full designer with live preview is for the 2028 edition, because a sheet that is already printed cannot be redesigned.
3. **Question paper and answer key.** A plain black-and-white question paper is made from an Excel file of questions with the correct answer in a column. For the **regional rounds** this is done on an admin's own computer with a small tool, and the answers are typed into the system by two admins only after the paper ends (late key). The on-server version the brief describes (upload the Excel, answers locked until the end time) is built after the first round and is ready for the final. Section 1.5 explains why.
4. **Attendance.** A printed register and desk labels for the hall; organisers mark who is present, so the system knows exactly which sheets to expect.
5. **Phone scanner.** After the exam, organisers photograph the sheets with their phones in the browser. No app install. At the first round each photo goes straight to the server, which reads it in a second or two, so the venue needs a connection. The automatic scanner that reads on the phone and works without a connection is built in January and becomes the official method from the third round at the earliest, once it has passed its own test.
6. **Review and reconciliation.** Anything the reader is not sure about is shown to a person. Every present student must have exactly one sheet, or a recorded reason, before results can be submitted.
7. **Results.** Scores and ranks with each student's basic details from the registration database, provisional until two admins make them final. The lead organiser downloads the full list; a separate short list is made for the announcement.
8. **Oversight.** Every sensitive action is logged with who, when and what changed. Admins get alerts for role changes, key entry and resets of sign-in.

### 1.3 The three targets, stated honestly

| You asked for | What the plan commits to | Why it is worded this way |
|---|---|---|
| "Very quick: 100 scripts in 15 minutes" | **At Padma: all 100 sheets photographed on two phones within about 20 minutes of the counted stack reaching the scanning table, and checked provisional results about 75 minutes after the paper ends.** With the automatic scanner (round 3 at the earliest) the capture target is 15 minutes. | Capture is the quick part. Ten minutes go to collecting and counting the sheets before any scan, and the rest to the few sheets that need a human decision and to the check of prize-deciding sheets. The only controlled study found phone marking took 19 to 22 seconds a sheet end to end with one operator. Nothing has been timed on a real phone yet. |
| "0 error" | **No silent error is the aim.** A wrong answer or a wrong student should never pass without a flag. Sheets the reader is unsure about go to a person, counts must reconcile, and sheets that decide prizes and qualification are checked by two people. The test before go-live can show only that silent errors are rarer than about one answer and one ID per round; the full hand comparison at Padma measures the rest. | No reader, human or machine, is error-free on its own. In the same study one unreviewed phone pass left up to 7 sheets in 100 with a wrong item, and one manual marking pass left about 25 in 100. Zero error is approached by layers of checks, not by one perfect reader. |
| "Security is the priority" | At the regional rounds the paper and the answer key are never on the server before the exam ends, so there is nothing there to steal. Organisers can do nothing sensitive before the end. Every exam account signs in with an authenticator code. Every change to an ID, to attendance or to an answer keeps the photo as evidence and needs a second person. Becoming an Exam Admin needs a second admin's approval. | The most likely leaks are a stolen or shared password, an over-helpful insider, and a paper photographed at the printer, so the plan covers people and paper as well as software. Its limits are in section 11.6. |

### 1.4 The date problem

Today is Sunday 6 December. The first regional round (Padma) is on **Saturday 2 January 2027, 27 days away**. Between now and then there are about 17 working days for one developer, with the online round (19 December) and two public holidays inside them. The first draft of this plan asked for 35 features and 13 changes to the existing platform in that time. The review judged that unrealistic, and this draft agrees.

So the first round gets a **Padma release**: the smallest set that can run a round safely and produce a checked result (section 16).

- **Slice A (by Monday 14 December):** a test copy of the platform; the sheet designed, bench-tested on five phones and approved as a style frame; the server reader; a plain camera page; the review list.
- **Slice B (by Tuesday 22 December):** sheet frozen and sent to the press on 20 December. Exam address, accounts with authenticator sign-in, events, candidates, consent record, printed register, attendance, the paper tool, late-key entry, scoring, results and exports. **With A and B alone a round can be scored**, though not on the day: photos go in through the Slice A page and an admin sorts out the problem sheets afterwards.
- **Slice C (by Sunday 27 December):** the organiser's exam-day flow: guided photo capture, exceptions, ID correction, review queue, reconciliation and name check; then the second pass on a second phone, the on-screen check of prize-deciding sheets, typed entry for a damaged sheet, key warning and key correction, and the operators' card. Section 16.1 lists what is cut first, and what replaces it by hand, if this slice runs short.
- **Go or no-go on Wednesday 30 December** against written gates (section 15.4), decided by a named person. If the gates fail, Padma still runs on the same printed sheets and is marked by the fallback path (section 14.4), without same-day results. The invitation should already say "results on the day if possible, otherwise within three days", so a no-go needs no new message to families.

Even this smaller release is tight: it is still 39 lines of the feature tables, though the heaviest ones are gone. Section 17 still rates "not ready by 2 January" as **high**.

Padma runs in **verified mode** whatever happens: results are announced as provisional only after two people have checked every prize and qualifying sheet, and before they are made final, headquarters marks every sheet of that round once more by hand and compares (about four person-hours). That comparison is the first real measurement of the reader on a whole round of real answers, and it decides how much hand-checking the later rounds need.

### 1.5 Where this plan departs from the brief

These are deliberate, and each is the committee's to accept or reverse.

| The brief said | The plan does | Why |
|---|---|---|
| Admin uploads the Excel with answers; answers stay hidden until the exam time expires | **Regional rounds:** the paper is made on an admin's computer and the answers are typed in by two admins after the paper ends. **Final:** upload with locked answers, as asked, built in January to April. | A key that is not on the server cannot be taken from it by a stolen password, a software fault or a compromised server. It is also the larger part of the work that does not fit before 2 January. The cost: two admins must be reachable at the end of each round, and the paper's safety rests on the people who handle the file (section 8.5). |
| OMR with customisation option for admin | Options set once in a settings form for 2027; full designer for 2028 | One PDF is used for the whole edition and it must be frozen by 20 December. |
| Organisers scan from their phones | Yes. At the first rounds the venue needs a connection; offline scanning follows from round 3 at the earliest | The offline reader on the phone is the hardest software in the plan and cannot be proven by 2 January. |
| Organiser sees and downloads results | Every assigned organiser sees results on screen; the **lead** downloads the full list | A spreadsheet of 100 children's scores on several personal phones cannot be recalled. |
| Two roles | Two roles, plus a "lead" mark on one organiser per event | Somebody has to be the one who submits. |
| 100 scripts in 15 minutes | About 20 minutes at Padma, 15 as the target afterwards; results at about 75 minutes | See 1.3. |
| Sheet in the website theme | Logo, typeface and layout follow the theme. The colour near the bubbles is rose or marigold, not the brand green | A camera sees the green as ink, so it cannot be printed near the bubbles (section 7.1). |

### 1.6 Decisions the committee needs to make this week

The full list is in section 18. The ones that block work now:

1. Approve the module approach and the address `exam.wikischolar.bd`.
2. Accept late key for the regional rounds (1.5), or say what should be dropped to build the upload-and-lock version first.
3. Black ballpoint pen or pencil for bubbling (the plan assumes **black ballpoint**, supplied at the venue).
4. The marking rule printed on the sheet (the plan assumes: **only a filled bubble counts; two filled bubbles in one question earn nothing; an answer cannot be changed**).
5. Maximum number of questions the 2027 sheet must hold (the plan assumes **100**, with events free to use fewer).
6. Guardian notice and consent for the exam stage: wording, how it is recorded, and what happens to a child without it (section 12.2). This needs a lawyer's view.
7. One person to get **two press quotes by 9 December**, each with a price and a guaranteed delivery date.
8. Who decides go or no-go on 30 December, and who is in the team that travels to every round.
9. Budget (section 16.3): one travelling kit, about Tk 17,000 to 27,000; a spare phone if no team member has a third suitable one, about Tk 10,000 to 15,000; pens; printing and the lawyer once quoted.

---

## 2. Requirements, and where each is answered

| # | Requirement (from the brief) | Answer | Section |
|---|---|---|---|
| R1 | Toolforge tool, or module in the registration system? | Module in the registration platform, own hostname. Toolforge only for a public, data-free page later. | 3 |
| R2 | Two roles: admin (full access, can assign admins and organisers) and organiser | Exam Admin and Organiser, added without touching the existing registration roles. One organiser per event is marked as lead. | 4 |
| R3 | Admin creates an event and assigns an organiser; the organiser scans and submits results | Event-scoped, time-boxed organiser access. | 4.3, 5 |
| R4 | OMR sheet in the website's theme, regular OMR format, with customisation for admins | Rose-and-black sheet matching the OMR card in the site's hero art; classic timing marks; options set once in a settings form for 2027, full designer for 2028. | 7 |
| R5 | High-quality print-ready PDF; one PDF for all 2027 events | Vector PDF, fonts embedded, two inks, versioned and frozen for the edition. | 7.5, 7.6 |
| R6 | `WS-2027-` pre-filled; student fills the rest | Prefix printed; six boxes and six bubble columns. | 7.2 |
| R7 | Handwritten fields (name, school, roll, SID…) to verify a wrongly bubbled ID | Fields on the sheet; their photo crop is shown beside the registered details whenever an ID is in doubt. | 7.2, 9.6 |
| R8 | Admin uploads Excel questions with a correct-answer column | One Excel template and one set of strict checks. Regional rounds: read by the paper tool on an admin's computer. Final: uploaded to the server. | 8.1, 8.6 |
| R9 | Printable question paper, black and white, no fancy design | Plain B&W PDF generated from the upload. | 8.3 |
| R10 | Correct answers hidden until the exam time set by admins has passed | Regional rounds: the key is not on the server at all until two admins type it in after the end (late key). Final: key encrypted, masked for everyone, never sent to a browser or phone, used only by the server after the end. | 8.4, 8.6, 11.5 |
| R11 | Organisers scan answer scripts from their phones after the exam | Browser scanner, no install. First rounds: each photo goes to the server, so the venue needs a connection. Offline automatic scanner from round 3 at the earliest. | 9 |
| R12 | Smooth, zero error, quick: 100 scripts in 15 minutes | Two phones working as a line, layered checks. About 20 minutes for 100 sheets at Padma; 15 is the target with the automatic scanner. | 1.3, 9, 14 |
| R13 | Organiser can edit the WS ID during scanning | Yes, with a search of the event's register, the handwritten crop as evidence, and a second person's confirmation before Submit. | 9.6 |
| R14 | Organiser sees results after completion; downloadable; with basic student information from registration | Results screen for every assigned organiser; full download for the lead, with ID, name, class, school, district, score, rank. | 10 |
| R15 | Security is the priority | Threat model and controls. | 11 |

---

## 3. Where it should live: Toolforge or the registration platform

### 3.1 The three options

- **A. Module in the registration platform (recommended).** A new Django app, `apps/exams`, in the existing modular monolith on the organisation's own server, with its own hostname.
- **B. Separate Toolforge tool** at `ws-exam.toolforge.org` that pulls student data from the registration database through an API.
- **C. Separate application on the organisation's own server** with its own database, linked to registration by an API.

### 3.2 Comparison

| Question | A. Module | B. Toolforge tool | C. Separate app, own server |
|---|---|---|---|
| May it hold students' names, schools, IDs, scores and sheet photos? | Yes. Same controller, same server, same privacy policy. | **No.** Toolforge terms limit tools to user-agent data and OAuth usernames and emails (Terms of Use §7.2). | Yes. |
| Who else can technically read the data? | Server administrators of the organisation, and the companies it already uses for registration data: the cloud host, Cloudflare (which carries the traffic) and the backup storage (12.3). | Wikimedia Foundation staff, volunteer Toolforge roots, co-maintainers; files are world-readable by default. A flaw disclosed on 19 October 2026 let any tool reach another tool's secrets. | Server administrators of the organisation. |
| Is it there on exam Saturdays? | No guarantee either, but in the organisation's own hands: deploy freeze, tested backups, own on-call. | No SLA; best-effort support; all of Toolforge was offline about 42 hours on 20 to 22 October 2026. | Same as A. |
| How does it get student details? | A database join inside one system. | A **new public API** that returns minors' data, plus an API secret stored on Toolforge. | A new API between two systems. |
| Roles, audit log, real client IP, backups | Reused. | All rebuilt; Toolforge hides visitors' IP addresses, so no IP in the audit log and no per-IP sign-in limits. | All rebuilt. |
| Database | PostgreSQL 16, same as now. | Shared MariaDB with no offline backups; code would need porting. | A second PostgreSQL to run and back up. |
| Code must be public? | Organisation's choice. | Yes, by rule (fine for the reader engine, but no control may rely on secrecy). | Organisation's choice. |
| Own domain | Yes. | No, custom domains are not possible. | Yes. |
| Work before 2 January | Lowest: only the exam features. | Highest: port to a new platform and build the API as well. | High: second deployment, second sign-in, API. |
| Extra cost | None. | None, but see the legal exposure below. | None, but double the operations work. |

### 3.3 Why not Toolforge

These points were checked against the primary sources on 6 December 2026 and then re-checked by a second pass (section 19):

1. **The terms do not allow the data.** The Wikimedia Cloud Services Terms of Use, §7.2, say a Toolforge tool may collect only user-agent information and OAuth-provided usernames and emails, and nothing else about people. Scores keyed to a WikiScholar ID and photos of answer sheets with handwritten names are personal data. One wording gap remains (the clause speaks of "End Users", and students are third parties), which only Wikimedia's cloud administrators or legal team can settle. There is no privacy-statement route for Toolforge as there is for Cloud VPS.
2. **It is a public, shared environment.** Files are world-readable unless every file is locked down by hand. Foundation staff and volunteer administrators hold root on every machine. The End User terms describe the environment as public, and say Toolforge projects follow the Foundation's 90-day data retention guideline.
3. **Tenant isolation has failed recently.** On 19 October 2026 the Cloud Services team disclosed that any tool could reach another tool's deploy token, jobs and logs, which could expose stored secrets. An answer key or an API secret stored there would have been readable by other tool maintainers.
4. **No uptime commitment on fixed exam dates.** There is no SLA. On 20 October 2026 all network access to Toolforge was switched off for security patching; tools came back about 42 hours later. The same on an exam Saturday would stop scanning outright.
5. **A split design opens a door into the children's database.** The registration platform has no API that returns student data today. Building one for a tool that lives on a shared platform, authenticated by a secret stored on that platform, adds exactly the kind of attack surface the registration system has avoided so far.
6. **Legal exposure.** The terms make the tool's operator indemnify the Foundation for third-party claims (§9.5) under California law (§9.4), and the data would sit in the United States. For a small organisation holding minors' data that is a real cost.
7. **Practical limits.** No custom domain, no trustworthy client IP, MariaDB instead of PostgreSQL, a per-IP rate limit shared across all tools (a whole venue shares one address), and a process by which an idle tool can be handed to another maintainer.

A Wikimedia Cloud VPS project is allowed to hold personal data with a published privacy statement, but it needs approval (emergency requests are not entertained), has no backups you can rely on, has the same third-party root access and US hosting, and came back from the October shutdown more slowly than Toolforge. It is not better than the organisation's own server.

### 3.4 Why not a separate application on the same server

Option C gives no security benefit that option A cannot have. It would duplicate sign-in, roles, audit logging, backups and deployment, and it would still need an API between the two halves. The modular monolith already gives the separation that matters: the exam module has its own tables, its own code folder and a narrow, read-only doorway into registration data (section 13.3). The project's own architecture rule is "new module = new app under `apps/`", and the roadmap already lists an exam module as Phase 2.

### 3.5 What option A has to get right

The exam module will share a server and a database with the registration data, so a mistake in it could reach further. The plan answers that with:

- **Its own origin.** `exam.wikischolar.bd` has its own cookies and storage, so a script problem on the registration dashboard cannot touch an exam session, and the scanner can run under a strict Content-Security-Policy that the older dashboard pages could not pass today. This holds only if the server keeps the two addresses apart, which it does not do today: exam pages must answer only on the exam address, a session must be tied to the address it was made on, and exam pages need their own template (13.3).
- **A sandboxed worker for photos.** Decoding images that come from phones happens in a separate container with no outbound network, a memory cap and a read-only file system, never in the web process. The worker is given no database login and none of the platform's secrets.
- **Least privilege.** Organisers get no registration permission. The exam module reads student data only through three small functions that return the basic fields.
- **A switch.** `EXAMS_ENABLED` turns the whole module off without a deployment.
- **No deployments on exam days,** and none from the Friday before each round (section 14.5).

### 3.6 What Toolforge can still be used for

If a Wikimedia-facing presence is wanted, make it one that holds **no data at all**:

- a public page at `ws-exam.toolforge.org` that explains the system and links (plain hyperlink, nothing embedded) to the real one;
- the **open-source OMR engine** (sheet generator and reader) with a demo that runs on made-up sheets, so other affiliates can reuse it;
- past question papers under a free licence, after each edition.

No sign-in, no uploads, no student IDs, no keys, no API secrets, and the production scanner is never served from there. Ask on the cloud mailing list first whether such a tool is in scope. This is a later, optional piece of work (after the final), and the engine is designed from the start so it can be published without any exam content (section 13.1).

Wikimedia sign-in (OAuth 2.0, identification only) could be offered to organisers in a later edition from the organisation's own domain. It cannot prove two-factor sign-in, so it would be a convenience, not a security control. It is out of scope for 2027.

---

## 4. Roles and access

### 4.1 Two roles

| Role | Who | In one sentence |
|---|---|---|
| **Exam Admin** | A few members of the exam and evaluation team | Full access to the exam module: events, sheet, papers, keys, people, results. Can propose other people as Exam Admins and create Organisers. |
| **Organiser** | The team that runs a round | Works only on the events they are assigned to, only in each event's window: attendance, scanning, review, results. |

One organiser of each event is marked as its **lead**. This is a mark on that person for that event, set and changed by an Exam Admin; it is not a third role. The lead is the only organiser who can press Submit and download the full results, and the lead opens the sealed papers with a second adult. If the lead falls ill, an Exam Admin moves the mark to another assigned organiser.

These are **exam roles, separate from the registration roles** (Viewer, Admin, Super Admin). One person can hold a registration role and an exam role, or only one of them. Most organisers will have no registration access at all. A registration Super Admin is **not** an Exam Admin automatically. They become one only by the same approved grant as anyone else (4.5). A Super Admin still controls the server's account settings, so a dishonest one remains a risk that software cannot fully remove; section 11.6 says what limits it.

Keep the number of Exam Admins small (three to five). The first two are created by a command on the server; every later one needs a second admin's approval.

### 4.2 Who can do what

| Action | Exam Admin | Organiser (own event only) |
|---|---|---|
| Create and edit events, set times | Yes | No |
| Move the end time | Later: yes. Earlier: only with a second admin | Lead: later only (a late start) |
| Load and freeze the candidate list | Yes | View, from exam day |
| Set the sheet's options; download the print PDF | Yes | No |
| Regional rounds: register the paper's fingerprint before the exam | Yes | No |
| Regional rounds: enter the answer key | Two admins, each on their own account, only after the paper has ended | **Never** |
| Final: upload questions; download the question paper | Only the named handlers of that paper, with their authenticator code (8.5) | **Never**, unless the committee allows local printing under decision 10 |
| See the answer key | After the paper has ended; every view is logged | **Never** |
| Create organiser accounts, assign and remove them from events, set the lead | Yes | No |
| Give or restore the Exam Admin role | Proposed by one admin, approved by a second; never their own | No |
| Mark attendance | Yes | Yes, on exam day until attendance closes |
| Change attendance after it has closed | Yes, with a reason | With a reason and a second person |
| Scan sheets | Yes | Yes, once the paper has ended and the lead has confirmed the count |
| Decide doubtful marks | Yes | Yes, but not on a sheet they scanned themselves when a third person is assigned |
| Change the ID read from a sheet | Yes | Yes, with evidence and a second person before Submit (section 9.6) |
| Type in a sheet that cannot be read | Yes | Two people, each typing separately (9.8) |
| Submit results | Yes | **Lead only**, when every check is green |
| See results of the event | Yes | Yes, after submission |
| Download the full results | Yes | **Lead only**, with their authenticator code |
| Download the announcement list | Yes | Lead |
| Make results final; correct a key; cancel a question; re-score | Two admins | No |
| Download the list for web publication | Yes | No |
| Read the audit log | Yes | No |

### 4.3 Event assignment

- An admin assigns one or more organisers to an event and marks one as lead.
- Access is **scoped**: every page and every request checks that the organiser is assigned to that event. Any other event returns "not found".
- Access is **time-boxed**. From seven days before, an organiser can see the event page, the number of candidates and the device check, but **no names**. Names appear when attendance opens on exam day. Scanning opens when the paper has ended. Everything closes when results are final plus 14 days, and the account is then switched off automatically unless it has another event.
- Organisers see the candidates' basic details for their event only: the field set fixed in section 13.3 (ID, name, class, section, school, roll, SID, district). They never see phone numbers, email addresses or guardian details.
- People with a relative or their own student in an event must not be assigned to it. The assignment screen asks the admin to confirm this.

### 4.4 Accounts and sign-in

About ten people need an exam account for the regional rounds, so the first version is simple and strict. Email invitations come later.

| Topic | Today in the platform | For the exam module |
|---|---|---|
| Creating an account | A Super Admin types a temporary password and shares it | **Padma release:** an Exam Admin creates the account and gives the person a one-time password in person or on a call; the system forces a new password at first sign-in. **January:** invitation link by email, valid 72 hours, used once. |
| Second step | None | **An authenticator app for every exam account**, admins and organisers alike, set up at first sign-in. Ten printed recovery codes, kept sealed. No emailed codes: current NIST and OWASP guidance advises against them, and with ten people an app for everyone is practical. |
| Extra check for sensitive actions | None | Entering or correcting a key, downloading the full results, approving a role grant and making results final ask for the person's authenticator code again if more than five minutes have passed. |
| Forgotten password | A Super Admin sets a new one | The "set password" button is **blocked for any account with an exam role**. Reset is by a command run on the server, or later by emailed link. A password reset never clears the authenticator. |
| Lost authenticator | Not applicable | Recovery codes first. Otherwise a reset that needs **two Exam Admins**, alerts all admins, and leaves the account unable to enter keys or approve anything for 24 hours. |
| Session | 8 hours, cannot be ended remotely | Exam Admin: 8 hours, with a 30-minute idle lock on key pages. Organiser: through the scan window, locking after 15 idle minutes outside active scanning and asking for the code again. An admin can **sign a person out everywhere** with one button (lost phone). |
| Failed sign-ins | 10 attempts per 15 minutes per IP address, successes counted too | Counted per account and per address, failures only, so a venue sharing one address cannot lock itself out; an account locks for 15 minutes after 8 wrong tries. |
| Where | `registration.wikischolar.bd/dashboard/` | `exam.wikischolar.bd`, a separate sign-in and a separate cookie. A session made on one address is refused on the other (13.3). |

Authenticator sign-in must be working **before the first event is created**. The platform's own documents already call admin 2FA "recommended before production". Authenticator secrets and recovery codes are stored encrypted in their own table, never on the accounts table, because the audit log copies that table's fields.

### 4.5 Two-person rules

One person alone must not be able to reveal a paper early or change who won. These actions need two people, each on their own account and device:

| Action | First person | Second person |
|---|---|---|
| Giving or restoring the Exam Admin role | An admin proposes | A second admin approves with their authenticator code; it takes effect only then, and every admin is emailed at once |
| Entering the answer key (regional rounds) | An admin types it after the end | A second admin types it again **without seeing the first**; the system accepts the key only when both match each other and the fingerprint registered before the exam |
| Confirming the answer key (final, uploaded key) | Admin who uploads | The named second handler types the key blind. One confirmation per key version; every attempt is logged and emailed to the other admins; the system says only "matches" or "does not match" until the paper has ended |
| Moving the end time earlier | Admin | A second admin approves |
| Opening sealed question papers at the venue | Lead organiser | A second adult; both sign the form |
| Changing the ID on a scanned sheet | Organiser | A second assigned organiser or the on-call admin confirms **before Submit**. Submit is refused while any ID change is unconfirmed |
| Changing attendance after it has closed | Organiser | A second person; the result row is marked and the change is listed for admin review |
| Recording "present, no sheet" or typing in a damaged sheet | Organiser | A second person (for typing: types it again separately) |
| Overriding a clearly read answer | Organiser | Always an admin |
| Checking prize and qualifying sheets | Two people, neither of whom scanned that sheet | |
| Correcting a key after the exam, cancelling a question, making results final | Admin | A second admin approves |
| Resetting someone's authenticator | Admin | A second admin approves |
| Running the deletion job at the end of the edition | Admin | A second admin present |

---

## 5. How one event runs

Times use S for the start and E for the actual end of the paper. This is the regional-round flow (late key).

| When | Who | What happens | What the system allows |
|---|---|---|---|
| Weeks before | Admin | Freezes the 2027 answer sheet; approves the press proof only after it reads correctly on the phones; orders the print run; runs the acceptance test | Sheet version frozen |
| After the previous round's results | Admin | Creates the event with its prize and qualifying places; loads candidates (for a regional round, the list of qualifiers by WikiScholar ID); freezes the list | Candidate list is a snapshot; later registration edits do not change who is on it |
| With the invitation | Admin | Sends the guardian notice and the consent slip; the invitation says "results on the day if possible, otherwise within three days" | |
| About a week before | The paper's named handlers | Make the question paper on an admin's computer with the paper tool; print, count and seal the packets; register the paper's fingerprint on the event | The server holds a fingerprint only: no questions, no answers |
| About a week before | Admin | Assigns organisers and the lead; prints the register and desk labels | Organisers see the event and the number of candidates, not names |
| Friday before | Named decider | Round gate (14.5): team, phones, kit, papers, key holders confirmed | |
| Day before | Organisers | Run the **device check** on each phone with the real-sheet test deck | Phone marked ready or not ready |
| Exam day, before S | Check-in staff | Check students in against the register; collect consent slips; seat by desk label; hand out sheets and black pens | Attendance open; scanning locked |
| S to S+15 | Invigilators | Read out the instructions; students fill one practice bubble, the name fields and the ID. Invigilators check each sheet's ID against the register with the student present and sign the sheet. A wrong ID in ink is not overwritten: the invigilator writes the correct digits in the office box and initials it | |
| S+30 | Lead | Attendance closes | Later changes need a reason and a second person |
| During the exam | Organisers | Set up the scanning table in the locked room | Scanner can be opened and tested on the deck; capture of real sheets is locked |
| E to E+10 | Invigilators, lead | Collect sheets in seat order; count used, spoiled and unused **before students leave**; two adults carry the envelope to the scanning room. The lead enters the count and confirms "all sheets collected" | Scanning unlocks when server time is past the scheduled end **and** the lead has confirmed |
| E to E+15 | Two admins (may be remote) | Each opens their sealed copy of the key and types it in | Key accepted when both entries match each other and the fingerprint |
| E+10 to E+30 | Two scanner operators | Operator A photographs each sheet and passes it to operator B, who photographs it again on the second phone. Doubtful sheets go to the exception tray | Server reads each photo and answers in a second or two; the two readings are compared |
| E+30 to E+45 | Organisers | Decide doubtful marks; fix ID problems; resolve count differences; run the name check (handwritten name beside registered name, about two seconds a sheet) | Review queue; reconciliation screen; name-check gallery |
| E+45 to E+65 | Two people who did not scan | Check every prize and qualifying sheet, every tie at the cut-off and every sheet that could still reach the cut-off, on screen against the photo with the read marks drawn on it. The paper sheet is pulled only if they disagree | Rank-critical checklist |
| E+65 to E+75 | On-call admin, then lead | Admin looks at the key warning (any question where the strongest candidates mostly chose a different option from the key) and acknowledges it. Then the lead presses Submit | Submit is refused while a key warning is unacknowledged, an ID change is unconfirmed or a count does not match. Results become **provisional** |
| About E+75 | Lead | Announces prize winners and qualifiers only, from the announcement list (10.3). Re-check requests are taken on a paper form | Full list is never displayed or read out |
| Same day | Organisers | Seal sheets and registers in the envelope with the count and two signatures | Phones hold nothing once their photos are sent |
| Within 24 hours | Admin | Answers each re-check request after opening the photo | |
| Within the week | Admins | Review all ID edits, attendance changes and typed entries; at Padma, headquarters marks every sheet by hand and compares; two admins make results **final** | Final results locked with a fingerprint sent to the admins |
| Final + 14 days | System | Deletes the sheet photos; switches off organiser access | Deletion job, logged |

If the key warning points to a wrong key, results are not announced until the academic team has answered. Two admins then correct the entry or cancel the question and everyone is re-scored (10.5).

---

## 6. Feature list

Release: **Padma A, B or C** means needed for 2 January, in that slice (section 16.1). **Jan** means between the rounds, with its date. **Final** means built February to April for 8 May. **2028** means the next edition.

### 6.1 Admin

| ID | Feature | Release |
|---|---|---|
| A1 | Events: create, edit, venue, start and end, scan window, number of questions, marks rule, tie-break rule, **prize places and qualifying places**, status timeline | Padma B |
| A2 | Candidates: import by list of WikiScholar IDs (paste or file) or by filter; validation against registration; snapshot of the field set in 13.3; freeze and unfreeze with reason | Padma B |
| A3 | People: create organiser accounts, assign to events, set the lead, remove; propose and approve Exam Admins; sign a person out everywhere | Padma B. Invitation by email: Jan (by 16 Jan) |
| A4 | Authenticator sign-in for every exam account; extra check for sensitive actions; recovery codes; two-admin reset | Padma B |
| A5 | Answer sheet: fixed layout with a settings form (titles, number of questions, handwritten fields, instructions); print-ready PDF, specimen PDF, test-deck PDF; frozen version | Padma A. Full designer with live preview: 2028 |
| A6 | Question paper on the server: Excel template, upload, validation report, preview, draft and published versions, B&W PDF | Final |
| A7 | Answer key on the server: encrypted storage, masked display, blind confirmation by the second handler, release when the paper has ended; fingerprint of paper and key emailed to the admins at publishing | Final |
| A8 | Download tracking for papers held on the server: every download recorded; each PDF copy carries a small code that identifies the download | Final |
| A9 | Live event view: attendance count, scanned, flagged, verified, devices in use | Jan (by 23 Jan) |
| A10 | Results: provisional and final states, approval by two admins, fingerprint of the final list | Padma B (provisional). Final approval: Jan (by 6 Jan) |
| A11 | Key warning before Submit: any question where the top quarter of candidates mostly chose another option than the key; must be acknowledged by an admin | Padma C |
| A11b | Full question statistics: share correct per question, choices picked, blank rates | Jan (by 23 Jan) |
| A12 | Key correction by two admins: change one entry or cancel a question, then re-score everyone, with history | Padma C |
| A13 | Review of all manual ID changes, attendance changes after closing, typed entries and overrides, with the photo evidence | Jan (by 6 Jan) |
| A14 | Exports: full result (Excel, CSV, PDF) | Padma B. List for web publication and aggregate report for funders: Jan (by 9 Jan) |
| A15 | Audit log view filtered to exam actions; email alerts for role grants, key entry and correction, authenticator resets and end-time changes | Padma B (log and these alerts). Alerts for many failed sign-ins: Jan |
| A16 | Deletion: sheet photos after final + 14 days; at the end of the edition, results and readings; each run recorded | Photos: Jan (**running by 16 Jan**; if late, a manual deletion with a logged record). Edition end: Final |
| A17 | Upload of flatbed or sheet-fed scanner images (PDF or JPEG batch) to the same reader, for audit and fallback | Padma A |
| A18 | Several versions of the paper in one hall (set codes) with shuffled question order and automatic key mapping | 2028, or Final if the committee asks |
| A19 | Manual tie-break marks (for a written tie-break answer), entered twice | Final, only if decision 9 adds a written tie-break |
| A20 | One paper per event: the server refuses a paper fingerprint already used by another event | Padma B. Warning on a repeated question: Final, with A6 |
| A21 | Optional: remove the question text from the server once the paper is printed | Final, with A6 |
| A22 | **Consent record** for each candidate: exam-stage consent yes or no, publication consent yes or no, who signed, when, notice version; entered from the signed slip | Padma B |
| A23 | **Printed register and desk labels** for an event: ID, name, class, signature column; copies numbered; download logged | Padma B |
| A24 | **Announcement list**: prize winners and qualifiers only, by name and placing; no score, school, class, district or ID; a child without publication consent appears by WikiScholar ID only | Padma B |
| A25 | **Late key**: register the paper's fingerprint before the exam; two admins enter the key after the end; the server checks both entries against each other and the fingerprint | Padma B |
| A26 | **Paper tool** for an admin's own computer: reads the question Excel, runs the checks of 8.1, makes the B&W paper PDF and the fingerprint, and prints the sealed key page. Not on the server | Padma B |

### 6.2 Organiser

| ID | Feature | Release |
|---|---|---|
| O1 | My events: only assigned events, with a checklist of what to do next | Padma B |
| O2 | Device check: camera reaches the needed resolution; the test deck of real filled sheets reads with no unflagged difference. At Padma this is the normal capture page pointed at a practice event | Padma C |
| O3 | Attendance: mark present at check-in or mark absentees after the start; search by the last digits of the ID or by name; closes 30 minutes after the start | Padma B |
| O4 | Scanner | **Padma C:** guided photo capture, one tap a sheet, read by the server, sound and colour feedback, running count; unsent photos wait and retry. **Jan (round 3 at the earliest):** automatic capture, reading on the phone, works offline |
| O5 | Exceptions at capture: unknown ID, duplicate ID, absent student's ID, unreadable sheet | Padma C |
| O6 | ID correction: register search beside the photo of the handwritten fields; reason; second-person confirmation | Padma C |
| O7 | Review queue: one doubtful bubble at a time, one tap to decide | Padma A (list), Padma C (queue) |
| O8 | Reconciliation: present = sheets read + recorded exceptions; list of missing and extra sheets; every photo received | Padma C |
| O9 | Second pass on another phone, with automatic comparison | Padma C |
| O10 | Rank-critical check: the sheets two people must check, shown as the photo with the read marks drawn on it | Padma C |
| O11 | Submit (lead); results table; full download (lead) | Padma B |
| O12 | Re-check screen for the organiser: a student's sheet photo with the read marks drawn on it | Jan (by 9 Jan). At Padma an admin opens the photo and answers within 24 hours |
| O13 | Name check: for every sheet, the photo of the handwritten name beside the registered name; confirm, send to ID review, or "cannot tell, pull the paper" | Padma C |
| O14 | **Sheet that cannot be read:** typed in twice by two people. **Present, no sheet:** a recorded outcome with a reason (left ill, disqualified, sheet damaged or lost), confirmed by a second person and shown on the result row | Padma C |

### 6.3 System

| ID | Feature | Release |
|---|---|---|
| S1 | Event-scoped, time-boxed permissions enforced on every request, with automatic tests for every URL | Padma B |
| S2 | Lock on scanning and key entry: server time past the scheduled end and the lead's confirmation that sheets are collected | Padma B |
| S3 | Server reading of every photo | Padma A. Comparison of the phone's reading with the server's: with the automatic scanner |
| S4 | Records of scans, decisions, results and audit that the application cannot edit or delete | Padma B |
| S5 | Safe uploads: size, type and content checks; the reader runs as a separate process with no database access and no secrets | Padma A |
| S6 | Upload with safe retry (no duplicates, nothing lost) | Padma C (simple retry). Full offline queue: with the automatic scanner |
| S7 | Strict security headers on the exam address | Padma B |
| S8 | Open-source packaging of the OMR engine; data-free Toolforge page | Final or later |
| S9 | Off-site backups encrypted before they leave the server | Jan (by 30 Jan) |
| S10 | Audit log entries chained by hash, with the latest link emailed to the admins when results are made final | Final |
| S11 | **Address separation:** exam pages answer only on the exam address and nothing else answers there; sessions tied to the address they were made on; own page template with no outside fonts or inline scripts | Padma B |
| S12 | **Test copy** of the platform on the same server with made-up students, at its own address | Padma A |

The Padma release is 39 lines of these tables: 6 in Slice A, 21 in Slice B and 12 in Slice C. That is not fewer lines than the first draft's 35, but the heavy ones are gone: papers and keys on the server (A6 to A8, A21), the reader on the phone and the offline queue, email invitations and emailed codes, the sheet designer, the live view, statistics and encrypted backups. Section 16.1 gives the order in which Slice C items are cut if time runs out.

---

## 7. The answer sheet

![Draft answer sheet, wireframe only](exam-omr/omr-sheet-wireframe.png)

*Wireframe from the technical spike, to show the structure and that it fits. It is not the final design: the final sheet uses the website's typeface, the approved logo file and a designer's eye, and goes to the committee as a style frame for approval by 14 December, before the sheet is frozen. The picture predates three changes made in this draft: the final sheet has no tint bands, has a fifth rule with a practice bubble, and carries a register mark.*

### 7.1 Design principles

1. **A regular OMR sheet.** One A4 page, portrait, single-sided, with the classic black timing marks down both edges and corner marks, as students know from board exams.
2. **In the website's theme.** The site's hero illustration already shows a pink OMR card. The real sheet uses that rose colour for everything the student reads and fills (bubble outlines, option letters, labels, rules), and black only for the machine marks, the question numbers and the title. The platform's brand green cannot be printed near the bubbles, because a camera sees it as dark as ink. Rose, or marigold (the other brand colour, which behaves the same way), is therefore the colour that "drops out" for the camera, and the theme is carried by the logo, the typeface and the layout. The committee picks rose or marigold on the style frame (decision 7).
3. **The colour helps the camera.** Through a camera's red channel the rose printing almost disappears, while pen ink stays dark. An empty bubble then looks empty to the reader, which widens the margin between "empty" and "filled". Black and blue ballpoint both stay dark in that channel. Red and pink pens do not, which is one reason pens are supplied. The reader also looks at the other colour channels, so an answer in red, pink or orange ink is sent to a person instead of being read as blank (9.3).
4. **Bangla first.** Options are ক খ গ ঘ and question numbers are in Bangla digits, as in the online round. The ID grid uses Western digits because the WikiScholar ID is printed that way everywhere.
5. **Nothing personal that is not needed.** No date of birth, phone, guardian name, address, gender or religion.
6. **No decoration.** No tints or ornaments near the bubbles; decoration costs reading accuracy.

### 7.2 Contents of the sheet

| Zone | Contents |
|---|---|
| Header | Logo; "উইকিস্কলার ২০২৭"; "উত্তরপত্র · আঞ্চলিক ও জাতীয় পর্ব"; form code |
| Handwritten block | নাম (ইংরেজিতে, বড় হাতের অক্ষরে) · বিদ্যালয়ের নাম · শ্রেণি · রোল / স্টুডেন্ট আইডি · তারিখ · কক্ষ পরিদর্শকের স্বাক্ষর. The name is asked in English capitals because registration names are stored in English, which makes comparison quick. |
| WikiScholar ID | `WS-2027-` printed; six write-in boxes; six columns of bubbles 0 to 9 |
| Set code (optional) | ক খ গ ঘ, used only if an event has several versions of the paper |
| Instructions | Five short rules with a correct and three wrong examples (tick, cross, dot); one **practice bubble** to fill before the start; the marking rule in one line (only a filled bubble counts; two filled bubbles earn nothing; an answer cannot be changed) |
| Answers | 100 questions in 4 columns of 25; four bubbles each, labelled ক খ গ ঘ; bubbles 5 mm across; a slightly wider gap after every five rows to guide the eye (the wireframe shows tint bands; the final sheet has none, because a tint behind bubbles costs reading margin) |
| Machine marks (black) | Four solid corner squares (7 mm); two extra anchor squares; one timing mark beside every row on both edges; a 12-cell form code that tells the reader which sheet version it is. All printed in black only, and at least 10 mm inside the paper edge so that office printers and copiers cannot clip them (the wireframe has 7.5 mm; the bench test fixes the final value). Also a small register mark, a black cross inside a ring of the second colour, which shows at a glance whether the two printing plates line up |
| Office-use box | A small box for the invigilator. When a student has bubbled a wrong ID in ink, the invigilator writes the correct digits here and initials them; the reader sends any sheet with writing in this box to ID review. It may also carry a printed ID label at the national final (section 16.2) |
| Footer | Sheet code and version; "do not photocopy"; one-line privacy notice with the contact address |

An event with fewer than 100 questions uses the first rows; the reader ignores the rest.

### 7.3 Why the ID has no extra check field

WikiScholar IDs run in sequence and have no check digit, so one wrongly bubbled digit is usually another real student's ID. A check-digit column or a seat-number grid was considered and rejected: it adds a field children can get wrong, and three checks already catch the problem without it:

1. the ID must be on **this event's** candidate list and marked **present**;
2. no two sheets may carry the same ID;
3. **every present student must end with exactly one sheet.** If a sheet is credited to the wrong (absent) ID, the real student is left without a sheet and the event cannot be submitted until that is resolved.

On top of that, the desk label in front of each child shows their WikiScholar ID and name, so nobody has to remember six digits; invigilators check the ID bubbles against the register in the first 15 minutes, and the handwritten name, school and class are photographed with the sheet. Before results are submitted, a person looks at every sheet's handwritten name beside the registered name (the name check, section 9.3). That catches the one case the three rules cannot: two students who have each bubbled the other's ID.

Research for this plan modelled the risk. With IDs issued in sequence, a large share of single-digit slips produce another real WikiScholar ID (about seven in ten if 20,000 to 60,000 IDs have been issued, fewer if registration is smaller), so "the ID exists" proves nothing. Only the event's own list, the present marks and the one-sheet-per-student rule make the check strong, and they are only as good as the attendance record. Attendance is therefore taken at the door from the printed register, independently of the answer sheets, and it closes 30 minutes after the start. A later change needs a reason and a second person and is reviewed by an admin, because quietly changing who was present would otherwise be a way round all three rules.

A check digit printed on the regional admit card and bubbled in a seventh column would catch a slip on the phone at once, without relying on attendance. It is still not proposed: the sheet is frozen for the whole edition, the extra digit is not part of the child's ID and would confuse, and a caught slip needs the same human fix either way. The committee can overrule this before the sheet is frozen (section 18).

### 7.4 What an admin can customise

| Option | Choices | Default for 2027 |
|---|---|---|
| Title and subtitle lines | Free text (Bangla) | উইকিস্কলার ২০২৭ / উত্তরপত্র · আঞ্চলিক ও জাতীয় পর্ব |
| Logo | Colour or one-colour file | One-colour |
| Number of questions | 20 to 100 in steps of 5; the layout follows | 100 |
| Option labels | ক খ গ ঘ or A B C D | ক খ গ ঘ |
| ID prefix and digits | From the platform settings. Leading digits that are the same for every 2027 ID can be printed instead of bubbled (if no ID passes 099999 when registration closes, print the first 0 and bubble five) | `WS-2027-`, 6 digits bubbled; decide after 12 December |
| Handwritten fields | Name, school, class, roll/SID, section, date, student signature, invigilator signature: each on or off, with its label | Student signature off; the rest on |
| Set code | Off, or 2 to 4 sets | On the sheet, unused unless an event needs it |
| Instructions | Editable text; the mark examples are fixed | Five rules |
| Ink | Rose or marigold, with black (two-colour printing). A black-only version is not offered in 2027: nothing drops out for the camera on it, and it has not been tested | Rose + black |
| Footer and privacy line | Free text | As drafted |

For 2027 these options are set once, in a settings form, before the sheet is frozen on 20 December. The full designer with live preview is for 2028 (feature A5). The rules are the same either way:

- The **machine marks cannot be moved**. They are computed from the number of questions, with fixed minimum sizes and clear space around them.
- **Publishing freezes a version.** A published sheet gets a code that is printed on it and read by the scanner. It cannot be edited; a change means a new version with a new code.
- **One version is marked "in use for the 2027 edition".** Events can only use that one, so a sheet printed for Padma is the sheet read at the final.
- Each published version comes with: the print-ready PDF, a specimen PDF marked SPECIMEN, a calibration deck (sheets pre-filled with known patterns for testing phones), and the layout file the reader uses.
- Free-text options are checked for length and passed to the PDF engine as data, never as layout code.

### 7.5 Print-ready PDF

- Vector PDF, A4, all fonts embedded.
- Exactly two inks: **black** and **one rose ink**. Everything the reader depends on (corner squares, timing marks, form code) is pure black on the black plate only, never a mixed "rich" black, so a small shift between plates cannot move a mark. Everything the reader must ignore (bubble outlines, the letters inside bubbles, rules, bands) is in the rose ink, which contains no black and no cyan.
- For offset printing the rose elements are one named spot ink on its own plate. For digital printing the same design is supplied in CMYK, with the rose made of magenta and yellow only.
- The file is checked by program before it is released: every colour in it must be pure black or the rose, every bubble centre must be within 0.05 mm of the layout file, and the page must be exactly A4. The PDF tool's default black is not pure black, so this check is not optional.
- The PDF tool cannot write the PDF/X print standard itself. Most presses accept the file as it is. If the press insists on PDF/X or on text converted to outlines, that conversion is done once, offline, and the converted file goes through the same checks.
- A cover note for the press: print at 100%, no "fit to page", single-sided, do not open and re-save the artwork, do not substitute fonts. **The press proof is read on the phones before the run is approved.**
- The press note gives a tolerance of 0.25 mm between the two plates. The register mark is looked at on the proof and on sheets taken from the start, middle and end of the run: if the colour plate is out of place, the bubbles the child fills are not where the reader looks. The reader's thresholds are set on sheets from the real run, not on office prints.
- No element bleeds off the page, so no bleed or crop marks are needed.

### 7.6 Printing rules

- **One sheet and one paper stock for the whole edition:** about 660 candidate sheets (six rounds of about 100 and a final of about 60), plus 15% spare per event, plus about 400 for the acceptance test and practice. That is about **1,500**, ordered in two lots: about 500 now and the rest after the first round (16.1).
- White, uncoated 100 to 120 gsm paper. No glossy paper (glare).
- **Never photocopy sheets**, and never print them "fit to page". The reader takes every position from the printed black marks, so a slightly scaled print still reads. A photocopy is worse: it loses the rose colour, thickens the outlines and weakens the black marks, which is what makes empty bubbles look filled. A 100 mm ruler line printed on the sheet lets anyone check a print with a ruler.
- Keep sheets flat and dry; do not staple or fold.
- **Pen:** black ballpoint (the plan's assumption, matching local OMR practice); blue ballpoint also reads. No pencil (shiny graphite is the best-documented cause of camera misreads), no gel pen or marker (they smear and show through), no red or pink pen (the camera cannot see it), no correction fluid. Black ballpoints are handed out with the sheets, so no child depends on their own pen. Because ink cannot be erased, the instructions say plainly that an answer cannot be changed.

---

## 8. Question paper and answer key

There are two ways to prepare a paper. Both use the same Excel format, the same checks and the same paper layout.

- **Regional rounds (Padma release): the paper tool and late key (8.6).** Nothing about the paper is on the server before the exam ends except a fingerprint.
- **The final (built February to April): upload to the server (8.2 to 8.4),** as the brief describes. The committee may still choose late key for the final (decision 25).

### 8.1 The Excel file

One row per question. The first sheet of the workbook is used. A template with these headings comes with the paper tool and, later, with the upload page.

| Column | Required | Notes |
|---|---|---|
| `no` | Yes | 1, 2, 3 … with no gaps or repeats |
| `question` | Yes | Bangla text |
| `ka`, `kha`, `ga`, `gha` | Yes | The four options |
| `answer` | Yes | ক, খ, গ or ঘ (A to D or 1 to 4 are also accepted) |
| `source` | No | The syllabus article the question comes from; for reviewers, not printed |
| `tiebreak` | No | 1, 2, 3 … marks the questions used to break ties, in order |
| `note` | No | For the setters; not printed |

Checks, run by the paper tool and by the upload page alike, shown row by row before anything is saved:

- every required cell present; exactly one valid answer letter; numbering complete;
- the number of questions matches the event and does not exceed the sheet;
- no two options of a question identical; no question repeated;
- text is cleaned (Unicode NFC, invisible characters removed) and length limits applied;
- **old-style Bijoy or SutonnyMJ text is refused** with a clear message. Such text is stored as Latin characters and would print as gibberish; it is recognised by a question cell with no Bangla characters at all. The rule looks at the question column only, because an option may rightly be "H2O" or "25";
- **formulas are refused** (a cell must hold text, not a calculation), as are macros, links to other workbooks and embedded objects;
- every character is checked against the fonts used for printing, so a missing letter is reported with its cell instead of printing as an empty box;
- a warning, not an error, for things a proofreader should see: mixed Bangla and Latin digits, very long options, a question that ends without "?" or "।".

Version 1 supports text with **superscript and subscript** (m², H₂O), which are carried through to the paper. This matters: the usual fast way of reading Excel files drops them without a word, turning m² into m2, so the slower mode that keeps them is used and a test proves it. Tables, images and equations inside questions are not supported; the upload says so if it meets them. Add them only if the setters need them.

The file itself is handled as hostile input: `.xlsx` only, size limit of 2 MB, limits on rows, columns and cell length, every member of the archive counted and size-checked before it is read, parsing done in a separate process with time and memory limits, parser errors turned into one clear message. The uploaded file is not kept; only the cleaned, encrypted content is.

### 8.2 Drafts and versions (server version, for the final)

- An upload creates a **draft**. Drafts can be replaced freely. Preview PDFs of a draft carry a DRAFT watermark.
- **Publishing** freezes the paper for the event and requires the key to be confirmed by a second admin (8.4).
- A correction after publishing creates a new version; both are kept, and the event records which version was printed.
- **Each event has its own paper.** The six regional rounds are on six different Saturdays, so a paper used twice is public after its first use. The system refuses to attach one paper to two events and warns when a question also appears in the paper of an event that has not been held yet. A reserve paper for each round is prepared the same way.
- Every paper carries a short **paper code** in its footer, taken from its fingerprint. The lead types the code from an opened paper before scoring, and the server scores only with the key registered for that code. A reserve paper that had to be opened is therefore scored with its own key, and a corrected reprint cannot be scored with the old one.

### 8.3 The printed paper

Black and white, nothing decorative, in the pattern students saw online:

- header: one-colour logo, "উইকিস্কলার ২০২৭", the round's name, সময় (minutes) on the left and প্রশ্ন (number) on the right, a rule, then numbered instructions;
- questions numbered in Bangla digits, options marked (ক) (খ) (গ) (ঘ);
- options laid out in one row, two rows or four rows depending on their length, chosen automatically;
- a question is never split across pages; page numbers as "পৃষ্ঠা ২ / ৪"; an end mark after the last question;
- body text about 11 pt in an open-licence Bangla text face (Noto Sans Bengali to match the website, or Noto Serif Bengali; both are test-printed and the committee picks), generous line spacing because Bangla needs it, left-aligned, no hyphenation, A4, set for double-sided printing;
- the set code in the header when sets are used;
- the paper code in the footer; for papers downloaded from the server, also a small code that identifies the download.

On the server version the PDF is made in memory at the moment of download and is not stored. The question text reaches the PDF engine as data, not as layout code, so a question containing symbols cannot change the layout or run anything. The answer column is never passed to the paper template at all. The templates are fixed files in the code, load nothing from the internet, and any warning from the PDF engine stops the download.

### 8.4 How the answers stay hidden (server version, for the final)

| Step | What happens |
|---|---|
| Upload | The answer column is separated from the questions at once and stored **encrypted with a key that is used only for exam secrets**. Question text is encrypted too. A database dump or backup alone does not reveal them. |
| Before the end time | The key is **masked for everyone, Exam Admins included**. It is never part of any page, download or message sent to a browser or phone. Organisers have no screen that could show it. |
| Confirming the key | The named second handler gives their authenticator code and types the answers again without seeing the first set. The system says only "matches" or "does not match". It never says which questions differ before the paper has ended, because that would let someone work the key out in a few tries. There is one confirmation per key version: after a mismatch the first admin uploads again. Every attempt is logged and emailed to the other admins. |
| Publishing | The system computes a **fingerprint** (a salted SHA-256 hash) of the exact paper and key, writes it to the audit log and emails it to all Exam Admins. After the exam anyone holding the paper and key can repeat the calculation, which proves the key was not changed afterwards. The fingerprint reveals nothing about the contents. |
| If an admin wants to look | There is no "reveal" button before the paper has ended. Blind confirmation exists so that nobody needs one. |
| Exam end time | Set by an admin on the event. Moving it earlier, or to "now", needs a second admin's approval. The lead can move it later for a late start, never earlier. The key and scanning are released only when the server's clock is past the end time **and** the lead has confirmed that the sheets are collected, so a late start cannot unlock the key while children are still writing. All times are shown as Asia/Dhaka and compared with the server's clock, never the phone's. |
| Scanning | The server refuses scans before the end time. Phones only ever send which bubbles were filled. So the scanner cannot be used to test guesses against the key. |
| Scoring | Done only on the server, only after the end time, and results are shown only after the event's checks pass. |
| After the exam | Exam Admins can view the key; each view is still logged. A reserve paper that was not opened stays locked until two admins release it. Organisers still do not need the key and do not get it. |

Even this leaves the paper and key on a server for a week, protected by passwords and software. **Late key** (8.6) removes them from the server altogether, which is why the regional rounds use it.

### 8.5 The paper is the bigger secret

The key matters only until the end of the exam; the **paper** must stay secret for days. On the server version: only the named handlers of that paper can download or preview it; other Exam Admins and Super Admins are refused; each download needs the authenticator code, is logged, alerts the other admins and carries a copy code. At the regional rounds the paper is never on the server at all. Outside the system (section 14): as few printed copies as possible, counted, sealed in numbered tamper-evident bags, opened in the hall by two adults, never photographed, never sent by chat or email.

The research behind this plan is blunt about where papers really leak. In the 2018 SSC leaks a government inquiry found that papers for 12 of 17 subjects had leaked, mostly 20 to 60 minutes before the exam, through people in the printing and delivery chain and closed social-media groups. UK exam boards answer the same risk by naming two to six people who may handle an electronic paper, deleting the file straight after printing, and opening packets no more than an hour before the exam with a second person checking. The plan copies that:

- each paper has **named handlers** (the setters, one printing admin, one witness). Nobody else opens it, other Exam Admins included. On the server version the system stores these names and refuses everyone else;
- the setters' own Excel file is the first copy that can leak. It is written on one person's computer and is not kept in a shared drive or sent by email or chat. After printing, one copy is kept on an encrypted USB stick with the lead handler until results are final, and every other copy is deleted;
- the paper is made (or uploaded) as late as printing allows and printed in one sitting with two people present. Spoiled prints are shredded, and the PDF is deleted from the computer and its recycle bin;
- optionally (feature A21) the question text is then removed from the server too, so that until exam day the paper exists only in the sealed bags.

If an organiser ever has to print the paper locally because central printing is impossible, the committee can allow it under decision 10: an admin releases the paper to the lead organiser of one event a set number of hours before the start, with the same logging and a copy code. This is off by default, is not built for the regional rounds, and is the weakest link in the chain when used.

### 8.6 Regional rounds: the paper tool and late key

| Step | Who | What happens |
|---|---|---|
| 1 | Setters | Write the questions and answers in the Excel template on one computer |
| 2 | A named handler | Runs the **paper tool** on that computer with the network off. It runs the checks of 8.1, makes the paper PDF, and produces three things: the **paper code**, the **fingerprint**, and a one-page **key sheet** (the answers and a 12-character check word) |
| 3 | Named handlers, two present | Print the papers and count them into numbered sealed packets. Print the key sheet three times and seal each copy in its own envelope: one for each on-call admin and one spare with another named admin |
| 4 | An admin | Types the paper code and the fingerprint into the event. This is all the server knows before the exam |
| 5 | Two admins, after the paper has ended and the lead has confirmed the count | Each opens their envelope and types the answers and the check word on their own account, without seeing the other's entry |
| 6 | Server | Accepts the key only if the two entries match each other and reproduce the fingerprint. A typing slip is caught at once; a key changed after printing cannot pass |
| 7 | Server | Scores the sheets |

What this buys: before the end of the exam there is no question and no answer on the server, in its backups or in anyone's browser. A stolen admin password, a fault in the software or a break-in at the server reveals nothing about the paper.

What it costs: two admins must be reachable when the paper ends (they can be anywhere; typing 100 answers takes about five minutes); the sealed envelopes must be looked after; and the paper's secrecy rests entirely on the handlers and one computer. The fingerprint check means the envelopes cannot be swapped for a different key afterwards.

The paper tool uses the same template and checks that the server version will use, so none of the work is thrown away when the upload screen is built.

---

## 9. Scanning and reading

Two versions of the scanner are planned.

- **At the first rounds (Padma release)** the organiser lines the sheet up and taps once. The phone sends the photo to the server, which reads it and answers in a second or two. This needs a connection at the venue.
- **From round 3 at the earliest** the automatic scanner of 9.1 and 9.2 reads the sheet on the phone from live video, with no tap and no connection. It becomes the official method only after it has run beside the first version for a whole round and passed its own test (15.3).

The checks in 9.3, the review list, ID correction and reconciliation are the same for both.

### 9.1 How the automatic scanner works for the organiser

1. Open `exam.wikischolar.bd` in Chrome (Android) or Safari (iPhone), sign in, choose the event, tap **Start scanning**. That one tap starts the camera, the sound, keeps the screen awake and asks the browser to protect the stored scans.
2. Put a sheet under the phone. The scanner finds the corner marks, waits until the picture is steady and sharp, and captures by itself. No button.
3. A green flash, a beep and the sheet's ID in large type mean the sheet is done; the counter moves from 41/97 to 42/97. Take the sheet away and place the next one.
4. A red flash and a low tone mean a problem with that sheet (unknown ID, same ID twice, unreadable). The sheet goes on the exception tray and into the review list. Scanning continues.
5. The first operator hands each finished sheet straight to the second operator, who scans it again on the second phone (pass B). The two phones work as a line, not one after the other.
6. Then the review list, the count check and Submit.

The first version differs only in steps 2 and 3: the operator lines the sheet up inside a frame on the screen and taps once, and the green or red answer comes back from the server.

Organisers do nothing with files. No photo goes to the phone's gallery.

### 9.2 What the phone does and does not do

This describes the automatic scanner. In the first version the phone only takes the photo and sends it. The photo is taken inside the web page from the camera at its highest still size, so it does not land in the phone's gallery; on a phone where that fails, the page falls back to the phone's own camera button, which may leave a copy that the operator must delete (gate 12 tests this).

- The phone **only reads marks**: which bubbles are filled, and the ID. It does not know the answers and does not compute scores.
- It reads from the **live camera at 1920×1080 or better**. At that size a 5 mm bubble is about 23 pixels across, which the spike showed is enough; 1280×720 is not (half the captures were rejected). Phones that cannot give 1080p use **photo mode**: one full-resolution photo per sheet through the camera button, slower but sharper.
- It keeps each scan (the reading plus one JPEG of the sheet, about 0.3 to 0.5 MB) in the browser's own storage until the server confirms it has it, then deletes it. The page re-draws each photo before storing it, which removes the location and device details a camera adds.
- It holds **the list of IDs expected at the event** and, until each one is sent, the photos themselves, which show the child's handwritten name and school. No names, schools or classes are downloaded to it. The scanner deletes any stored scan older than 24 hours every time it opens, without needing the server, and pages that carry names or photo crops are never kept in the browser's cache. The ID list is enough to flag an unknown, absent or repeated ID on the spot, even offline. Names appear only on review screens, fetched from the server when there is a connection.
- It works **without a connection**. Answers are tiny and upload first; photos follow when the connection allows. A counter shows "87/100 uploaded". Submit is refused until every photo has reached the server, because the server's own reading of each photo is one of the checks.
- The code that reads the sheet is plain JavaScript written for this sheet (find four squares, check the timing marks, sample known positions). No large vision library is downloaded, nothing is fetched from another site, and the whole scanner is stored on the phone after the device check.

### 9.3 The layers that prevent a silent error

| # | Layer | What it stops |
|---|---|---|
| 1 | **Capture gates.** No capture unless all corner marks are seen, the sheet fills enough of the frame, it is not too tilted, it has been still for about a third of a second, the edges are sharp, and there is no glare or deep shadow over the answer area. | Blurred, skewed, half-lit pictures |
| 2 | **Geometry check.** After straightening the image, every timing mark must be found near where the sheet's layout says. Small shifts from curled paper are corrected row by row from the timing marks at the two ends of each row. The capture is thrown away only if marks are missing or the error left after that correction is more than about 1.5 mm. | Wrong corners found; curled or folded paper; a sheet of another version |
| 3 | **Three-frame agreement.** Three frames a tenth of a second apart must give the same reading. | Momentary glare, focus hunting, a hand passing |
| 4 | **Per-sheet calibration and a wide doubt zone.** Each sheet's own empty bubbles define "empty"; its own filled bubbles define "filled". Anything in between is **doubtful**, never guessed. A second measure looks for any pen ink inside a bubble, so a tick, cross or dot goes to a person even if the bubble is mostly empty (every one did in the simulation; real pen ticks are thinner and are tested in 15.3). A third compares the colour channels, so a mark in red, pink or orange ink goes to a person instead of reading as blank. A question with one filled bubble and a second that is not clearly empty also goes to a person. Two clearly filled bubbles are scored as "more than one" under the marking rule and counted on the result row. A sheet with an unusual number of blank answers is shown to a person whole (wrong pen, very faint marks). | Faint, half-filled, ticked, crossed, smudged marks; different pens and lighting |
| 5 | **A person decides every doubtful mark**, looking at the enlarged crop, with the paper at hand if needed, under a written rule. The person cannot see the key, so cannot know which choice would help the student. Where a third person is assigned, the decision is not made by someone who scanned that sheet. | Guessing; favouritism |
| 6 | **Independent server re-read** (automatic scanner). The server reads the uploaded photo again with different code and a different decision rule. Any difference from the phone's reading is a doubt. | A bug in one reader. It cannot catch a fault of the camera, because both read the same photo; layer 7 and the test deck do that |
| 7 | **Second pass on a second phone**, by a second operator. Any difference between pass A and pass B is a doubt. | Glare or shadow that fooled one capture; a sheet skipped or scanned twice |
| 8 | **Reconciliation and name check.** Present students = sheets counted by hand = sheets in pass A = sheets in pass B, and each present student has exactly one sheet or a recorded "present, no sheet" outcome. Attendance was closed before scanning began. No unknown or duplicate IDs remain. A person confirms the handwritten name against the registered name for every sheet. | Lost sheets, extra sheets, wrong IDs, swapped IDs |
| 9 | **Rank-critical check by two people, each on their own,** of every prize and qualifying sheet, ties at the cut-off, and every sheet that could still reach the cut-off if each of its void, human-decided or disputed questions were counted as correct (at least five sheets below the cut-off). They check on their own screens against the photo with the read marks drawn on it. The paper sheet is pulled when they disagree or the photo is unclear. | Anything the first eight layers missed, where it matters most; a slip by one reviewer |
| 10 | **Provisional results and a re-check window**, with the paper sealed and kept. | Anything at all, after the fact |

For the first version (photo capture, server reading): layers 2, 4, 5 and 8 to 10 are needed before the system may be used at all, and the server applies the sharpness and glare tests of layer 1 to each photo and asks for a retake when they fail. Layers 3 and 6 belong to the automatic scanner, so at the first rounds there is one reader, not two; Padma's full hand marking stands in for the missing one. Layer 7 is on by default. If Slice C does not deliver it, or an event has only one usable phone, headquarters reads the sealed sheets again before results are made final. Layer 9 is always done.

### 9.4 What the technical spike showed

A draft sheet was generated, "filled" by program with clean and problem marks, photographed by simulation (tilt, perspective, paper curl, uneven light, shadow, blur, noise, JPEG) and read by a simple reader built as described above. Details and limits are in section 19.1. In short:

- With a realistic mix of marks at 1080×1920, **12,000 questions on 120 sheets: 11,935 read correctly without help, 65 sent to a person, 0 read wrongly without a flag.** All 11,461 clean single marks were read correctly with none flagged. All 120 IDs were right or flagged.
- With a deliberately harsh mix (one mark in eight faint, partial, ticked, erased or doubled), 15,000 questions gave 1 silent error, on a tick mark. The second "any ink" measure in layer 4 was added for that. With it, a further harsh run of 12,000 questions at 1080×1920 gave **0 silent errors**: all 108 ticks and crosses and all 108 stray dots went to a person, at the cost of 4 clean marks in 10,460 also going to a person. Those are 216 idealised marks. They support no stronger claim than "fewer than about 1 in 70 is missed", and a real ballpoint tick is thinner than a simulated one.
- The wireframe's plain square corner marks read as safely as the first draft's ring-shaped ones (0 silent errors in 10,000 questions), but 14 of 100 first captures were turned away by the geometry check, against 4 of 120 before. A turned-away frame costs a fraction of a second in live video, but the corner finder needs tuning on real photos, and the bench test decides the final shape of the marks.
- At 720p about half the captures were rejected by the geometry check. Nothing was misread, but it is too slow: hence the 1080p rule.
- Clean filled marks and empty bubbles were far apart (empty at most 0.06 on the darkness scale, filled at least 0.40), so the doubt zone can be wide without flagging good marks.

This is evidence that the design works in principle. The simulation modelled pencil-style erasures, not pen cross-outs; it assumed the two inks were printed exactly in place; and its share of doubtful marks is simply the share of problem marks that was put in. It is **not** evidence about real pens, paper, classrooms and phones. Only the acceptance test in section 15.3 can give that.

### 9.5 The review list

One doubtful mark per screen: the enlarged crop of the four bubbles of that question from both passes, and four large buttons, ক খ গ ঘ, plus "blank" and "more than one". One tap moves to the next. About 3 to 5 seconds each.

The decision rule must be written, published to students beforehand, and printed on the operators' card. The plan's proposal:

- **Only a filled bubble counts.** A person shown a doubtful mark counts it when more than about half the bubble is inked.
- A tick, cross or dot is not a filled bubble. The reader may not see it at all, and if it is shown to a person it does not count.
- Two filled bubbles on one question: no marks for that question, whatever the reason. An answer cannot be changed once it is filled in ink.
- When two people cannot agree: no marks for that question, and it is noted.

The committee should confirm or change this rule by 14 December, because it is printed on the sheet (decision 8). The first draft of this plan proposed a gentler rule (a lone tick counts; a crossed-out bubble beside a filled one is ignored). It was dropped for three reasons. The instruction printed on the sheet would contradict it. The reader cannot promise to see every thin tick, so two children making the same mark could be treated differently. And with ink every changed answer would need a human decision. The strict rule is the one children know from board exams. Its cost is that a child who changes their mind loses that question, which is why the read-out and the practice bubble matter.

How many marks will need a person is not known yet. The spike's figure (about one for every two sheets) only returns the assumption that was put in. Published studies of hand-marked forms put the share between 0.25% and 5%, depending on how cautious the reader is. The bench test measures it on real pen marks (15.2). The timetable in section 5 holds up to about 1 question in 100, which is 100 decisions a round. At 5% a round would mean 500 decisions, too many for the hour. That is why a practice bubble on the sheet, a read-out script in Bangla and supplied pens are part of the plan.

Review by a person is not error-free either. In a study of data checking, people who checked entries by eye left about two and a half times as many errors as two people entering the data independently. So a doubtful mark on a rank-critical sheet is decided by two people separately, and a difference between them goes to the lead organiser with the paper in hand.

### 9.6 Editing the WikiScholar ID

When the ID cannot be accepted (a column left empty or bubbled twice, an ID not on the list, an absent student's ID, the same ID on two sheets, or writing in the office-use box), the organiser sees:

- the photo crop of the ID grid and of the **handwritten block** (name, school, class, roll or SID);
- a search box over **this event's candidates only**, by name, last digits, roll or SID;
- for the chosen candidate, the registered name, class, section, school, roll and SID, side by side with the crop.

The organiser picks the candidate, picks a reason from a short list and saves. The change:

- is stored as a new record with the old and new ID, the reason, the person, the time and the device; the original reading is never overwritten;
- needs a **second person's confirmation before Submit** (4.5). The second person compares the handwritten name on the photo with the chosen candidate for themselves;
- is marked on the result row ("ID corrected by hand") and listed for admin review before results can be final.

The ID is never corrected automatically, not even when only one digit differs from a candidate's. A sheet carrying the ID of a student marked absent is resolved only here, with the handwritten crop, never by changing that student's attendance.

The candidate search is limited per person and logged, so the scanner cannot be used to browse students.

### 9.7 Phones and browsers

- **Supported:** Android 10 or newer with current Chrome; iPhone on iOS 17 or newer with Safari. About 92% of mobile web use in Bangladesh is Android and 86% is Chrome.
- **Not supported:** links opened inside Messenger, Facebook or other in-app browsers (the scanner detects this and shows how to open in Chrome or Safari); Firefox for Android, UC Browser, Opera.
- The **device check** the day before decides, not the model name: the camera must give 1080p or photo mode must work, the test deck of about 20 real pen-filled sheets must read with no unflagged difference (printed test patterns alone are not enough, because a solid printed mark is easier to read than a child's pen), focus must hold at 30 to 35 cm, and storage must be available. A phone that fails is not used.
- Known traps the scanner handles: on Android it selects the main back camera itself instead of the browser's default (which is often an auxiliary lens); on Android the organiser is told to choose "Allow while visiting the site", not "Allow this time", when asked for the camera; on iPhone it keeps one camera stream open for the whole session and uses a colour flash and sound because iPhones cannot vibrate from a web page; a "Switch camera" button is always visible.
- **A stand is strongly recommended**: phone 30 to 35 cm above a dark, matt board with a corner stop, lit from both sides, torch off. It frees both hands and removes blur, and it is what makes 3 to 5 seconds a sheet realistic.

### 9.8 Other ways in

The server reader is the same whatever the source, so three more inputs come almost free:

- **Photo upload from a laptop** (pictures taken with any camera);
- **Flatbed or sheet-fed scanner** output as JPEG or PDF. A sheet-fed scanner reads 100 sheets in about three minutes and is the best tool for a headquarters audit and for the national final;
- **Typed entry** of a sheet's answers by two people independently (double entry), for a damaged sheet.

Each of these gives the reader a different kind of picture from a phone's, so the scanner path is put through the acceptance test (15.3) before it is relied on.

---

## 10. Results

### 10.1 Scoring and ranking

- One mark per correct answer; no marks for wrong, blank or multiple. Marks per question and negative marking can be set per event (default: none).
- Rank by score. Ties are broken in the order set on the event before the exam: (1) score on the designated tie-break questions; (2) fewer wrong answers; (3) shared rank. A written tie-break answer is not used at the regional rounds, because the sheet has nowhere to write one. The committee should confirm the order (section 18). Example: two students both score 82. If A has 9 of the 10 tie-break questions right and B has 8, A ranks higher. If both have 9, the one with fewer wrong answers ranks higher. If they are still equal they share the rank. This example is one of the automatic tests. Marks are stored as whole numbers (hundredths of a mark) so that no rounding can reorder anyone.
- Students still tied at the qualification cut-off are all shown as tied; the committee's published rule decides whether all go through.

### 10.2 States

| State | Meaning | Who sees results |
|---|---|---|
| Scanning | Sheets are being scanned and reviewed | Nobody; organisers see counts and flags only |
| Reconciled | All checks green | Nobody yet |
| Provisional | Lead organiser has submitted. Submit is refused while a key warning is unacknowledged, an ID change is unconfirmed, a photo has not reached the server or a count does not match | Organisers of the event and Exam Admins; every export is watermarked PROVISIONAL |
| Final | Two admins have approved after the re-check window and the review of ID edits | Same; watermark removed; list locked and fingerprinted |

### 10.3 What the organiser's results show

Rank · WikiScholar ID · name · class · school · district · score · correct, wrong, blank, multiple · qualified or not · and, where they apply, "ID corrected by hand", "attendance changed after closing", "typed in" and "present, no sheet".

Not shown and not exported: guardian name, phone, email, address, gender, anything else from registration.

**The full list** is an internal record. The lead organiser and admins can download it as Excel, CSV and PDF; other organisers see the table on screen. It is never displayed, read out or pinned up. Every download asks for the authenticator code, is logged with who and when, carries a header line "Confidential: children's data" and the downloader's name and time in the footer, and has cells made safe against spreadsheet formulas. The lead deletes their copy when the event closes and confirms that in the system.

**The announcement list** is what is read out or shown at the venue, and nothing else is: prize winners and qualifiers only, in order of placing, by name. It has no score, school, class, district or ID, and nobody who did not qualify. A child whose guardian has not given publication consent appears by WikiScholar ID only.

### 10.4 Other outputs (admins only)

- **Public list:** name and placing only, for the consented winners and qualifiers, as the Youth Safety Policy asks. No school, class, district, ID or score.
- **Aggregate report:** counts and score distributions by region and class, with small groups suppressed, for reports and funders.
- **Question statistics:** for the setters.

### 10.5 After the announcement

- **Re-check window** (proposal: 60 minutes at the venue, then 24 hours by email): limited to identity and mark reading. At the venue the request is written on a paper form. An admin opens the sheet's photo with the read marks drawn on it, beside the paper if needed, and answers within 24 hours; from 9 January the lead can do this on the spot (O12). Requests by email go only to the safety address and are answered only to the email or phone held in the registration record. No sheet image is sent by email; the outcome is described in words.
- **Challenge to a question or key** (proposal: within 48 hours): goes to the academic team. If the key was wrong, two admins correct it, the system re-scores everyone, and the change in ranks is shown before it is applied.
- Prizes already handed over because of an organiser's error are not taken back; corrected prizes are added.
- The final list's fingerprint (a hash of the ordered results) is emailed to the Exam Admins, so a later change in the database would be noticed.

---

## 11. Security

### 11.1 What is protected, and from whom

| Asset | Secret until | Worst case |
|---|---|---|
| Question paper | The exam starts | The round is void and must be re-run |
| Answer key | The exam ends | Same |
| Result integrity | Always | The wrong child wins or qualifies |
| Children's data (candidate lists, sheet photos, results) | Always | Harm to children; breach of the organisation's own policy and of the data-protection law |
| Availability on exam day | Exam Saturdays | No same-day results |
| Accounts | Always | All of the above |

Who might try: a student, guardian or coach who wants the paper early or a result changed; an organiser who wants to help a student or a school; someone who steals or guesses a password, or a phone left unlocked; an outsider attacking the website; a careless insider who shares a file in a chat group. The plan assumes organisers are honest but must not be the only safeguard. The same goes for admins: the two-person rules exist so that one dishonest or careless admin is not enough.

### 11.2 Ten design rules

1. **Secrets stay away from the venue, and where possible off the server too.** Papers and keys never go to an organiser's browser or phone. At the regional rounds they are not on the server before the exam ends either.
2. **Nothing valuable before the bell.** Before exam day an organiser account can see how many candidates its event has and nothing else. On exam day it can see its own event's candidates, which is children's data and is treated as such, and still nothing about the paper.
3. **Least access, for the shortest time.** Per event, per window; accounts switch off afterwards.
4. **Strong sign-in.** Personal accounts, a password only its owner knows, an authenticator code for everyone, a repeat check for sensitive actions.
5. **Evidence for everything.** Each scan keeps its photo; each change keeps before and after, who, when and why; records cannot be edited or deleted by the application.
6. **Two people** for anything that reveals a secret or changes a result, and for giving anyone the power to do either.
7. **Machine readings are never trusted alone** (section 9.3).
8. **All input is hostile** until checked: Excel files, images, form fields, even from signed-in users.
9. **Fail closed, and visibly.** If the time lock, decryption or a permission check cannot be evaluated, the answer is no and an admin is told.
10. **Keep less, delete on schedule.**

### 11.3 Threats and controls

| Threat | Controls |
|---|---|
| Stolen or guessed admin password | Mandatory authenticator code; repeat check for sensitive actions; per-account lockout; a second admin needed for every action in 4.5; alerts; small number of admins. At the regional rounds there is no paper or key on the server to take |
| One dishonest or careless Exam Admin | Cannot create or approve another admin alone, enter or correct a key alone, make results final alone or reset another admin's sign-in alone. Every role grant is emailed to all admins. The registration dashboard's "set password" button is blocked for exam accounts |
| Stolen organiser account or lost phone | Nothing sensitive reachable before the exam ends; no names before exam day; event scope; authenticator code at sign-in; idle lock; admin can sign the account out everywhere; stored scans removed once sent and after 24 hours at most |
| Organiser opens another event's data by changing a link | Every request resolves the event through "events assigned to this person"; other events answer "not found"; an automatic test walks every exam URL as anonymous, registration user and wrong-event organiser |
| Organiser moves a high score to another student | ID edits need a second person **before Submit**, keep the photo, are flagged on the result and reviewed by an admin; attendance cannot be changed by one person after it closes; every present student must have one sheet; the name check; paper sealed and kept |
| Organiser alters answers | Clear marks cannot be overridden by organisers; doubtful-mark decisions are logged with the crop and are not made by the person who scanned that sheet when a third person is assigned; the second pass is independent of the person; the rank-critical list includes every sheet that could still reach the cut-off, so marking a rival's answers "blank" does not escape the check |
| Paper leaked from the system | Regional rounds: the paper is never in the system. Final: download by the named handlers only, with authenticator code, log, alert and copy code; encrypted at rest; PDFs not stored |
| Paper leaked at printing, transport or the hall | Central printing, counted copies, numbered sealed bags, two-person opening, no photos, unused papers held 24 hours (section 14) |
| Key read from a backup or database dump | Regional rounds: no key exists there before the end. Final: stored encrypted with a separate encryption secret that is not in the database; a failure to decrypt is an error, never an empty key |
| Backup storage broken into | The server's own backup login can only add files, not read them, so a leak of that login exposes nothing already stored. Encrypting each backup on the server before upload (January, S9), with the private half kept offline by two people, also protects against a break-in to the storage account itself |
| A paper reused in a later round | One paper per event, enforced; reuse warning |
| Key obtained through the scanner, the confirmation step or a results screen | Key never sent to any client; scans refused before the end; scores only after the end and after the checks; blind confirmation answers only "matches" or "does not match", once per key version |
| Someone changes the end time to release the key early | Moving the end earlier needs a second admin; release also needs the lead's confirmation that sheets are collected; audit entry and alert |
| An exam page reached through the registration address, or a registration session used on the exam address | Exam URLs answer only on the exam address, and every other URL returns "not found" there; a session is tied to the address it was made on; both are in the automatic URL test |
| The photo reader attacked through a crafted image | The reader is a separate process with no database login, no encryption secret, no mail password and no network. The web process hands it a file and reads back a result |
| Malicious upload (image or Excel) | Size, type and dimension limits before decoding; images decoded only in a sandboxed worker without network; Excel read with strict limits; nothing uploaded is ever served back as a page |
| Script injection (XSS) on an exam page | Separate origin; strict Content-Security-Policy (own scripts only, no inline code, no third-party sites); all output escaped; self-hosted fonts; exam pages use their own template, not the dashboard's |
| Forged requests, replayed uploads | CSRF protection on every write; each scan has a unique ID so a retry cannot create a second record; uploads carry a checksum |
| Results or logs changed directly in the database later | Append-only triggers; fingerprint of the final list emailed out; audit entries chained by hash with the latest link emailed out (before the final); nightly backups; a database login for the application that cannot drop the protections (before the final) |
| Outage on exam day | Deploy freeze; fresh backup before each round; photos wait and retry; seal-and-send fallback; offline capture from round 3 at the earliest |
| Fake "scanner" page (phishing) | One fixed address taught in training and shown on the kit card; a link is never sent by chat; the authenticator code |

### 11.4 Work needed in the existing platform first

The exam module raises the value of the whole platform as a target. These are small, separate changes, each with tests, each through a pull request. Not all are needed for 2 January; the last column says when.

| Change | Why | When |
|---|---|---|
| Move Django from 5.1 to the 5.2 long-term-support line | Django's download page lists 5.1 as unsupported since 3 December 2025, so the platform has had no framework security fixes for a year. 5.2 is supported until April 2028. Do this first | Slice A |
| A test copy of the platform: a second set of containers on the same server, its own address, made-up students | There is no staging copy today, and every merge to `main` goes straight to the live site | Slice A |
| Run the tests automatically on every pull request; pin every dependency to an exact version with hashes; run a vulnerability check | Nothing runs the 277 tests automatically today. The requirements file uses open ranges, and the new image libraries add attack surface | Slice A |
| Photos resized on the phone to under 1 MB and sent as ordinary form uploads | The platform accepts 2.5 MB per request and the web server 10 MB; a full-size phone photo would be refused | Slice A |
| Authenticator sign-in, with its secrets in their own encrypted table, required for every exam account | Results are only as safe as the weakest password. The audit log copies every field of the accounts table except the password, so the secret must not live there | Slice B |
| Block "set password" for any account with an exam role; reset by a command on the server. Audit snapshots use a fixed list of fields | A Super Admin can set any account's password today, which would let one person act as two | Slice B |
| Sign-in limiter per account and address, failures only | A venue behind one address would be locked out by the current rule | Slice B |
| "Sign out everywhere" | A lost phone | Slice B. Invitation links: Jan |
| The exam address: its own URL map, sessions tied to the address, its own page template, security headers (CSP, no framing, camera only for itself), a plain "signed out" answer for the scanner instead of a redirect. No Turnstile widget on the exam sign-in: the authenticator code does that job, and it keeps outside scripts off the address | Today one URL map and one session store serve every hostname, the pages send no CSP, and the dashboard template loads fonts from Google | Slice B |
| Exam accounts land on the exam address and have no page on the registration dashboard | An organiser would get "forbidden" on the dashboard today | Slice B |
| A safe-cell helper for all CSV and Excel exports | Stops spreadsheet formula injection in the existing exports as well | Slice B |
| Tighten the staff-only school lookup | Any signed-in account counts as staff there today | Slice B |
| Protection against `TRUNCATE` on protected tables | The current triggers do not cover it | Slice B |
| The exam encryption secret is set on its own, never derived from another secret, and the module refuses to start without it | The existing encryption helper falls back to the site's main secret when its own is empty, and returns an empty value when a secret is wrong | Slice B (for authenticator secrets; later for papers and keys) |
| Check the Cloudflare settings for the exam address: nothing that rewrites pages or injects scripts | Such features would break the strict security headers. No paid Cloudflare feature is used or needed | Slice B |
| A separate database login used only by the deletion job | Protected tables refuse deletion by the application, yet the retention promises need deletion | Jan (by 16 Jan) |
| Test one restore of a backup. Then encrypt off-site backups on the server before upload | The nightly copy relies on the storage provider's encryption. The server's backup login cannot read it back, but someone who got into the storage account could | Restore test: Slice A. Encryption: Jan (by 30 Jan) |

### 11.5 Life of an answer key

**Regional rounds (late key):** written by the setters → the paper tool makes the fingerprint and the sealed key sheets → fingerprint registered on the event → exam runs → paper ends and the lead confirms the count → two admins type the key → server checks both entries against each other and the fingerprint → server scores → key warning acknowledged → results provisional → corrections (if any) by two admins with history → at the end of the edition the questions can be published and the key archived.

**Final (uploaded key):** upload → answers split off and encrypted → blind confirmation by the second handler → masked everywhere → exam runs → end time passes on the server clock and the lead confirms → then as above.

### 11.6 Limits: what this does not protect against

- **Someone with full control of the server** can read anything on it, including the key before the exam. The encryption protects backups and database copies, not a compromised server. At the regional rounds there is no paper or key on the server before the exam ends (8.6), so such a person could change results or read children's data but could not leak a paper. For the final the committee chooses (decision 25).
- **Two Exam Admins acting together** can do anything.
- **A registration Super Admin, or anyone who can run commands on the server,** can in the end give themselves any role. The controls only make that visible: every role grant is written to the audit log and emailed to all Exam Admins.
- **At the first rounds one program reads the sheets.** A fault in it that the review, the second pass and the name check all miss would be found only by the hand marking of verified mode.
- **A photo of the paper** taken in the printing room or the hall is outside any software.
- **A wrong but plausible ID fixed by two colluding organisers** would pass the software checks; the admin review of ID edits and the kept paper are the answer.

---

## 12. Privacy and child safety

Every participant is under 18. The Youth Safety Policy and the privacy policy apply to this system as they do to registration.

### 12.1 What data the module holds

| Data | Where | Who can see it | Kept until |
|---|---|---|---|
| Candidate list per event (the field set in 13.3; a snapshot) and the consent record | Database | Exam Admins; the event's organisers from exam day | A child who does not go through: deleted or made anonymous within three months of their own round. Qualifiers: within three months of the final |
| Attendance | Database | Same | Same |
| Sheet photos (bubbles, ID, handwritten name and school) | Files on a server volume that only the exam processes can read, outside the daily database backup and not copied off the server (decision 14). Encryption of these files at rest is added in January | Exam Admins; the event's organisers until results are final, one sheet or crop at a time, never in bulk | Results final + 14 days; never more than 30 days after the event unless a dispute is open on that sheet |
| Readings (which bubbles) and decisions | Database | Exam Admins | As the candidate list; then only anonymous question statistics |
| Results | Database | Exam Admins; the event's organisers | As the candidate list |
| Scans waiting on a phone | The browser's storage on that phone | The signed-in organiser | Until the server confirms receipt; removed by the scanner itself after 24 hours at most |
| Printed registers and desk labels | Paper, in numbered copies | Check-in staff and invigilators on the day | Returned in the sealed envelope with the sheets and shredded with them |
| Consent slips | Paper, kept by the admins | Exam Admins | As long as the data they cover, then shredded |
| Paper sheets | Sealed envelope, locked storage | Two-person access | Shredded after the edition's last appeal date plus a fixed period, with a record |
| Result files downloaded by the lead organiser | Their device | Them | Deleted when the event closes; the lead confirms it in the system |
| Backups | Nightly database copies on Amazon storage in India (Mumbai), removed after 30 days | Nobody routinely | Anything deleted from the server lives up to 30 days longer here. The dates in this table allow for that |
| Audit log | Database | Exam Admins | Kept; written so that it holds IDs and actions, not names or contact details |

The policy says registration data is deleted within three months of "the event ending". For a competition with rounds from January to May that needs saying more exactly. The plan's proposal (decision 18): for a child who does not go through, the exam module's readings and results are deleted or made anonymous within three months of their own round; for qualifiers, within three months of the final. Whether the wording can be changed for data already collected is a question for the lawyer, and any change is emailed to all registered guardians, not only those invited to a regional round.

Protected tables refuse deletion by the application. Deletion is therefore done by a separate job under its own database login, started by hand with two admins present, and every run leaves a record (13.2). The registration platform itself has no deletion job yet, and its audit and edit-history tables keep names. A dated work item for that purge, before the final, lies outside the exam module but is needed for the policy's promise to be kept at all.

### 12.2 Consent and notice (needs a lawyer)

Desk research for this plan (section 19; not legal advice) found that Bangladesh's Personal Data Protection Act, 2026 treats everyone under 18 as a child, requires a parent's or guardian's consent for processing a child's data, requires people to be told the purpose and the retention period, and requires that automated processing is not done without telling them. Rules under the Act had not been issued when checked.

The consent given at registration was written for registration. Photographing answer sheets, machine marking, organiser access and publishing winners' names are new uses. The plan therefore includes:

- an **exam-stage notice for guardians**, in plain Bangla, sent with the regional-round invitation: what is on the sheet, that it is photographed on an organiser's phone inside the system and marked by software with people checking doubtful marks, who can see it, where it is stored, which outside companies handle the data and in which countries (12.3), when it is deleted, and how to ask questions or object (safety@wikischolar.bd);
- a **signed consent slip** sent with the invitation and collected at check-in, then entered in the consent record (feature A22): one tick for the exam stage and a separate, optional tick for publishing the child's name and placing. An online form with a one-time code can replace the slip later;
- a rule for a child without a slip (decision 1). The plan's assumption: a guardian who is present signs at check-in. Otherwise the child sits the exam, and the sheet is sealed apart, not photographed and not scored until a guardian signs. In the count that child is "present, sheet held";
- a one-line notice on the sheet itself;
- an update to the published privacy policy before 2 January.

Whether the registration consent already covers this, and what form the new consent must take, is a question for a Bangladesh-qualified lawyer. It is listed first among the decisions in section 18 because it has the longest lead time. The lawyer's list also includes the transfer of data outside Bangladesh and the retention wording above.

### 12.3 Built-in protections

- Capture happens inside the web page, so photos do not land in the phone's gallery or cloud backup. Photo mode uses the phone's camera app and may leave a copy on some phones; the device check tests this and the operators' card says to delete it.
- Only the sheet is photographed. Never faces. No location data is attached: the scanner page re-draws each image before storing it and the server re-encodes it again, which strips anything the camera added.
- No names are downloaded to the phone, only the event's list of IDs. Until a photo is sent the phone does hold it, and the photo shows the handwritten name and school. The scanner removes each photo once the server has it, and anything older than 24 hours when it next opens. On sign-out the server also tells the browser to clear everything stored for the exam address.
- No image or name is sent to any outside recognition or AI service: reading is done on the organisation's server and, later, on the phone. The data does pass through or rest with four outside companies, as registration data already does: the cloud host of the server, Cloudflare (which carries all traffic to it), the backup storage in India, and the email provider used for alerts. The guardian notice names them.
- Organisers see the minimum (4.3). There is no bulk download of photos for organisers.
- Exports carry only the columns in 10.3. Funders and reports get aggregates.
- The test copy of the platform uses made-up data only. Sheets filled for the acceptance test carry made-up names and IDs; their photos stay on the server, never in the code repository, and are deleted or replaced by generated sheets before any open-source release.
- Requests from guardians (see, correct, delete, re-check) go through safety@wikischolar.bd as now. A per-student view for admins is built in January; until then an admin answers from the event's result and photo screens.
- Organisers are adults, briefed on the Youth Safety Policy, and sign a short undertaking: confidentiality of papers and results, no copies outside the system, no sharing in chat groups, deletion of downloads.

### 12.4 If something goes wrong

A one-page incident plan, agreed before the first round: who is in charge and who is the deputy; contain first (switch the module off, sign everyone out); record what happened; tell the affected guardians promptly; notify the authorities the law names (the research points to the national data authority and the national computer emergency team; a lawyer should confirm who and how); tell the funder if the grant terms ask for it.

---

## 13. Technical design

### 13.1 Shape

```
Organiser's phone (browser)                 Organisation's server (one VM, Docker)
┌──────────────────────────────┐            ┌─────────────────────────────────────────────┐
│ exam.wikischolar.bd           │   HTTPS    │ Cloudflare → Caddy                          │
│  scanner page (own JS only)   │──────────▶ │   web (Django)                              │
│  photos now; reads marks later│  answers   │     apps/core, registration, …  (unchanged) │
│  local queue (IndexedDB)      │  + photos  │     apps/exams   ← new module               │
│  never has the key            │            │   examworker  (reads photos, sandboxed)     │
└──────────────────────────────┘            │   PostgreSQL  (exam_* tables)               │
                                            │   volume exam_scans (sheet photos)          │
Admin's laptop (browser)                    └─────────────────────────────────────────────┘
  same address, admin pages
```

Inside the module:

```
apps/exams/
  models.py            events, candidates, staff, templates, papers, keys, scans, decisions, results
  services/            events, candidates, papers, keys (time lock), scans, results, retention
  omr/                 spec.py    sheet options → geometry (one source for PDF and reader)
                       render.py  geometry → PDF (Typst)
                       read.py    photo → marks (server reader)
                       worker.py  watches a folder, reads each photo, writes a result file
                       (no Django imports here: this folder is the future open-source engine)
  views/               admin pages, organiser pages, scanner API (JSON)
  templates/exams/     the module's own base template (no outside fonts, no inline script)
  static/exams/        scanner.js, reader.js, service worker, fonts
  management/commands/ purge_exam_data, exam_bootstrap_admins, exam_reset_signin
  tools/paper_tool.py  the paper tool of 8.6, for an admin's computer; uses omr/ and the paper template only
```

One file, `omr/spec.py`, turns the sheet options into exact positions in millimetres. The PDF, the phone reader's layout file and the server reader all come from it, so they cannot drift apart.

The reader runs in the `examworker` container as a plain Python process. It is not a Django command, so it gets no database settings and none of the platform's secrets, and the container is started without the platform's environment file. The web process saves each photo into a shared folder and picks up a small result file; that folder is all the two share.

The service worker file of the offline scanner is served from the root of the exam address, because a browser lets a service worker control only pages at or below its own path.

### 13.2 Data model (main tables)

| Table | Holds | Notes |
|---|---|---|
| `exam_events` | Name, region, venue, date, start, end, scan window, question count, marks rule, tie-break rule, prize places, qualifying places, sheet version, paper code and fingerprint, the lead's "sheets collected" confirmation, state | |
| `exam_event_staff` | Event, person, lead flag, valid from and until, assigned by, removed by | The only source of an organiser's access |
| `exam_candidates` | Event, student (protected link), snapshot of the basic field set (13.3); consent record (exam stage, publication, who signed, when, notice version); present flag; checked in by | One row per student per event |
| `exam_omr_templates` | Options, computed geometry, version code, checksum, published by, in-use flag | Never edited after publishing |
| `exam_papers` | Event, version, encrypted questions, state, uploaded by | |
| `exam_answer_keys` | Paper, version, encrypted answers, confirmed by, reason for change | Each correction is a new row |
| `exam_secret_access` | Who entered, viewed or downloaded what, when, why, copy code | Insert-only |
| `exam_role_grants` | Person, role, proposed by, approved by, time | Insert-only |
| `exam_otp_devices` | Person, encrypted authenticator secret, encrypted recovery codes | Kept off the accounts table (4.4) |
| `exam_devices` | Event, person, device ID, device-check result | |
| `exam_scans` | Unique ID from the phone, event, device, operator, pass (A or B), time, photo reference and checksum, sheet version | Insert-only |
| `exam_scan_readings` | Scan, reader (server or phone), reading, quality numbers | Insert-only. The server's reading arrives after the scan row exists, so it is its own row |
| `exam_sheets` | Event, candidate, the scans that belong to it, state | One per present candidate when all is well |
| `exam_decisions` | Sheet, question or ID, old and new value, reason, decided by, crop reference | Insert-only |
| `exam_attendance_changes` | Candidate, old and new mark, reason, changed by | Insert-only; used once attendance has closed |
| `exam_confirmations` | The decision or attendance change confirmed, by whom, when | Insert-only. A second person's confirmation is a new row, not an edit |
| `exam_results` | Event, candidate, counts, score, tie-break values, rank, key version, flags | Rebuilt on re-scoring; history kept |
| `exam_result_releases` | Event, state, approved by, fingerprint, time | Insert-only; the second admin's approval is a second row |

The application's database login cannot delete from any of these tables and cannot update the insert-only ones. That is why anything that happens later (the server's reading, a confirmation, an approval) is stored as a new row and not as a column filled in afterwards. Tables holding personal data (candidates, sheets, scans, readings, decisions, results) can be emptied or made anonymous only by `purge_exam_data`, which runs under a separate database login, is started by hand with two admins present and writes a record of what it removed. The release, role-grant and secret-access tables are never purged; they hold IDs and actions, not names. Students are linked with "protect", as the notification module already does, and results still show a student who is archived later.

### 13.3 Changes outside the module

- **Core:** an `exam_role` field on staff accounts (none, organiser, exam admin) beside the existing role; a registration role "none" for exam-only accounts; exam permission codes; the sign-in changes in 11.4. The core account service offers the exam module only what it needs: create an exam-only account, set or clear its exam role, sign it out. Authenticator secrets live in the exam module's own table.
- **Registration:** three read-only functions (`student_by_wsid`, `students_by_ids`, `basic_info`) that return only the **basic field set**: WikiScholar ID, name, class, section, school, roll, SID, district and region. The exam module calls these and never reads the students table directly. This one list is what the candidate snapshot stores, what organisers see, what ID correction compares and what results show. A student may be registered with an SID and no roll, so both are carried.
- **Dashboard:** one navigation entry, through `register_nav`, that takes an Exam Admin to the exam address; nothing else.
- **Deployment:** the second hostname in Caddy and Django; a middleware that chooses the URL map by hostname; a new `examworker` container; a new volume for photos; three new settings (`EXAM_HOST`, `WS_EXAM_KEY`, `EXAMS_ENABLED`); a second set of containers as the test copy.
- **Documentation:** PROJECT_GUIDE, ARCHITECTURE, DATABASE, schema, README, environment examples and CHANGELOG, including a written exception to the "all stored text is English" rule for exam content and to the "nothing is hard-deleted" rule for the deletion job.

The older cPanel deployment target cannot run the image-reading parts. The module is switched off there.

### 13.4 New software dependencies

| Package | Use | Licence | Where it runs |
|---|---|---|---|
| `typst` (Python package) | Sheet and paper PDFs with correct Bangla shaping | Apache-2.0 | web (sheet); the paper tool |
| `segno` | The QR code for setting up an authenticator, drawn on the server so that no outside service sees the secret | BSD | web |
| `numpy`, `opencv-python-headless` | Server reader | BSD, Apache-2.0 | examworker only |
| `openpyxl`, `defusedxml` | Reading the question Excel with limits; writing result Excel | MIT, PSF | the paper tool; web |
| Bangla and Latin font files | PDFs and the scanner page | SIL Open Font License | bundled, never fetched at run time |

The phone side adds no library: the scanner and reader are a few hundred lines of the project's own JavaScript, in keeping with the platform's no-build-step front end. Authenticator codes follow the open TOTP standard: the maintained `django-otp` package if it fits the platform's own account model, otherwise a short standard-library implementation tested against the standard's published test values. No paid service is added, and nothing in Cloudflare beyond two more DNS records (the exam address and the test copy). The exam sign-in does not use Turnstile.

### 13.5 The scanner's conversation with the server

First version (Padma release):

- `POST` a photo as an ordinary form upload, resized on the phone to under 1 MB, with a unique scan ID made on the phone. Safe to repeat: the server keeps one record per scan ID. The answer, within a second or two, is what the reader made of it (read, doubtful marks, retake, unknown ID and so on).
- `POST` decisions, attendance marks, ID corrections.

The automatic scanner (January) adds:

- `GET` event bundle: sheet layout, the event's expected IDs with their present marks (no names), server time. Cached on the phone for the scan window only.
- `PUT` a scan's reading: unique scan ID, which bubbles, ID read, quality numbers, checksum of the photo. A few kilobytes. Safe to repeat.
- `PUT` a scan's photo: the JPEG. Safe to repeat; the server compares the checksum.
- `POST` decisions, attendance marks, ID corrections.
- Every answer is JSON with an explicit "ok" and receipt. An expired session gets a clear "sign in again" answer, and the queue stays intact; nothing is treated as sent until the receipt arrives. After signing in again the page fetches a fresh request token before it sends the queue.

### 13.6 Capacity

One event is about 100 sheets, 200 photos with two passes, 60 to 100 MB, and a few seconds of server reading in total. A full edition is under 1 GB of photos, all deleted on schedule. The existing server (2 vCPU, 8 GB) is not stretched by this.

### 13.7 Build notes

Points the research and fact-checks turned up that are easy to get wrong. They are for the developer; the committee can skip them.

**PDF engine (Typst through the `typst` Python package)**

- Pin the package to one exact version (0.15.2, which carries Typst 0.15.1) and proof only with that wheel. The command-line Typst has different hyphenation data and can break lines differently.
- Always pass `timestamp=`. Without it the current time is written into the file, so the same input gives different bytes. The stored bytes of the published sheet are the record, not a re-render.
- Pass `root=` a dedicated empty folder (the default is the working directory). Inputs given as a dictionary are text only, so a logo must be a file under that root.
- Use a closed font set: `typst.Fonts(include_system_fonts=False, include_embedded_fonts=False, font_paths=[...])`, with the static Noto Bengali files from the notofonts repository. Tiro Bangla has no bold.
- Typst's default black is a grey profile, not the black plate. Write black as `cmyk(0%, 0%, 0%, 100%)` and check the output by program. Tints are stored in 8 bits, so compare colours with a tolerance. A4 is 595.2756 × 841.8898 points; compare with a tolerance too.
- Keep approved reference images of Bangla conjuncts and re-check them on any version change. An older Typst broke conjuncts in Noto Serif Bengali (issue 5023, fixed in 0.12), and the text-shaping library it uses was archived in July 2026 with its replacement still pending, so an upgrade is not routine.
- No `@preview` packages, nothing fetched at run time, no PDF/X output.

**Excel (openpyxl)**

- Open in normal mode with `rich_text=True`. Read-only mode silently drops superscripts and subscripts.
- Refuse any cell whose `data_type` is `'f'` (a formula). Normalise text to NFC, not NFKC.
- Look inside the zip before parsing (member count and sizes). Check at start-up that the XML library is Expat 2.7.2 or newer.
- The size of the letters inside bubbles and the line spacing of the chosen fonts have not been measured; the bench test fixes them.

**The existing platform**

- The `forbid_delete` and `ws_append_only` triggers refuse every UPDATE and DELETE, do not cover TRUNCATE, and the application's database login owns the tables. The deletion job needs its own login and a deliberate, tested way through.
- There is one `ROOT_URLCONF` and one `LOGIN_URL` today. The exam address needs a middleware that sets the URL map per request, its own sign-in view, a cookie with no shared domain, and the hostname stored in the session and checked.
- Django's 2.5 MB limit applies to request bodies that are not file uploads, and the web server allows 10 MB. Send photos as multipart file fields.
- The shared container settings pass the whole environment file to every container. The reader's container must not use that block.
- The encryption helper in `apps/core/crypto.py` falls back to the site secret when its own is empty and returns an empty string on a wrong secret. The exam module must do neither.

---

## 14. Exam-day operations

Software alone does not make an exam secure or quick. This section is the outline of the operating procedure; the full checklists and the one-page operators' card are a deliverable of Slice C.

### 14.1 People, for about 100 candidates

| Role | Number | Travels to every round? | Notes |
|---|---|---|---|
| Lead organiser | 1 | Yes | Submits results; holds the sealed materials with a second adult |
| Scanner operators | 2 | Yes | Certified on the test deck; their own device-checked phones travel with them |
| Verifier | 1 | Yes | Handles the exception tray, counts and the paper side of checks |
| Reserve | 1 | Yes | Trained as an operator; carries the spare phone |
| Invigilators | 4 to 5 | Local | At least one per 30 candidates and never one adult alone with children |
| Check-in | 2 | Local | After check-in they do the rank-critical check, because they have not scanned |
| On-call Exam Admins | 2 | No (by phone) | Reachable from the start until results are announced; they enter the key and answer the key warning |
| Subject contact | 1 | No (by phone) | Someone from the question-setting team who can rule on a doubtful key during the same window |
| Safety contacts | 2 | Local | As the Youth Safety Policy requires |

The five who travel are the same people at every round, so that the people and phones that passed the acceptance test are the ones used. Local volunteers do check-in and invigilation and need no system account.

### 14.2 The scanning kit

One kit travels with the team. Two phone stands (30 to 35 cm), two dark matt boards with a corner stop, a matt black frame or four weights to hold a curled sheet flat, two or four small diffused lights, a pocket router with SIM cards from two operators, two power banks and charging cables, four labelled trays (IN, DONE, EXCEPTION, VOID), numbered tamper-evident envelopes, the **test deck of about 20 real pen-filled sheets** with known answers (ticks, dots, faint marks and cross-outs among them), the operators' card, 120 black ballpoint pens, the lead's sealed recovery codes, spare registers and re-check forms. **A spare phone that has passed the device check is required**, not optional. About Tk 17,000 to 27,000 without the spare phone. The venue provides a room away from students and guardians, with a door that locks.

### 14.3 The paper side

- Question papers are counted into numbered sealed packets by the named handlers, and counted again at the venue when the lead and a second adult open them. Every paper is collected and counted back at the end; none leaves the hall.
- Count answer sheets handed out, used, spoiled and unused; the sum must match before students leave.
- A spoiled sheet is marked VOID, signed by two adults and replaced (not in the last ten minutes).
- Sheets travel from hall to scanning room in an envelope carried by two adults, with a signed count.
- After scanning: back into the envelope in register order together with the registers, numbered seal, count and two signatures across the flap. Paper is the master record until results are final, and is shredded with a record at the end of the edition.
- Nobody photographs papers or sheets with a personal camera.

### 14.4 When something goes wrong on the day

| What happens | Who decides | What to do |
|---|---|---|
| A phone dies, overheats or is dropped | Operator | Sign in on the spare phone and carry on. Photos already sent are safe on the server; any sheet not yet confirmed on screen is photographed again. The server ignores a repeated sheet |
| The lead's phone is lost or its authenticator fails | Lead | Use a sealed recovery code. If those are gone too, an on-call admin moves the lead mark to another organiser |
| The connection drops | Operator | Keep photographing; photos wait on the phone and go when the second SIM or the venue's network works. If nothing connects for 20 minutes, go to "seal and send" |
| One sheet will not read after three tries | Verifier | Two people type it in separately (O14) |
| A present student has no sheet | Lead and a second adult | Record "present, no sheet" with the reason |
| The count does not match and is not resolved in 15 minutes | Lead | Stop. No announcement. Seal and send |
| The test deck fails on both phones and the spare, or more than 5 sheets in 100 will not read | Lead | Stop scanning. Seal and send |
| The two checkers disagree on a rank-critical sheet and the paper does not settle it | Lead with the on-call admin | That placing is announced as "under review"; the rest go ahead |
| The key warning is not cleared by the subject contact | On-call admin | No announcement of placings that depend on the question; the families are told results follow within three days |
| An admin cannot be reached to enter the key | Lead | Scanning and review go ahead without scores; announce when the key is in, or seal and send |

**Seal and send** means: results are not announced; sheets go sealed to headquarters and are read through the scanner-upload path with full review. If the reader itself cannot be trusted, headquarters uses **double manual marking**: two sealed answer overlays, two independent markers per sheet and a third person to reconcile. About four person-hours per pass per 100 sheets; not a same-day method.

### 14.5 Platform rules around a round

- **Friday gate before every round**, decided by the named person: the travelling team and both on-call admins confirmed; phones passed the device check on the test copy; kit packed; papers sealed and counted; key copies with the two admins; the fingerprint registered; no change waiting to be deployed.
- No deployment from Friday morning until results are submitted. The server deploys whatever is on `main`, so `main` is frozen by agreement.
- A fresh database backup, restore-tested, on Friday; another as soon as scanning closes.
- A full rehearsal on the test copy with made-up data before the first round.
- After each Saturday: a short debrief, fixes early in the week, freeze again on Friday.

---

## 15. Testing and acceptance

### 15.1 Automated tests (with the code)

- Permissions: every exam URL tried as anonymous, registration Viewer, registration Admin, registration Super Admin without an exam role, organiser of another event, organiser outside the window. The list of URLs is collected automatically so a new page cannot be forgotten. The same test checks that exam pages do not answer on the registration address and that nothing else answers on the exam address.
- Locks: scanning and key entry tested with injected times just before and just after the end, with and without the lead's confirmation.
- Two-person rules: each action in 4.5 refused when the same account tries to be both people.
- Scoring and ranking: ties, tie-break order with a worked example, cancelled question, key correction.
- Paper tool and Excel parser: a real Excel-saved file, oversized files, broken files, wrong headings, formula cells, old non-Unicode Bangla.
- Reader: the synthetic sheet set from the spike kept as a regression suite, with pen cross-outs and coloured-ink answers added; later the acceptance photos, which stay on the server and never enter the code repository.
- Database protections: attempts by the application to edit or delete protected records must fail; the deletion job must succeed under its own database login and leave a record.
- Upload: repeated, reordered and interrupted uploads create exactly one record each.
- Simulation at scale: several thousand generated sheets (hundreds of thousands of questions) read on every change to the reader, with zero silent errors allowed.
- PDFs: every bubble centre in the generated sheet within 0.05 mm of the layout file; only the two permitted inks; approved reference images of Bangla text (conjuncts, reph, vowel signs) compared on every change of font or PDF tool version; no template loads anything from outside the code.

### 15.2 Bench tests (Slice A)

Office-printed copies of the draft sheet, filled with different pens, some handled, curled and folded once, photographed on at least five phones (two cheap Androids, one Android 10 or 11, one mid-range, one iPhone) in a dim room, a bright room and under a ceiling fan. The phones use the plain camera page and the server reader, both as a full photo and at the 1080p size live video gives, because the automatic scanner will later read the same sheet from video and the sheet cannot be changed after 20 December.

Outcomes: the bubble size, line weights, drop-out colour and reader thresholds to freeze; the share of first photos that read, per phone, against a target of nine in ten; and **the first real measurement of how many questions go to a person**, on pen-filled sheets through two captures. Until then the review rate is an assumption (9.5).

The press proof is tested the same way before the run is approved, including a look at whether the colour plate sits where the black plate expects it (7.5).

### 15.3 Acceptance test (before go-live)

- At least **300 sheets from the real print run**, filled by school-age volunteers with the real pens after hearing the real instructions. The volunteers copy a made-up name, school and test ID from a card, so no real child's details are on a test sheet. Their guardians' permission is collected.
- Seeded with every problem: two filled bubbles, pen cross-outs, faint marks, at least 300 lone ticks, crosses and dots, stray marks, blank rows, answers in red, pink and orange ink and in pencil among black ones, wrong and duplicate IDs, a folded sheet, a damp sheet, a black-and-white photocopy, a sheet placed upside down, one sheet held back from the stack.
- Truth established by two people keying independently (60,000 keystrokes between them; allow a day).
- Run through the whole workflow by the travelling team on their own phones.
- **200 sheets are used first; 100 are held back unseen.** If a threshold is changed after the first run, the held-back 100 must pass without further change.
- About 50 sheets each also go through the scanner-upload path (scanner set to colour, 300 dpi), because the fallback uses it.

Pass conditions:

1. No wrong answer and no wrong ID left unflagged.
2. Every seeded problem flagged or handled as the published marking rule says.
3. The final answers after human review match the truth, with no more than 1 difference in 2,000 questions. This measures the people's decisions as well as the reader.
4. No more than about 1 question in 100 sent to a person. More than that does not fit the time in section 5.
5. The same sheet never read differently on two captures without a flag.
6. The team's time from counted stack to Submit is recorded.

What a clean run proves: with 300 sheets (30,000 questions) and no silent error, we can say with 95% confidence that fewer than 1 question in 10,000 is silently misread and fewer than 1 sheet in 100 gets a wrong ID unnoticed. In plain terms that is **at most about one wrong answer and one wrong ID per round**. The figure assumes errors are independent; in practice they cluster on bad sheets, so the real assurance is somewhat weaker. It cannot show zero, which is why the roster checks and the rank-critical check stay, and why Padma is marked again by hand. The result applies to the phones that took part. Any other phone must first pass the test deck (9.7).

The automatic scanner gets its own acceptance test in January: the held-back sheets, plus running beside the official method for one whole round.

### 15.4 Go or no-go gates (Wednesday 30 December, evening)

Decided by the person named in decision 24, or their deputy. Wednesday, not Thursday, so that a working day is left before the Friday holiday.

1. Acceptance test passed on sheets from the real print run.
2. The test deck reads correctly on the team's phones and the spare.
3. The travelling team takes 100 sheets from a counted stack through both phones in about 20 minutes and reaches Submit within 65 minutes of that count.
4. Closing the browser, restarting or swapping a phone in the middle loses nothing and duplicates nothing.
5. A tester who is not the developer cannot see names before exam day, cannot scan before the end, cannot open another event and cannot reach any registration page from an organiser account.
6. Every ID change and attendance change shows who, when, before, after and the photo; authenticator sign-in is on for every exam account; test accounts are removed.
7. Operators certified; lead trained; two on-call admins and the subject contact named.
8. Sheets and papers counted and sealed; kit packed; pen rule sent to candidates; the paper's fingerprint registered.
9. Venue: lockable scanning room, lighting tested, connection tested with both SIMs.
10. Policies published: marking rule, tie-break, provisional results and re-check, retention. **Guardian notice sent, and the consent slip ready to collect at check-in**, or the committee holds a lawyer's written view that it is not needed.
11. Fallback marking timed on 20 sheets, and the people who would do it named.
12. Photos confirmed absent from the phone gallery after sending.

| If this fails | Then |
|---|---|
| Gates 1 to 4 | Padma is photographed at the venue only as a record, or not at all; sheets are sealed and sent; results within three days by the scanner path or double manual marking |
| Gates 5 or 6 | The system is not used until fixed; same as above |
| Gate 7 | The round can run only if the missing person is replaced by Friday's round gate |
| Gates 8 to 10 | Not software: the round itself is at risk; the committee decides |
| Gates 11 or 12 | Fix before Friday, or no scanning at the venue |

### 15.5 Security testing

Before go-live: a second person tries the list in 11.3 against the test copy (wrong-event links, early scans, a second account approving its own proposer, an organiser session on the registration address, oversized and malformed uploads, script in a name, formula in a name). Before the final, when papers and keys are first held on the server: the same person tries to get a paper or key early, and an outside review of the exam module is commissioned.

---

## 16. Delivery plan

### 16.1 Slices to the first round

Working days for one developer: Slice A has six, Slice B five, Slice C four. Fridays and Saturdays are the weekend; 16 and 25 December are public holidays.

| Slice | By | Contents | Usable result |
|---|---|---|---|
| **A** | Mon 14 Dec | Decisions made; **two press quotes in hand (9 Dec)**. Test copy of the platform (S12). Django 5.2 upgrade. Sheet layout and PDF generator (A5); **style frame approved by the committee**. Server reader as a separate process (S3, S5). Plain camera page and scanner-image upload (A17); review list (O7). Bench test on five phones. | Photos of sheets can be read and reviewed at headquarters |
| **B** | Tue 22 Dec | **Sun 20 Dec: sheet frozen and sent to the press; the proof is photographed with the plain camera page and read by the server before the run is approved.** Exam address and its separation (S11, S7). Accounts, authenticator, roles (A3, A4, S1). Events, candidates, consent record, register (A1, A2, A22, A23). Attendance (O1, O3). Paper tool (A26). Late key, scoring, provisional results, exports, announcement list, audit view and alerts (A25, A20, A10, A14, A24, A15, O11, S2, S4). No deployment on 18 and 19 December (online round). | A round can be scored, with an admin sorting out problem sheets afterwards |
| **C** | Sun 27 Dec | The organiser's flow: guided capture with retry (O4, S6), exceptions (O5), ID correction (O6), review queue (O7), reconciliation (O8), name check (O13), device check (O2). Then second pass (O9), on-screen rank check (O10), typed entry and "present, no sheet" (O14), key warning (A11), key correction (A12). Operators' card and checklists. **Printed sheets delivered by Thu 24 Dec.** | The full exam-day flow |
| Test | Mon 28 to Wed 30 Dec | Acceptance test on real sheets; rehearsal with the travelling team on the test copy; security checks; fixes | |
| Gate | Wed 30 Dec, evening | Go or no-go | |
| Padma | Sat 2 Jan | First round, verified mode | |

**If Slice C runs short, cut in this order.** Each cut has a stand-in by hand for Padma, and each must be built before the round named.

| Cut | Stand-in at Padma | Build by |
|---|---|---|
| Key correction (A12) | The developer corrects the entry on the server under two admins' written approval | 9 Jan |
| Key warning (A11) | The subject contact checks the top five sheets against the paper by eye before Submit | 9 Jan |
| Typed entry (O14) | The sheet is hand-marked at headquarters; that child's result is "to follow" | 9 Jan |
| On-screen rank check (O10) | The two checkers use the paper sheets and a printed list of the read answers | 9 Jan |
| Second pass (O9) | None on the day; verified mode's full hand marking covers Padma only | 9 Jan |

Nothing above this line can be cut: without capture, ID correction, review, reconciliation and the name check there are no same-day results.

The order is deliberate: the **server reader and review list come first** because every later path, including the fallback, depends on them, and the sheet must be proven on real phones before it is frozen.

**Printing.** The latest acceptable delivery is Saturday 26 December. If the press cannot guarantee that in writing, the first lot is printed digitally (a colour laser print of the same file, with the drop-out colour made from magenta and yellow only), which must pass the same bench test. The first order is about 500 sheets (Padma, the acceptance test, spares). The remaining 1,000 or so are ordered after the 2 January debrief. The intention is still one sheet for the whole edition; ordering in two lots only keeps a correction possible if Padma shows a real fault.

This remains a tight plan. The two things most likely to slip are Slice C and the printed sheets.

### 16.2 After the first round

| Phase | When | Contents |
|---|---|---|
| **Jan** | Between rounds, each item dated in section 6 | Final approval and review screens (6 Jan); organiser re-check screen, web publication list, anything cut from Slice C (9 Jan); invitations by email and the photo deletion job (16 Jan); live event view and question statistics (23 Jan); encrypted off-site backups (30 Jan). **Automatic offline scanner:** built in the first two weeks, runs beside the official method at Teesta (9 Jan) or Karnaphuli (16 Jan), official only after its own acceptance test |
| **Final** | February to April | Papers and keys on the server as the brief describes (A6 to A8, A20 warning, A21); stricter database login for the application; hash-chained audit log; outside security review; sheet-fed scanner workflow; open-source release of the OMR engine and the data-free Toolforge page; passkeys as a second step |
| Final day | 8 May | National final: scanner and phone pass; two-admin approval on site. The committee chooses between the uploaded key and late key for this event (decision 25) |
| Close | Within three months of the final | Deletion of exam and registration data per policy; sheets shredded with a record; a short report of what worked |
| **2028** | Next edition | Full sheet designer; paper sets with shuffled order |

Tuning the reader on real round photos is done on the server only. The photos never go to a developer's laptop.

### 16.3 Costs

| Item | Cost |
|---|---|
| Hosting, database, Cloudflare | None beyond today. Free plans only; no paid feature is used. |
| Software licences | None; all open source |
| Printing about 1,500 two-colour sheets in two lots | Two quotes by 9 December |
| Scanning kit | About Tk 17,000 to 27,000; one kit travels |
| Spare Android phone | About Tk 10,000 to 15,000, unless a team member has a third suitable phone |
| Pens, tamper-evident envelopes, question-paper printing | Small; about Tk 2,000 to 3,000 a round |
| Sheet-fed scanner for headquarters and the final | About Tk 45,000 to 55,500 (optional, recommended for the final) |
| Lawyer's review of the notice and consent | To be quoted |
| **Total without the scanner, the sheet printing and the lawyer** | **About Tk 30,000 to 60,000 for the six regional rounds** |

---

## 17. Main risks

| Risk | Likelihood | Effect | What the plan does |
|---|---|---|---|
| Not ready by 2 January | **High** | No same-day results at Padma | Smaller Padma release; cut order with stand-ins; fallback on the same sheets; invitation already says results may follow within three days |
| Real marks, pens and light behave worse than the simulation | Medium | More doubtful marks; slower | Bench test in week one; acceptance test on the real print run; stands and lights in the kit; second pass; pens supplied |
| More questions go to a person than the timetable allows | Medium | Results later than 75 minutes | Review rate measured in the bench test; strict marking rule; time recorded at the acceptance test |
| Printed sheets late or badly printed | Medium | No test on real sheets | Two quotes with a guaranteed date; press proof first; digital print as the stand-in; first lot of 500 |
| Colour plate printed out of place | Medium | Filled marks read lighter | Tolerance in the press note; register mark on the sheet; proof and run samples checked (7.5) |
| Wrong student credited | Low with the checks | A child loses a place | Register, attendance that closes, one-sheet-per-student rule, handwritten crop, second person before Submit, name check, admin review, kept paper |
| Paper leaked through people | Low to medium | Round void | Paper made off the server by named handlers; sealed numbered packets; two-person opening; a reserve paper for each round |
| Admin account taken over | Low | At regional rounds: results could be tampered with, but no paper or key is there to take | Authenticator for all; two-admin rules; alerts; few admins |
| A dishonest admin | Low | Could tamper with one step | Two-person rules; approved role grants; logged evidence; limits in 11.6 |
| Guardian consent not in place | Medium | Unlawful processing; complaints | Lawyer this week; notice with the invitation; slip at check-in; consent record |
| No connection at the venue | Medium at Padma | Scanning waits | Router with two SIMs; photos wait and retry; seal and send after 20 minutes; offline scanner from round 3 |
| No power at the venue | Low to medium | Delay | Power banks; phones charged; lights are battery powered |
| Volunteers skip checks under time pressure | Medium | Silent error | The system refuses Submit until checks are green; fixed travelling team; on-call admins |
| An admin is unreachable at the end of the paper | Low | No scores | Two on-call admins, and a third sealed key copy with another named admin; scanning proceeds meanwhile |
| A deployment breaks the platform before a round | Low | Outage | Freeze from Friday; test copy; module switch |
| Key error found after the announcement | Low | Ranks change in public | Fingerprint check; two entries; key warning before Submit; provisional results; written correction rule |
| A team phone fails | Medium | Slower scanning | Device check; required spare phone |

---

## 18. Decisions needed

| # | Decision | The plan's assumption | Needed by |
|---|---|---|---|
| 1 | Guardian notice and consent for the exam stage: wording; whether registration consent is enough; **how it is recorded; what happens to a child without it** | A notice with the invitation; a signed slip collected at check-in and entered in the consent record; a child without a slip sits the exam, and the sheet is held unphotographed and unscored until a guardian signs | Lawyer's view by 13 Dec |
| 2 | Module in the registration platform at `exam.wikischolar.bd`; no data on Toolforge | Yes | Now |
| 3 | Pen or pencil | Black ballpoint, supplied at the venue | 9 Dec |
| 4 | Most questions a 2027 paper can have | 100 | 9 Dec |
| 5 | Handwritten fields on the sheet; student signature or not | Name, school, class, roll/SID, date, invigilator signature; no student signature | 14 Dec |
| 6 | Set code on the sheet (needed if any later event may use several paper versions) | Printed on the sheet, unused in 2027 | 14 Dec |
| 7 | Two-colour printing; the drop-out colour (rose or marigold) on a style frame; the press, **with price and guaranteed delivery date from the two quotes** | Rose and black | Quotes 9 Dec; decision 14 Dec |
| 8 | Marking rule, printed on the sheet and read out | Only a filled bubble counts; two filled bubbles earn nothing; an answer cannot be changed; a tick, cross or dot may not be read | **14 Dec** |
| 9 | Tie-break order; what happens to ties at the cut-off | Marked tie-break questions, then fewer wrong answers, then a shared rank; nobody is dropped by a coin toss. No written tie-break at regional rounds | 20 Dec |
| 10 | Who prints the papers; whether any organiser may ever receive one | The named handlers, centrally; never | 20 Dec |
| 11 | Who the three to five Exam Admins are | | 14 Dec |
| 12 | What is announced at the venue, and the re-check window | Prize winners and qualifiers only, by name where publication consent is held; re-check by paper form at the venue for 60 minutes and by email for 24 hours | 20 Dec |
| 13 | Second pass on a second phone as the default | Yes | 27 Dec |
| 14 | A second copy of sheet photos: **(a)** an encrypted copy on the Amazon storage in India used for nightly backups, deleted on the same day as the server copy and named in the guardian notice, or **(b)** no second copy, relying on the sealed paper sheets | **(b)**. Photos are kept until final + 14 days | 20 Dec |
| 15 | Budget (16.3); sheet-fed scanner for headquarters | Kit and spare phone now; scanner before the final | 14 Dec |
| 16 | Are the rounds on different Saturdays, with one team travelling to all of them? **Who are the five?** | Yes | 14 Dec |
| 17 | The platform can also be installed on a second, simpler kind of hosting (cPanel). Does the exam module need to work there? | No; the exam module runs only on the main server | Now |
| 18 | Privacy policy: exam data of a child who does not qualify is deleted or made anonymous within three months of **their own round**; qualifiers' data within three months of the final. The change is emailed to all registered guardians | Yes | Before 2 Jan |
| 19 | Second sign-in step for exam accounts | Authenticator app for everyone; no emailed codes | 14 Dec |
| 20 | A check digit on the regional admit card, with a seventh bubble column | No | 14 Dec |
| 21 | How many ID digits are bubbled | Six; five if no 2027 ID passes 099999 when registration closes | 14 Dec |
| 22 | Named handlers for each paper; a reserve paper for each round | The setters, one printing admin, one witness; yes | 20 Dec |
| 23 | Typeface of the question paper | Noto Sans Bengali, after a test print | 20 Dec |
| 24 | **Who decides go or no-go** on 30 December and at each Friday gate, and their deputy; who leads if something goes wrong (12.4) | | 14 Dec |
| 25 | **Late key for the regional rounds** (1.5). For the final: uploaded key or late key | Late key for all six regional rounds; decide for the final in March | Now |
| 26 | What the invitation says about results | "On the day if possible, otherwise within three days" | Before the invitation goes out |
| 27 | People for the tests: school-age volunteers to fill 300 sheets (26 to 28 Dec), two people to key the truth, a tester who is not the developer, and the headquarters markers for Padma's verified mode | | 20 Dec |
| 28 | Prize places and qualifying places per regional round | 3 and 10, as published | 20 Dec |
| 29 | Who may download the full results | Lead organiser and admins; other organisers view on screen | 20 Dec |

---

## 19. Evidence and sources

### 19.1 Technical spike (6 December 2026)

Files are in the working folder of this planning session and can be moved into the repository when the work starts.

- **PDF generation.** A sheet with 100 questions, the ID grid, the handwritten block and all machine marks fits on A4 with 5 mm bubbles. Typst, called from Python, shaped the Bangla correctly (conjuncts, reph, vowel signs) with exact millimetre positions and two inks.
- **Simulated reading.** Each sheet is filled by program, "photographed" with random tilt (±6°), perspective, paper curl (up to 0.6 mm), uneven light, a shadow band, blur, noise and JPEG compression, then read.

| Run | Sheets | Questions | Read right, no flag | Sent to a person | Wrong without a flag | Sheets needing a second capture |
|---|---|---|---|---|---|---|
| Realistic mix, 1080×1920 | 120 | 12,000 | 11,935 | 65 | **0** | 4 |
| Realistic mix, 3000×4000 | 120 | 12,000 | 11,927 | 73 | **0** | 1 |
| Harsh mix, 3000×4000 | 150 | 15,000 | 14,391 | 608 | **1** (a tick mark) | 2 |
| Harsh mix, 720×1280 | 150 | 13,200 read | 12,674 | 526 | **0** | 66 on the first try; 18 never |
| Harsh mix with the "any ink" measure, 1080×1920 | 120 | 12,000 | 11,448 | 552 | **0** | 7 |
| Realistic mix, wireframe sheet (plain square marks), 1080×1920 | 100 | 10,000 | 9,943 | 57 | **0** | 14 |
| Realistic mix, wireframe sheet, 720×1280 | 100 | 9,800 read | 9,735 | 65 | **0** | 19 on the first try; 2 never |
| Harsh mix, wireframe sheet, 1080×1920 | 100 | 10,000 | 9,545 | 455 | **0** | 15 |

Clean single marks: every one read correctly with none flagged in the realistic runs at 1080p and 12 megapixels. IDs: none wrong without a flag in any run. Reading took 0.1 to 0.3 seconds a sheet in Python.

Lessons taken into the design: never read a sheet whose timing marks are not where they should be (an early version without that check misread five badly straightened sheets); do not print a QR code near the corner marks (its patterns were mistaken for them), use a simple form code instead; set thresholds per sheet, not globally; add an "any ink" measure for ticks and crosses; require 1080p.

**Limits.** Simulated marks are not children's marks. Real paper, ink, glare, focus and cameras are not modelled well. The runs did not include pen cross-outs, coloured ink, a colour plate printed out of place, lens distortion or paper lifted more than 0.6 mm, and the share of marks sent to a person in the "realistic" runs is the share of problem marks that was put in. The numbers show the approach is sound; they do not replace the acceptance test.

### 19.2 Research (6 December 2026)

Ten research threads were run, with the load-bearing ones re-checked against primary sources by a second pass.

**Toolforge and Wikimedia Cloud Services** (re-checked: 23 of 30 claims confirmed, 6 corrected without changing the conclusion, 1 unverifiable)

- Cloud Services Terms of Use, §7.2, §7.3, §9: https://wikitech.wikimedia.org/wiki/Wikitech:Cloud_Services_Terms_of_use
- End User terms: https://wikitech.wikimedia.org/wiki/Wikitech:Cloud_Services_End_User_Terms_of_use
- Toolforge rules: https://wikitech.wikimedia.org/wiki/Help:Toolforge/Rules
- ToolsDB (no offline backups): https://wikitech.wikimedia.org/wiki/Help:Toolforge/ToolsDB
- October 2026 cross-tool flaw (cloud-announce, 19 Oct 2026): https://lists.wikimedia.org/hyperkitty/list/cloud-announce@lists.wikimedia.org/thread/FUKPBXANMVX63DGBNQ2HMNG35PQ3ZBGF/
- October 2026 shutdown: https://wikitech.wikimedia.org/wiki/Incidents/2026-10-21_PHP_security_update/Community
- No service level: https://wikitech.wikimedia.org/wiki/Wikimedia_Cloud_Services_team/Ownership

**Phone scanning in the browser** (re-checked: 22 of 28 confirmed, 5 corrected, 1 refuted and fixed in this plan)

- Camera, storage, wake lock and offline behaviour from MDN browser-compat-data, Apple's Safari release notes, WebKit and Chromium source. Corrections applied here: Chrome on Android does offer a one-time camera grant; Chrome's default back camera on multi-lens Android phones is often not the main lens; iOS 17 is the practical floor.

**How well phone marking works in practice**

- Tuan et al., 2025, 180 sheets of 100 questions: phone 19 to 22 s a sheet end to end, manual 135 to 148 s; share of sheets with no error after one pass: phone 93 to 100%, manual 73 to 78% in three of four passes. https://doi.org/10.51847/8PjaeAguEN
- ZipGrade's own help pages name glare on the mark as the main cause of misreads. https://support.zipgrade.com/hc/en-us/articles/203172135
- Open-source engines: the only phone-oriented one (OMRChecker) claims about 90% on phone images and has no "doubtful" output; the rest are for scanners and under GPL or AGPL. Conclusion: write a small reader for our own sheet. https://github.com/Udayraj123/OMRChecker
- Double entry against looking-over: Barchard and Pace, 2011. https://doi.org/10.1016/j.chb.2011.04.004

**Exam handling**

- JCQ Instructions for Conducting Examinations (count before release, two-person opening): https://www.jcq.org.uk/knowledge-hub/intructions-for-conducting-examinations/
- Cambridge Handbook 2027, sections 4 and 5.
- US Election Assistance Commission, Chain of Custody Best Practices (two signatures, seals).

**Paper and key security**

- Django supported versions: https://www.djangoproject.com/download/
- JCQ Instructions for Conducting Examinations 2026/27, sections 3 to 5 (named handlers, deletion after printing, 60-minute rule, second pair of eyes): https://www.jcq.org.uk/exams-office/ice---instructions-for-conducting-examinations/
- The Daily Star, 3 May 2018, on the government inquiry into the 2018 SSC leaks: https://www.thedailystar.net/frontpage/govt-finds-proof-yet-downplays-it-1571254
- NIST SP 800-63B-4 (emailed codes; session limits): https://pages.nist.gov/800-63-4/sp800-63b.html
- OWASP Application Security Verification Standard 5.0 (object-level authorisation, sessions, file handling, logging).
- Crosby and Wallach, 2009, on tamper-evident logs: https://www.usenix.org/legacy/event/sec09/tech/full_papers/crosby.pdf

**Reading accuracy**

- Loke, Kasmiran and Haron, 2018 (scanned forms: 2 misreads in 6,000 marks from untrained respondents; naive thresholds collapse with print defects): https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0206420
- Paulsen, Overgaard and Lauritsen, 2012 (OMR with a human check equals double keying; 0.25% to 2.2% of items sent to a person): https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0035087
- Barchard and others, 2020 (checking by eye leaves about 2.6 times the errors of double entry): https://link.springer.com/article/10.3758/s13428-019-01207-3
- Cordero and others, 2010 (0.25% of hand marks are marginal; one person reviewed 1,000 mark images in 23 minutes): https://www.usenix.org/legacy/event/evtwote10/tech/full_papers/Cordero.pdf
- Afifi and Hussain, 2017 (four phone grading apps: 87.7% on well-filled sheets, 70.2% with cross-outs): https://arxiv.org/abs/1711.00972
- International Test Commission, Guidelines on Quality Control in Scoring (manual checks of scanner output, duplicate IDs, item analysis for a wrong key): https://www.intestcom.org/files/guideline_quality_control.pdf
- The "rule of three" for a clean test run: https://en.wikipedia.org/wiki/Rule_of_three_(statistics)

**Sheet design and PDF generation**

- ZipGrade's 100-question form, measured (5.0 mm bubbles, grey outlines, six registration squares): https://www.zipgrade.com/forms/
- Remark Office OMR form design rules: https://remarksoftware.com/support/office/form-design/
- Typst documentation (millimetre placement, CMYK and spot colours, Bangla numbering) and the `typst` Python package: https://typst.app/docs/ and https://pypi.org/project/typst/
- openpyxl documentation (no protection against XML bombs without `defusedxml`): https://openpyxl.readthedocs.io/en/stable/

**Bangladesh conditions**

- Mobile platform shares: StatCounter, November 2026. Network quality: Opensignal, January 2026. Prices: Star Tech listings, 6 December 2026.

**Law and policy** (desk research, not legal advice, not re-checked by a second pass)

- Personal Data Protection Act, 2026 (Act 63 of 2026): http://bdlaws.minlaw.gov.bd/act-print-1692.html
- WikiScholar Youth Safety Policy and privacy policy (the organisation's own pages).

**The existing platform**

- A read-only map of the codebase: roles and permissions, audit, triggers, sessions, sign-in limits, deployment, backups, and the documents that already name an exam module as Phase 2.

### 19.3 What has not been checked

- Nothing has been tested on a physical phone or a printed sheet.
- Four of the research threads (paper security, reading accuracy, sheet design, PDF generation) had no search engine available and worked by opening known primary pages directly. Newer studies or tools they did not already know of may be missing.
- What current Bangladeshi board OMR forms look like in detail (ink colour, numerals, exact wording of the instructions) is from memory, not from a specimen. Get a specimen before the sheet is frozen.
- No measured rate was found for how often school students mis-bubble an ID. The first round will give one.
- Regulations under the 2026 Act, and whether the national data authority is operating.
- Whether Wikimedia's cloud administrators would accept a data-free tool as in scope.
- Cloudflare's free-plan limits for a burst of uploads from one address (well within published limits on paper; to be tested in the rehearsal).
- Press prices and lead times (two quotes are due on 9 December).
- How long anything takes with real people: the 20-minute and 75-minute figures are estimates until the rehearsal.
- How many questions need a person on real pen-filled sheets (the bench test measures it).
- The review's findings of medium and low weight (50 of the 84) were not checked a second time. The ones that looked right were applied on judgement.

### 19.4 Review of draft 1 (6 December 2026)

Draft 1 was read by seven independent reviewers, each from one angle: security, completeness against the brief, feasibility for one developer, exam-day operations, privacy and child safety, reading accuracy, and a committee member with no technical background. They raised 84 findings. The 34 rated critical or high were then checked against the plan and the code by two further reviewers told to try to refute them: 21 were upheld in full and 13 in part; none was dismissed.

What changed in draft 2 because of it:

| Finding | Change |
|---|---|
| 35 features and 13 platform changes could not be built in 17 working days | A named Padma release; papers and keys on the server, the reader on the phone, email invitations and the sheet designer moved later; a cut order with stand-ins (1.4, 6, 16.1) |
| The fallback of Slices A and B could not produce a result | Scoring, results and exports moved into Slice B (16.1) |
| The paper and key would sit on the server for a week while the hardest protections were being built in a hurry | Late key and an off-server paper tool for the regional rounds (1.5, 8.6) |
| One admin could create a second admin and satisfy every two-person rule alone | Role grants need a second admin and alert everyone; Super Admins are not Exam Admins automatically; "set password" blocked for exam accounts (4.1, 4.4, 4.5) |
| Blind key confirmation would have given the key away in four tries; "reveal key" needed one person | Confirmation says only match or no match, once; no reveal before the end (8.4) |
| An ID changed by one organiser still counted in the announced results; attendance could be changed after the exam | Second person before Submit; attendance closes 30 minutes after the start (4.5, 7.3, 9.6) |
| Guardian consent was promised but nothing recorded it | Consent record, signed slip at check-in, a rule for a child without one, a gate (6.1 A22, 12.2, 15.4) |
| The only list available for the announcement was the full ranked list with schools and scores | A separate announcement list; the full list is never displayed (10.3) |
| Promised deletions could not run on tables that refuse deletion; backups extended every period | Deletion job under its own database login; later events stored as new rows; backups counted in the periods (12.1, 13.2) |
| The exam-day hour had no printed register, no time to collect and count, no rule for a dead phone or an unreadable sheet | Register and desk labels, a collect-and-count step, typed entry, "present, no sheet", a table of what to do when things go wrong (5, 6, 14.4) |
| The sheet would be frozen before any phone had read it at video resolution | Bench test on five phones through the server reader, at photo and video sizes, in Slice A (15.2) |
| Two clearly filled bubbles, red or pink ink, and a shifted colour plate could each pass without a flag | Strict marking rule that matches the printed instruction; colour check; register mark and press tolerance (7.5, 9.3, 9.5) |
| The acceptance test claimed more than it could show | Restated as about one answer and one ID per round; held-back sheets; a pass line on the final answers after human review (15.3) |
| Nobody was named to decide go or no-go; printing had no price or date; people for the tests were not asked for | New decisions 24 to 29; quotes by 9 December; gate moved to Wednesday (15.4, 18) |
| The second address would not actually be separate; the photo reader would hold the database password | Address separation as its own feature; a reader process with no database and no secrets (11.3, 13.1, 13.3) |

Not done, and why: per-download copy codes, email invitations and encrypted backups are later than the review asked, because there is no paper on the server before the final and the time is needed elsewhere. The wireframe image in section 7 is still the draft-1 picture; it shows tint bands and four rules, which the text has since changed.
