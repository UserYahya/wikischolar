# Database

PostgreSQL 13+ (16 recommended) with the `pg_trgm` extension. The complete DDL (tables, constraints, indexes,
trigger functions) is in [`schema.sql`](schema.sql), generated with
`pg_dump --schema-only` from the migrated database. Migrations remain the source of truth.
`schema.sql` was last generated before the Exams module (6 December 2026): the nine `exam_*` tables
are described below and defined in `apps/exams/migrations/`; run the dump again after deploying them.

## Entity-relationship diagram

```mermaid
erDiagram
    regions ||--o{ districts : "groups (nullable, editable)"
    districts ||--o{ thanas : contains
    thanas ||--o{ schools : contains
    districts ||--o{ schools : "denormalised"
    schools ||--o{ school_aliases : "alternate spellings"
    schools |o--o{ schools : "merged_into"
    districts ||--o{ students : "lives in"
    thanas ||--o{ students : "lives in"
    schools ||--o{ students : attends
    students ||--o{ edit_history : "field changes"
    students |o--o{ email_verifications : "verified by"
    registration_invites |o--o{ students : "late registration"
    students ||--o{ notification_logs : receives
    email_batches ||--o{ notification_logs : "recipients"
    sms_batches ||--o{ notification_logs : "recipients"
    notification_logs |o--o{ notification_logs : "resend_of"
    admins ||--o{ audit_logs : "acts"
    admins ||--o{ edit_history : "changed_by"
    admins ||--o{ email_batches : "created_by"
    admins ||--o{ sms_batches : "created_by"
    admins |o--o{ email_settings : "updated_by"
    notification_logs |o--o{ email_suppressions : "the message that bounced"
    admins |o--o{ sms_settings : "updated_by"

    regions {
      bigint id PK
      slug code UK
      text name
      text name_bn
      smallint sort_order
      bool is_deleted
    }
    districts {
      bigint id PK
      slug code UK
      text name
      text name_bn
      bigint region_id FK "NULL = unassigned"
      bool is_deleted
    }
    thanas {
      bigint id PK
      bigint district_id FK
      text name "unique per district"
      text name_bn
      text group "blank = thana; Cantonment or Other"
      text group_bn
    }
    schools {
      bigint id PK
      text name
      text name_normalized "GIN trigram"
      bigint district_id FK
      bigint thana_id FK "blank = thana not known (whole district)"
      text verification_status "verified|pending|merged"
      text source
      bigint merged_into_id FK
      text eiin "6 digits, unique when set"
      text management "government data (BANBEIS)"
      text education_level
      text area_status
    }
    school_aliases {
      bigint id PK
      bigint school_id FK
      text alias_text
      text alias_normalized "GIN trigram"
      text source
    }
    students {
      bigint id PK
      text wikischolar_id UK "WS-2027-000001"
      text filled_by "student|guardian"
      timestamptz guardian_declared_at "set when a guardian declared"
      text student_name
      text gender
      text guardian_name
      text guardian_relation "father|mother|other"
      text guardian_relation_other "filled only when other"
      bigint district_id FK
      bigint thana_id FK "must belong to district"
      bigint school_id FK
      text school_name_as_entered "exactly as typed"
      text school_resolution
      text current_class "CHECK 6..10"
      text class_roll "digits (form check)"
      text student_id_sid
      text section "optional"
      text phone "CHECK BD mobile format"
      text email
      timestamptz email_verified_at
      timestamptz policy_consent_at
      text policy_version
      bool updates_opt_in
      bool photo_consent "Youth Safety Policy 4.5: photos at offline events"
      timestamptz photo_consent_at "set exactly when photo_consent (CHECK)"
      text heard_from "survey; CHECK choice or empty"
      bool is_deleted
    }
    email_verifications {
      uuid id PK
      text email
      text code_hash "HMAC, never the code"
      text status
      smallint attempts
      timestamptz expires_at
      bigint student_id FK
    }
    edit_history {
      bigint id PK
      bigint student_id FK
      uuid change_set
      text field_name
      jsonb old_value
      jsonb new_value
      text reason
      bigint changed_by_id FK
    }
    email_batches {
      bigint id PK
      text batch_code UK "EB-2026-0001"
      text name "admin label, searchable"
      text subject
      text body
      jsonb filter_snapshot
      bool opted_in_only
      int recipient_count
      text status
    }
    sms_batches {
      bigint id PK
      text batch_code UK "SB-2026-0001"
      text name "admin label, searchable"
      text body
      jsonb filter_snapshot
      int recipient_count
      text status
    }
    notification_logs {
      bigint id PK
      text channel "email|sms"
      text kind "otp|confirmation|change|bulk"
      bigint email_batch_id FK
      bigint sms_batch_id FK
      bigint student_id FK
      text wikischolar_id
      text destination
      text status "queued|sent|delivered|failed|bounced"
      text provider_message_id
      bigint resend_of_id FK
    }
    admins {
      bigint id PK
      text email UK
      text full_name
      text role "super_admin|admin|viewer"
      bool is_active
      bool is_deleted
    }
    email_templates {
      bigint id PK
      text key UK "registration.otp, registration.confirmation, registration.changed"
      text subject
      text body "with {placeholders}"
      bool is_customized "false = code default in use"
    }
    email_settings {
      bigint id PK "1 = main service, 2 = backup service"
      text provider "brevo|brevo_api|postmark|gmail|smtp|console"
      text host
      int port
      text security "starttls|ssl|none"
      text username
      text password_encrypted "Fernet, WS_CREDENTIALS_KEY"
      text from_email
      text from_name
      text reply_to "optional"
      bool is_active
      bool backup_for_bulk "backup row: also retry bulk messages"
      text postmark_stream "Postmark message stream ID (default outbound)"
    }
    email_suppressions {
      bigint id PK
      text email UK "lower-case; nothing is sent to it"
      text reason "provider's hard-bounce description"
      text provider
      bigint notification_id FK "nullable"
      timestamptz created_at
    }
    sms_settings {
      bigint id PK "always 1"
      text provider "mimsms|console"
      text api_url
      text username "MiM SMS login email"
      text api_key_encrypted "Fernet"
      text sender_name
      bool is_active
    }
    audit_logs {
      bigint id PK
      bigint actor_id FK
      text actor_type
      text action
      text entity_type
      text entity_id
      jsonb before
      jsonb after
      jsonb meta
      inet ip_address
      timestamptz created_at
    }
```

`id_sequences (scope, year, last_value)` backs WikiScholar IDs and batch codes (the student ID
year is `WS_ID_YEAR`, default 2027). Django's own tables (`django_session`,
`django_content_type`, `auth_permission`, …) are omitted, as is `ws_cache`, the database cache
table created by `manage.py createcachetable` when `DJANGO_CACHE=db` (rate limits on hosts without
Redis; its rows are disposable).

The exam tables are not in the diagram above; they hang off one table:

```mermaid
erDiagram
    exam_sheet_designs ||--o{ exam_events : "printed on"
    regions |o--o{ exam_events : "round of (null = national)"
    exam_events ||--o{ exam_staff : "examiners"
    admins ||--o{ exam_staff : "assigned"
    exam_events ||--o{ exam_candidates : "list"
    students ||--o{ exam_candidates : "copied from"
    exam_events ||--o{ exam_papers : "versions"
    exam_events ||--o{ exam_scans : "photos"
    exam_events ||--o{ exam_sheets : "paper sheets"
    exam_candidates |o--o{ exam_sheets : "belongs to"
    exam_sheets ||--o{ exam_scans : "photos of"
    exam_sheets ||--o{ exam_decisions : "human decisions"
    exam_events ||--o{ exam_results : "marks"
    exam_candidates ||--o| exam_results : "one each"
```

## Tables by module

| Module | Table | Notes |
|---|---|---|
| Core | `admins` | Dashboard accounts. Deactivation = soft delete + `is_active=false`. |
| | `audit_logs` | Every sensitive action, including record views and exports. Append-only. |
| | `id_sequences` | Per-scope, per-year counters, allocated atomically with `ON CONFLICT DO UPDATE … RETURNING`. |
| Reference | `regions` | Editable in the dashboard. |
| | `districts` | `region_id` nullable and editable — the mapping is data. |
| | `thanas` | The government's thana list (BANBEIS e-survey 2024) plus newer upazilas, cantonments and one "Other thana" per district. Unique `(district_id, name)`; also unique `(id, district_id)` to support the composite FK. Called `upazilas` until migration `reference.0006` (Oct 2026). |
| | `schools` | Canonical list + pending registrant entries; merged rows are kept and point to `merged_into_id`. Names are stored in capitals. Government data from the BANBEIS list (`import_banbeis_schools`): `eiin` (unique when set, 6 digits — `school_eiin_uniq`, `school_eiin_six_digits`), `division`, `institute_type`, `education_level`, `management`, `mpo`, `institute_for`, `geographical_position`, `area_status`, `post_office`, `email`; blank when unknown. |
| | `school_aliases` | Alternate spellings; unique per school on the normalised text. |
| Registration | `students` | Region is not stored — derived via `district.region_id`. No date of birth (column dropped in migration `registration.0006`, October 2026). `section` is optional; `heard_from` is the "How did you hear about WikiScholar?" answer (empty for older rows). `is_test` marks a registration made with the form's test mode (`TEST-` ID, hidden by the default manager); `invite_id` the late-registration link used, if any. |
| | `registration_window` | One row (pk 1): when the public form opens and closes (`opens_at`, `closes_at`), the `override` (auto / open / closed, with `override_closed_at`), `grace_minutes`, `countdown_days`, and the cleaned rich-text messages shown before and after (`before_message_html`, `after_message_html`). |
| | `registration_invites` | Late-registration links: `token` (unique), `note`, `max_uses`, `uses`, `expires_at`, `revoked_at`, `created_by`. A student registered through one has `students.invite_id`. |
| | `email_verifications` | OTP attempts; UUID PK so IDs are unguessable. |
| | `edit_history` | One row per changed field; rows from one save share `change_set`. Append-only. |
| Dashboard | `saved_searches` | Advanced searches saved by admins and shared with everyone who can see that list: `entity` (students / schools), `name` (unique per entity among live rows), `description`, `query` (JSON, re-checked whenever it runs), `created_by`, `updated_by`. Archived, never deleted. |
| Notification | `email_batches`, `sms_batches` | One per bulk send, with an admin-chosen `name` (indexed, for search and the Students "Message history" filter); the filter used is stored as JSON. |
| | `notification_logs` | One row per recipient per attempt (also OTP and confirmation emails, the confirmation SMS, the change notice an admin can send after editing a student, `kind = 'change'`, and alert emails to Super Admins such as the low SMS balance warning, `kind = 'alert'`). A resent message points at the original with `resend_of`. `status` queued → sent → delivered, or failed / bounced ("not delivered"); `provider_message_id` is what delivery webhooks match (our Message-ID for SMTP, Brevo's `messageId` for the Brevo API). Queued rows are claimed with `SELECT … FOR UPDATE SKIP LOCKED`, so parallel senders never send one twice. |
| | `email_templates` | Super Admin wording of system emails, one row per registered key. "Reset to default" sets `is_customized=false` (no delete); changes are audited with before/after text. |
| | `inbox_full_settings` | One row (pk 1): waits after the 1st, 2nd and later inbox-full bounces of the same address, and after how many bounces within how many hours it goes on the bounced list (`email_suppressions`, provider `inbox-full`). |
| | `email_cooldown_settings` | One row (pk 1): when receiving servers keep blocking the main email service, how many blocks within how many minutes start a cooldown, how long it lasts, and when every provider cools down (`apps/notifications/failover.py`). The cooldowns themselves are kept in the cache. |
| | `email_settings`, `sms_settings` | One row each (pk 1), plus the optional backup email service (`email_settings` pk 2, used when the main service fails to send): provider credentials entered by a Super Admin. Secrets are Fernet-encrypted and never audited; `is_active` decides whether they override the env settings. `sms_settings.balance_alert_below` (Taka, default 1000) and `balance_alert_email`: the MiM SMS low-balance warning (`notifications/sms_balance.py`; the readings themselves are kept in the cache). |
| | `email_suppressions` | Addresses that hard-bounced (from the Postmark or Brevo webhook). Every later email to one is not sent (log: failed, "hard-bounced"), and the registration form refuses it. Admins remove a row with *Allow again* on Messaging → Bounced emails (audited). |
| Exams | `exam_sheet_designs` | Answer-sheet versions: title, number of questions, letters, ink, instructions; `set_count` (1 = no set code on the sheet, 2–4 = that many set bubbles); `form_code` (unique, 1–255) is the number printed on the sheet; `locked_at` set = no more changes. |
| | `exam_events` | One exam: name, region (null = national), venue, `starts_at`, `ends_at`, the sheet design, question count, `set_count` (1 = one paper, 2–4 = that many sets), marks for correct / wrong, `status` open → submitted → final, sheets counted by hand, who submitted and finalised. Archived with `is_archived`, never deleted. |
| | `exam_staff` | Which admin may work which exam; `is_lead` marks the one who submits. Unique `(event, admin)`. |
| | `exam_candidates` | A student on an exam's list, with a **copy** of the basic details taken from registration (name, class, section, roll, SID, school, district, region), `is_present` (marked at the door of the hall; null = not marked), `guardian_present` (a guardian came with the student), `marked_by` and `marked_at` (who marked the attendance as it now stands, and when; every change is also an `exam.attendance.*` row in `audit_logs`). `id_number` is the six digits of the WikiScholar ID, unique within the exam. |
| | `exam_papers` | One row per uploaded question file: `version`, `questions_enc` and `key_enc` (Fernet-encrypted, separate columns), `fingerprint` (SHA-256 of the content), who and when; `orders` (JSON: four lists, one per possible set; `orders[s][p]` is the uploaded question printed at place p of set s; made at the first upload and copied to every later version). Never changed or deleted; the newest version is the current one. |
| | `exam_scans` | Every photo received: who, when, SHA-256, where the file is, what the reader returned (JSON) and the outcome (accepted, repeat, conflict, rejected, discarded). |
| | `exam_sheets` | One paper answer sheet: the candidate (null until known), the ID as read and as chosen, `answers` (JSON, numbered as on the sheet: 0–3, -1 blank, -2 several, null undecided), `doubts` (questions the reader flagged), the set: `set_read` (what the reader saw: 0–3, B blank, M several, F unclear), `set_index` (the set the sheet is marked with, null until known), `set_manual` (a person chose it), `set_issue` (why it waits: blank, several, unclear, unused, misfit); `status` ok / needs_id / needs_set / needs_review / void. |
| | `exam_decisions` | Every human decision on a sheet (an answer, the student, the set, set aside, restored): old and new value, who, when, reason. Append-only. |
| | `exam_results` | Marks per candidate, written at submit and replaced when a reopened exam is submitted again: correct, wrong, blank, several, score, rank, tie flag, notes, paper version, `set_index` (the set the sheet was marked with; null without sets). |
| | `email_domain_rules` | Misspelt email domains the registration form blocks or warns about (pattern, `*` wildcard, action, correct domain, times caught), managed on Messaging → Email domain rules (audited). Seeded from the lists that used to be in code. |

## Integrity enforced by the database

These hold even if application code has a bug or someone uses `psql` directly.

**No hard deletes.** A `BEFORE DELETE` trigger calling `ws_forbid_delete()` rejects deletes on
`students`, `schools`, `school_aliases`, `regions`, `districts`, `thanas`, `admins`, `saved_searches`,
`email_verifications`, `email_batches`, `sms_batches`, `notification_logs`, and the exam tables
`exam_events`, `exam_papers`, `exam_scans` and `exam_sheets` (an exam is archived, a sheet is set
aside, a paper gets a new version). Records are
archived with `is_deleted / deleted_at / deleted_by`. In Django, `.delete()` on these models
raises; `soft_delete()` and `restore()` are used instead, and the default manager hides
archived rows (`all_objects` shows them).

**Append-only history.** `ws_append_only()` rejects `UPDATE` and `DELETE` on `audit_logs`,
`edit_history` and `exam_decisions`.

**Test registrations are the one exception** (migration `registration.0016`). On `students`,
`notification_logs` and `edit_history` the triggers call `ws_forbid_delete_unless_test()` /
`ws_append_only_unless_test()` instead, which refuse exactly as before except a `DELETE` of a student
with `is_test = true` or of a row whose `student_id` is such a student. `UPDATE` of `edit_history` is still
refused.

**Checks and keys.**
* `student_phone_bd_format` — `phone ~ '^01[3-9][0-9]{8}$'` (stored normalised, 11 digits).
* `student_roll_or_sid` / `student_roll_or_sid_not_blank` — class roll or SID must be non-blank.
* `student_class_6_to_10` — `current_class IN ('6'..'10')`.
* `student_heard_from_valid` — the survey answer `heard_from` is one of its choices, or empty for
  students who registered before the question existed.
* `student_guardian_declaration` — `filled_by = 'guardian'` exactly when `guardian_declared_at` is set.
* `student_relation_other_text` — `guardian_relation_other` is non-blank exactly when
  `guardian_relation = 'other'`.
  Both were added `NOT VALID`: enforced for every new or updated row, while rows registered before
  the rule are kept unchanged (fix them from the dashboard; `manage.py find_non_english` lists
  non-English text).
* `students_thana_in_district` — composite FK `(thana_id, district_id) → thanas(id, district_id)`,
  so a student's thana must belong to their district. Declared `DEFERRABLE INITIALLY
  DEFERRED`; checked at commit.
* `school_merged_has_target` — `merged` status ⇔ `merged_into_id` set.
* `notif_single_batch`, `notif_batch_matches_channel` — a log belongs to at most one batch, of
  its own channel.
* `thana_district_name_uniq` — a thana name is unique within its district; cantonments and "Other
  thana" are `thanas` rows too (told apart by `group`), so they share this rule and the composite key
  above.
* Exams: `exam_event_ends_after_start` (an exam ends after it starts); `exam_event_set_count` and
  `exam_design_set_count` (1 to 4 sets); `exam_candidate_guardian_with_student` (a guardian is noted
  only for a student marked present); `exam_candidate_once` and
  `exam_candidate_number_once` (a student, and a six-digit ID number, once per exam);
  `exam_sheet_one_per_candidate` (partial unique index: at most one sheet that is not set aside per
  candidate, so a second paper for the same student cannot be counted by a bug or a race);
  `exam_paper_version_once`, `exam_staff_once`, `exam_result_once`; `exam_sheet_designs.form_code`
  unique. Candidates point to students, and sheets, scans and results to their exam, with
  `ON DELETE PROTECT`.
* Unique: `students.wikischolar_id`, `admins.email`, `regions.code`, `districts.code`,
  batch codes, `(scope, year)` in `id_sequences`.
* Foreign keys to students, schools and places use `ON DELETE PROTECT` semantics.

## Indexes that matter

* `school_name_trgm`, `alias_text_trgm` — GIN `gin_trgm_ops` for typeahead and duplicate
  detection.
* `school_thana_status_idx (thana_id, verification_status)` — typeahead scope.
* `student_location_idx (district_id, thana_id)`, `student_school_idx`, `student_gender_idx`,
  plus single-column indexes on `current_class`, `created_at`, `email`, `phone`,
  `is_deleted` — the dashboard filters.
* `audit_entity_idx (entity_type, entity_id)`, `audit_logs.created_at`, `action`.
* `notification_logs (status)`, `(provider_message_id)` — delivery reports and webhooks.

## Reference data

`data/reference_seed.json`: 6 regions, 64 districts (each with a region **code** only as its
initial assignment) and 666 thanas, all with Bangla names: the districts and the 560 thanas of the
government's BANBEIS institution list (e-survey 2024; names cleaned, three district typos fixed), the
11 upazilas created after that survey, 31 cantonments and one "Other thana (not listed)" per
district. `scripts/build_thana_seed.py` builds it from the sheet; `data/thana_mapping.csv` records,
for each thana, the old "Upazila / Area" row it replaced (Bangla names were carried over from there)
and, for each retired old row, where its students and schools went. Migration `reference.0007`
applies that mapping to an existing database. Add or rename thanas later from **Dashboard →
Locations → district**.

## Backups & retention (recommended)

Daily `pg_dump` (or managed PITR), kept encrypted off-site, with a quarterly restore test.
Decide a retention period for `email_verifications` and OTP `notification_logs` (they can be
archived after, say, 90 days) as part of the data-protection policy.
