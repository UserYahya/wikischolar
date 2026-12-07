import json
import re

from django.conf import settings
from django.core import mail
from django.db import IntegrityError, connection, transaction
from django.test import override_settings

from apps.core.ids import next_wikischolar_id
from apps.core.models import AuditLog
from apps.reference.models import School
from apps.registration.models import EmailVerification, Student
from apps.registration import bangla
from apps.registration.validators import (email_domain_exists, gmail_local_problem, normalize_phone,
                                          suggest_email_domain)

from .base import WSTestCase


class RegistrationFlowTests(WSTestCase):
    def test_happy_path_assigns_id_region_and_audits(self):
        s = self.register()
        self.assertRegex(s["wikischolar_id"], r"^WS-\d{4}-\d{6}$")
        self.assertEqual(s["region"], "Dhaka")
        student = Student.objects.get(wikischolar_id=s["wikischolar_id"])
        self.assertEqual(student.school, self.school)
        self.assertEqual(student.school_resolution, "selected")
        self.assertIsNotNone(student.email_verified_at)
        self.assertIsNotNone(student.policy_consent_at)
        self.assertTrue(AuditLog.objects.filter(action="student.registered", entity_id=student.wikischolar_id).exists())
        ev = EmailVerification.objects.get(student=student)
        self.assertEqual(ev.status, "used")

    def test_id_uses_programme_year(self):
        self.assertTrue(self.register()["wikischolar_id"].startswith("WS-2027-"))
        with self.settings(WIKISCHOLAR={**settings.WIKISCHOLAR, "ID_YEAR": None}):
            from django.utils import timezone
            self.assertTrue(next_wikischolar_id().startswith(f"WS-{timezone.localdate().year}-"))

    def test_ids_are_sequential(self):
        a, b = next_wikischolar_id(), next_wikischolar_id()
        self.assertEqual(int(b[-6:]), int(a[-6:]) + 1)

    def test_roll_or_sid_required(self):
        vid = self.verify_email()
        r = self.post_json("/api/registration/submit/", self.payload(vid, class_roll="", student_id_sid=""))
        self.assertEqual(r.status_code, 400)
        self.assertIn("class_roll", r.json()["errors"])
        r = self.post_json("/api/registration/submit/", self.payload(vid, class_roll="", student_id_sid="SID-99"))
        self.assertEqual(r.status_code, 201)

    def test_phone_rules(self):
        self.assertEqual(normalize_phone("+880 1712-345678"), "01712345678")
        self.assertEqual(normalize_phone("০১৭১২৩৪৫৬৭৮"), "01712345678")
        vid = self.verify_email()
        for bad in ["01212345678", "0171234567", "abc"]:
            r = self.post_json("/api/registration/submit/", self.payload(vid, phone=bad))
            self.assertIn("phone", r.json().get("errors", {}), bad)

    def test_thana_must_belong_to_district(self):
        vid = self.verify_email()
        r = self.post_json("/api/registration/submit/", self.payload(vid, thana=self.sharsha.pk, school_id=None))
        self.assertIn("thana", r.json()["errors"])

    def test_submit_requires_verified_email_in_this_session(self):
        vid = self.verify_email()
        other = self.client_class()
        other.get("/")
        r = self.post_json("/api/registration/submit/", self.payload(vid), other)
        self.assertEqual(r.json()["error"], "email_not_verified")
        # verified for a different address than submitted
        r = self.post_json("/api/registration/submit/", self.payload(vid, email="someone@gmail.com"))
        self.assertEqual(r.json()["error"], "email_not_verified")

    def test_code_counts_after_the_browser_lost_its_session(self):
        """Facebook's in-app browser can restart while the student copies the code from their email
        app; the form keeps the ID, so the right code still verifies in a new session."""
        self.client.get("/")
        vid = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmail.com"}).json()["verification_id"]
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        fresh = self.client_class()
        fresh.get("/")
        wrong = f"{(int(code) + 1) % 1_000_000:06d}"
        r = self.post_json("/api/registration/email/verify-otp/", {"verification_id": vid, "code": wrong}, fresh)
        self.assertEqual(r.json()["error"], "wrong_code")
        self.assertEqual(EmailVerification.objects.get(pk=vid).attempts, 1)
        r = self.post_json("/api/registration/email/verify-otp/", {"verification_id": vid, "code": code}, fresh)
        self.assertEqual(r.json(), {"verified": True})
        self.client = fresh
        r = self.post_json("/api/registration/submit/", self.payload(vid))
        self.assertEqual(r.status_code, 201, r.content)

    def test_verified_code_cannot_be_claimed_by_another_session(self):
        vid = self.verify_email()
        other = self.client_class()
        other.get("/")
        r = self.post_json("/api/registration/email/verify-otp/", {"verification_id": vid, "code": "000000"}, other)
        self.assertEqual(r.json()["error"], "not_found")
        r = self.post_json("/api/registration/submit/", self.payload(vid), other)
        self.assertEqual(r.json()["error"], "email_not_verified")

    def test_verify_with_unknown_or_bad_id(self):
        self.client.get("/")
        for vid in ("not-a-uuid", "6f1c2d1e-0000-4000-8000-000000000000"):
            r = self.post_json("/api/registration/email/verify-otp/", {"verification_id": vid, "code": "123456"})
            self.assertEqual(r.json()["error"], "not_found")

    def test_consent_required(self):
        vid = self.verify_email()
        r = self.post_json("/api/registration/submit/", self.payload(vid, policy_consent=False))
        self.assertIn("policy_consent", r.json()["errors"])

    def test_only_classes_6_to_10(self):
        vid = self.verify_email()
        for bad in ["5", "11", "1"]:
            r = self.post_json("/api/registration/submit/", self.payload(vid, current_class=bad))
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn("current_class", r.json()["errors"])
        r = self.post_json("/api/registration/submit/", self.payload(vid, current_class="10"))
        self.assertEqual(r.status_code, 201)

    def test_other_relation_needs_text(self):
        vid = self.verify_email()
        r = self.post_json("/api/registration/submit/", self.payload(vid, guardian_relation="other"))
        self.assertEqual(r.status_code, 400)
        self.assertIn("guardian_relation_other", r.json()["errors"])
        r = self.post_json("/api/registration/submit/", self.payload(
            vid, guardian_relation="other", guardian_relation_other="  Uncle "))
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["summary"]["guardian"], "Karim Uddin (Uncle)")
        self.assertEqual(Student.objects.get().guardian_relation_other, "Uncle")

    def test_relation_text_dropped_unless_other(self):
        s = self.register(guardian_relation="mother", guardian_relation_other="Uncle")
        self.assertEqual(Student.objects.get(wikischolar_id=s["wikischolar_id"]).guardian_relation_other, "")

    def test_text_must_be_english(self):
        vid = self.verify_email()
        for field, value in [("student_name", "রহিম উদ্দিন"), ("guardian_name", "করিম"), ("school_name", "তাসলিমা একাডেমি"),
                             ("section", "ক"), ("student_id_sid", "আইডি-৯")]:
            r = self.post_json("/api/registration/submit/", self.payload(vid, school_id=None, **{field: value}))
            self.assertEqual(r.status_code, 400, field)
            self.assertIn("English", r.json()["errors"][field][0], field)
        r = self.post_json("/api/registration/submit/", self.payload(
            vid, guardian_relation="other", guardian_relation_other="চাচা"))
        self.assertIn("guardian_relation_other", r.json()["errors"])
        self.assertFalse(Student.objects.exists())

    def test_bangla_digits_are_stored_as_english(self):
        s = self.register(class_roll="২৩", student_id_sid="SID-৪৫", phone="০১৭১২৩৪৫৬৭৮")
        st = Student.objects.get(wikischolar_id=s["wikischolar_id"])
        self.assertEqual((st.class_roll, st.student_id_sid, st.phone), ("23", "SID-45", "01712345678"))

    def test_date_of_birth_is_not_collected(self):
        with self.captureOnCommitCallbacks(execute=True):
            s = self.register(date_of_birth="14/03/2011")  # an old client sending it is simply ignored
        self.assertNotIn("date_of_birth", s)
        self.assertNotIn("Date of birth", mail.outbox[-1].body)
        self.assertFalse(hasattr(Student.objects.get(wikischolar_id=s["wikischolar_id"]), "date_of_birth"))
        page = self.client.get("/").content.decode()
        self.assertNotIn("date_of_birth", page)
        self.assertNotIn("Date of birth", page)

    def test_messages_and_emails_are_english(self):
        vid = self.verify_email()
        r = self.post_json("/api/registration/submit/", self.payload(vid, class_roll="", student_id_sid=""))
        self.assertEqual(r.json()["errors"]["class_roll"], ["Fill in either the class roll or the student ID."])
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):  # the confirmation is sent after commit
            self.post_json("/api/registration/submit/", self.payload(vid))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[-1].subject[:34], "WikiScholar registration complete:")
        self.assertIn("Class: Class 8", mail.outbox[-1].body)
        page = self.client.get("/").content.decode()
        self.assertIn("Student Registration", page)
        self.assertIn('<html lang="en">', page)

    def test_honeypot(self):
        vid = self.verify_email()
        r = self.post_json("/api/registration/submit/", self.payload(vid, website="http://spam"))
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Student.objects.exists())


class OtpTests(WSTestCase):
    def test_typo_warning_then_confirm(self):
        self.client.get("/")
        r = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmaik.com"})
        self.assertEqual(r.json()["typo_suggestion"], "gmail.com")
        self.assertEqual(r.json()["message"], "Did you mean rahim@gmail.com?")
        r = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmaik.com", "confirm_typo": True})
        self.assertIn("verification_id", r.json())
        self.assertIsNone(suggest_email_domain("a@gmail.com"))
        self.assertIsNone(suggest_email_domain("a@du.ac.bd"))

    def test_addresses_that_cannot_be_real_are_refused(self):
        """From Postmark's hard bounces: these can't be kept even after "Keep this address"."""
        self.client.get("/")
        for typed, want in [("shreen@gamil.com", "shreen@gmail.com"), ("m@gmail.con", "m@gmail.com"),
                            ("beauty148@gmail.compaulbd", "beauty148@gmail.com")]:
            r = self.post_json("/api/registration/email/send-otp/", {"email": typed, "confirm_typo": True})
            self.assertEqual(r.status_code, 400, typed)
            self.assertEqual((r.json()["error"], r.json()["suggested_email"], r.json()["must_fix"]),
                             ("email_impossible", want, True), typed)
            self.assertEqual(self.client.get("/api/registration/email/check/", {"email": typed}).json()["error"],
                             "email_impossible")
        self.assertFalse(EmailVerification.objects.exists())

    def test_email_com_and_mail_com_ask_about_gmail(self):
        self.client.get("/")
        for typed in ("jannat@email.com", "smd927222@mail.com"):
            r = self.post_json("/api/registration/email/send-otp/", {"email": typed})
            self.assertEqual(r.json()["typo_suggestion"], "gmail.com", typed)
        r = self.post_json("/api/registration/email/send-otp/", {"email": "jannat@email.com", "confirm_typo": True})
        self.assertIn("verification_id", r.json())  # a warning only: a real email.com user can keep it

    def test_gmail_address_rules(self):
        self.client.get("/")
        for bad in ("shafiqulbari_22027@gmail.com", "rahim-uddin@gmail.com", "a" * 31 + "@gmail.com"):
            r = self.post_json("/api/registration/email/send-otp/", {"email": bad})
            self.assertEqual(r.json()["error"], "invalid_gmail", bad)
            self.assertEqual(self.client.get("/api/registration/email/check/", {"email": bad}).json()["error"],
                             "invalid_gmail")
        for good in ("rahim.uddin@gmail.com", "Rahim2009@gmail.com", "rahim2009+ws@gmail.com"):
            self.assertIsNone(gmail_local_problem(good), good)

    def test_made_up_domain_is_refused_after_a_dns_lookup(self):
        import socket
        from unittest import mock
        self.client.get("/")
        self.domain_exists.return_value = False
        r = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@nosuchdomain-xyz.bd"})
        self.assertEqual(r.json()["error"], "email_domain_missing")
        self.domain_exists.assert_called_with("nosuchdomain-xyz.bd")
        # the lookup itself: only "no such domain" counts; a DNS failure or timeout lets the address through
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror(socket.EAI_NONAME, "no")):
            self.assertFalse(email_domain_exists("nosuchdomain-xyz.bd"))
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror(socket.EAI_AGAIN, "try later")):
            self.assertTrue(email_domain_exists("flaky-dns.bd"))
        with mock.patch("socket.getaddrinfo") as lookup:
            self.assertTrue(email_domain_exists("gmail.com"))
            lookup.assert_not_called()

    def _code_then_event(self, event, email="rahim@gmail.com"):
        from apps.notifications import services as notify
        from apps.notifications.models import NotificationLog
        self.client.get("/")
        vid = self.post_json("/api/registration/email/send-otp/", {"email": email}).json()["verification_id"]
        status = lambda: self.client.get("/api/registration/email/status/", {"verification_id": vid}).json()
        self.assertEqual(status(), {"state": "waiting"})
        log = NotificationLog.objects.get(destination=email, kind="otp")
        NotificationLog.objects.filter(pk=log.pk).update(provider_message_id="pm-1")
        if event:
            notify.apply_delivery_event("email", *notify.normalize_event({"RecordType": "Bounce", "MessageID": "pm-1", **event}))
        return vid, status

    def test_code_screen_hears_about_a_hard_bounce_in_plain_words(self):
        _, status = self._code_then_event({"Type": "HardBounce", "Description": "The server was unable to deliver",
                                           "Details": "smtp; 550 5.1.1 The email account does not exist"})
        r = status()
        self.assertEqual(r["state"], "hard_bounce")
        self.assertIn("doesn't exist", r["message"])
        self.assertNotIn("550", json.dumps(r))
        self.assertIn(r["message"], bangla.MESSAGES)

    def test_code_screen_hears_about_a_soft_bounce(self):
        _, status = self._code_then_event({"Type": "SoftBounce", "Description": "Soft bounce",
                                           "Details": "smtp; 552 4.2.2 The recipient's inbox is out of storage space"})
        r = status()
        self.assertEqual(r["state"], "soft_bounce")
        self.assertIn("inbox is full", r["message"])
        self.assertNotIn("552", json.dumps(r))
        self.assertIn(r["message"], bangla.MESSAGES)

    def test_inbox_full_waits_a_few_minutes_before_a_new_code(self):
        from datetime import timedelta
        from unittest import mock
        from django.utils import timezone
        from apps.registration import services
        _, status = self._code_then_event({"Type": "SoftBounce", "Description": "Soft bounce",
                                           "Details": "smtp; 552 4.2.2 The recipient's inbox is out of storage space"})
        r = status()
        self.assertIn(r["tip"], bangla.MESSAGES)
        self.assertTrue(200 < r["retry_after"] <= 240)
        again = lambda email="rahim@gmail.com": self.post_json("/api/registration/email/send-otp/", {"email": email})
        r = again()
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["error"], "inbox_full_wait")
        self.assertIn(r.json()["message"], bangla.MESSAGES)
        self.assertIn("{time}", r.json()["message"])
        self.assertGreater(r.json()["retry_after"], 0)
        self.assertEqual(again("karim@gmail.com").status_code, 200)  # a different address isn't held up
        later = timezone.now() + timedelta(seconds=241)
        with mock.patch("django.utils.timezone.now", return_value=later):
            self.assertEqual(again().status_code, 200)

    def _bounce_again(self, n, email="rahim@gmail.com"):
        """n more inbox-full bounces of codes to this address (rows as the webhook leaves them)."""
        from apps.notifications import services as notify
        from apps.notifications.models import NotificationLog
        for i in range(n):
            log = NotificationLog.objects.create(channel="email", kind="otp", destination=email, status="sent",
                                                 provider="django-mail", provider_message_id=f"pm-x{i}-{n}")
            notify.apply_delivery_event("email", *notify.normalize_event({
                "RecordType": "Bounce", "MessageID": log.provider_message_id, "Type": "SoftBounce",
                "Description": "Soft bounce", "Details": "552 4.2.2 inbox out of storage space"}))

    def test_each_inbox_full_bounce_waits_longer(self):
        _, status = self._code_then_event({"Type": "SoftBounce", "Description": "x", "Details": "552 full"})
        self.assertTrue(200 < status()["retry_after"] <= 240)
        self._bounce_again(1)  # 2nd bounce: 15 minutes, and the stronger message
        r = status()
        self.assertTrue(14 * 60 < r["retry_after"] <= 15 * 60)
        self.assertIn("still full", r["message"])
        self.assertIn(r["message"], bangla.MESSAGES)
        send = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmail.com"}).json()
        self.assertEqual(send["error"], "inbox_still_full_wait")
        self.assertIn(send["message"], bangla.MESSAGES)
        self._bounce_again(1)  # 3rd: an hour
        self.assertTrue(59 * 60 < status()["retry_after"] <= 60 * 60)

    def test_waits_are_dashboard_settings(self):
        from apps.notifications.models import InboxFullSettings
        InboxFullSettings.objects.create(pk=1, first_wait_minutes=2)
        _, status = self._code_then_event({"Type": "SoftBounce", "Description": "x", "Details": "552 full"})
        self.assertTrue(100 < status()["retry_after"] <= 120)

    def test_fifth_inbox_full_bounce_puts_the_address_on_the_bounced_list(self):
        from apps.core.models import AuditLog
        from apps.notifications.models import EmailSuppression
        _, status = self._code_then_event({"Type": "SoftBounce", "Description": "x", "Details": "552 full"})
        self._bounce_again(3)
        self.assertFalse(EmailSuppression.objects.exists())
        self._bounce_again(1)
        sup = EmailSuppression.objects.get(email="rahim@gmail.com")
        self.assertTrue(sup.reason.startswith("Inbox full: 5 codes or emails bounced"))
        self.assertEqual(sup.provider, "inbox-full")
        self.assertTrue(AuditLog.objects.filter(action="messages.suppression_inbox_full").exists())
        r = status()
        self.assertEqual((r["state"], r["retry_after"]), ("soft_bounce", 0))
        self.assertIn("stopped sending", r["message"])
        self.assertIn(r["message"], bangla.MESSAGES)
        send = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmail.com"})
        self.assertEqual((send.status_code, send.json()["error"]), (409, "inbox_full_blocked"))
        self.assertIn(send.json()["message"], bangla.MESSAGES)

    def test_inbox_full_list_can_be_switched_off(self):
        from apps.notifications.models import EmailSuppression, InboxFullSettings
        InboxFullSettings.objects.create(pk=1, block_after=0)
        self._code_then_event({"Type": "SoftBounce", "Description": "x", "Details": "552 full"})
        self._bounce_again(6)
        self.assertFalse(EmailSuppression.objects.exists())

    def test_inbox_full_settings_on_the_bounced_page(self):
        from apps.core.models import AuditLog
        from apps.notifications.models import InboxFullSettings
        url = "/dashboard/messages/bounced/"
        data = {"first_wait_minutes": 5, "second_wait_minutes": 20, "later_wait_minutes": 90, "block_after": 4,
                "within_hours": 48}
        self.client.force_login(self.viewer)
        self.client.post(url, data)
        self.assertEqual(InboxFullSettings.current().first_wait_minutes, 4)  # can't change it
        self.client.force_login(self.super)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(InboxFullSettings.current().audit_view(), data)
        self.assertTrue(AuditLog.objects.filter(action="messages.inbox_full_settings_changed").exists())
        self.assertEqual(self.client.post(url, {**data, "first_wait_minutes": 0}).status_code, 200)  # refused

    def test_hard_bounce_is_not_a_wait(self):
        self._code_then_event({"Type": "HardBounce", "Description": "x", "Details": "smtp; 550 5.1.1 no"})
        r = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmail.com"})
        self.assertEqual(r.json()["error"], "email_bounced")

    def test_isp_block_is_not_shown_and_other_ids_reveal_nothing(self):
        vid, status = self._code_then_event({"Type": "Blocked", "Description": "ISP block", "Details": "500 4.7.0"})
        self.assertEqual(status(), {"state": "waiting"})
        other = self.client_class()
        for bad in (vid, "not-a-uuid"):
            # a pending ID still answers in a new session (the browser may have lost its cookie): no bounce here
            self.assertEqual(other.get("/api/registration/email/status/", {"verification_id": bad}).json(),
                             {"state": "waiting"})

    def test_typo_suggestions_for_missing_or_wrong_dot(self):
        for typed, want in [("a@gmailcom", "gmail.com"), ("a@gmail", "gmail.com"), ("a@gmail,com", "gmail.com"),
                            ("a@gamil.com", "gmail.com"), ("a@yahoocom", "yahoo.com"), ("a@hotmail.co", "hotmail.com"),
                            ("a@outlok.com", "outlook.com")]:
            self.assertEqual(suggest_email_domain(typed), want, typed)
        for fine in ["a@gmail.com", "a@wikimedia.org.bd", "a@gmx.com", "a@du.ac.bd"]:
            self.assertIsNone(suggest_email_domain(fine), fine)

    def test_invalid_address_still_gets_a_suggestion(self):
        # "name@gmailcom" fails the format check, but the useful answer is the fix
        self.client.get("/")
        r = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmailcom"})
        self.assertEqual(r.json()["suggested_email"], "rahim@gmail.com")
        self.assertFalse(EmailVerification.objects.exists())

    def test_instant_check_endpoint(self):
        r = self.client.get("/api/registration/email/check/", {"email": "Rahim@Gamil.com"})
        self.assertEqual(r.json()["suggested_email"], "rahim@gmail.com")
        self.assertEqual(self.client.get("/api/registration/email/check/", {"email": "r@gmail.com"}).json(), {})

    def test_wrong_code_locks_after_max_attempts(self):
        self.client.get("/")
        vid = self.post_json("/api/registration/email/send-otp/", {"email": "x@gmail.com"}).json()["verification_id"]
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        wrong = f"{(int(code) + 1) % 1_000_000:06d}"
        errors = [self.post_json("/api/registration/email/verify-otp/", {"verification_id": vid, "code": wrong}).json()["error"]
                  for _ in range(5)]
        self.assertEqual(errors[-1], "locked")
        r = self.post_json("/api/registration/email/verify-otp/", {"verification_id": vid, "code": code})
        self.assertEqual(r.json()["error"], "locked")

    def test_code_is_stored_hashed(self):
        self.client.get("/")
        vid = self.post_json("/api/registration/email/send-otp/", {"email": "x@gmail.com"}).json()["verification_id"]
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        self.assertNotIn(code, EmailVerification.objects.get(pk=vid).code_hash)

    @override_settings(WIKISCHOLAR={**__import__("django.conf").conf.settings.WIKISCHOLAR,
                                    "RATE_LIMITS": {**__import__("django.conf").conf.settings.WIKISCHOLAR["RATE_LIMITS"],
                                                    "otp_per_email": (2, 3600)}})
    def test_otp_rate_limited_per_email(self):
        self.client.get("/")
        codes = [self.post_json("/api/registration/email/send-otp/", {"email": "y@gmail.com"}).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])


class SchoolResolutionTests(WSTestCase):
    def test_new_school_created_pending_and_reused(self):
        s1 = self.register(school_id=None, school_name="Tongi Pilot  School")
        self.assertTrue(s1["school_pending"])
        pending = School.objects.get(name="TONGI PILOT SCHOOL")
        self.assertEqual(pending.verification_status, "pending")
        self.register(email="b@gmail.com", school_id=None, school_name="tongi pilot school")
        self.assertEqual(Student.objects.filter(school=pending).count(), 2)

    def test_abbreviation_normalization_matches_existing(self):
        self.register(school_id=None, school_name="Tongi Govt. High School")
        student = Student.objects.get()
        self.assertEqual(student.school, self.school)
        self.assertEqual(student.school_name_as_entered, "Tongi Govt. High School")

    def test_school_id_from_other_thana_is_ignored(self):
        other = School.objects.create(name="SHARSHA SCHOOL", district=self.jessore, thana=self.sharsha)
        self.register(school_id=other.pk, school_name="Tongi Government High School")
        self.assertEqual(Student.objects.get().school, self.school)

    def test_typeahead_api_scoped_to_thana(self):
        School.objects.create(name="KALIAKAIR GIRLS SCHOOL", district=self.gazipur, thana=self.kaliakair)
        r = self.client.get("/api/reference/schools/", {"thana": self.tongi.pk, "q": "tongi high"})
        names = [s["name"] for s in r.json()["schools"]]
        self.assertEqual(names, ["TONGI GOVERNMENT HIGH SCHOOL"])
        r = self.client.get("/api/reference/schools/", {"thana": self.tongi.pk, "q": "kaliakair"})
        self.assertEqual(r.json()["schools"], [])


class DatabaseIntegrityTests(WSTestCase):
    def test_students_cannot_be_hard_deleted(self):
        self.register()
        with self.assertRaises(Exception):
            with transaction.atomic(), connection.cursor() as c:
                c.execute("DELETE FROM students")
        self.assertEqual(Student.all_objects.count(), 1)

    def test_audit_log_is_append_only(self):
        self.register()
        with self.assertRaises(Exception):
            with transaction.atomic(), connection.cursor() as c:
                c.execute("UPDATE audit_logs SET action = 'tampered'")

    def test_thana_district_composite_fk(self):
        self.register()
        with self.assertRaises(IntegrityError):
            with transaction.atomic(), connection.cursor() as c:
                # The FK is DEFERRABLE INITIALLY DEFERRED; force the check now.
                c.execute("SET CONSTRAINTS students_thana_in_district IMMEDIATE")
                c.execute("UPDATE students SET thana_id = %s", [self.sharsha.pk])

    def test_phone_check_constraint(self):
        self.register()
        with self.assertRaises(IntegrityError):
            with transaction.atomic(), connection.cursor() as c:
                c.execute("UPDATE students SET phone = '12345'")

    def test_class_and_relation_check_constraints(self):
        self.register()
        with self.assertRaises(IntegrityError):
            with transaction.atomic(), connection.cursor() as c:
                c.execute("UPDATE students SET current_class = '11'")
        with self.assertRaises(IntegrityError):
            with transaction.atomic(), connection.cursor() as c:
                c.execute("UPDATE students SET guardian_relation = 'other', guardian_relation_other = ''")

    def test_orm_delete_refused(self):
        self.register()
        with self.assertRaises(Exception):
            Student.objects.get().delete()


class EmailAlreadyRegisteredTests(WSTestCase):
    def test_send_code_warns_when_email_is_taken(self):
        self.register(email="taken@gmail.com")
        self.client.get("/")
        mail.outbox.clear()
        r = self.post_json("/api/registration/email/send-otp/", {"email": "Taken@Gmail.com "})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"], "email_taken")
        self.assertIn("already registered", r.json()["message"])
        self.assertIn("use a different email", r.json()["message"])
        self.assertEqual(len(mail.outbox), 0)  # no code sent
        self.assertFalse(EmailVerification.objects.filter(email="taken@gmail.com", status="pending").exists())

    def test_submit_is_refused_if_email_was_registered_meanwhile(self):
        vid = self.verify_email("race@gmail.com")
        other = self.client_class()
        # another tab registers the same address first
        vid2 = self.verify_email("race@gmail.com", client=other)
        r = self.post_json("/api/registration/submit/", self.payload(vid2, email="race@gmail.com"), other)
        self.assertEqual(r.status_code, 201)
        r = self.post_json("/api/registration/submit/", self.payload(vid, email="race@gmail.com"))
        self.assertEqual(r.status_code, 400)
        self.assertIn("already registered", r.json()["errors"]["email"][0])
        self.assertEqual(Student.objects.filter(email="race@gmail.com").count(), 1)

    def test_archived_student_frees_the_email(self):
        s = self.register(email="old@gmail.com")
        self.client.force_login(self.admin)
        self.client.post(f"/dashboard/students/{s['wikischolar_id']}/archive/", {"reason": "duplicate"})
        self.client.logout()
        self.client.get("/")
        r = self.post_json("/api/registration/email/send-otp/", {"email": "old@gmail.com"})
        self.assertEqual(r.status_code, 200, r.content)


GSM_7 = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "ÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")


class ConfirmationSmsTests(WSTestCase):
    """After registering, the student gets an SMS (besides the email) with the ID and the contact address."""

    def _register_capturing_sms(self, **over):
        from unittest import mock

        from apps.notifications.providers.sms import ConsoleSmsProvider
        sent = []
        real_send = ConsoleSmsProvider.send

        def capture(provider, destination, body, subject=""):
            sent.append((destination, body))
            return real_send(provider, destination, body, subject)
        with mock.patch.object(ConsoleSmsProvider, "send", capture), \
                self.captureOnCommitCallbacks(execute=True):  # the email and SMS go out after commit
            s = self.register(**over)
        return s, sent

    def test_sms_is_sent_with_id_and_contact_email(self):
        s, sent = self._register_capturing_sms(phone="01812345678")
        self.assertEqual(len(sent), 1)
        destination, body = sent[0]
        self.assertEqual(destination, "01812345678")
        self.assertIn("registration successful", body)
        self.assertIn(s["wikischolar_id"], body)
        self.assertIn("info@wikischolar.bd", body)
        self.assertIn("Check your email regularly for exam announcements.", body)
        self.assertLessEqual(len(body), 160)
        self.assertTrue(set(body) <= GSM_7, set(body) - GSM_7)  # plain letters: one 160-character SMS
        log = Student.objects.get(wikischolar_id=s["wikischolar_id"]).notifications.get(channel="sms")
        self.assertEqual((log.kind, log.status, log.destination), ("confirmation", "sent", "01812345678"))
        # the confirmation email still goes out as before
        self.assertEqual(mail.outbox[-1].to, ["rahim@gmail.com"])

    def test_longest_id_fits_one_sms(self):
        from unittest import mock

        from apps.registration import services
        student = Student(wikischolar_id="WS-2027-999999999")
        self.assertLessEqual(len(services.confirmation_sms_text(student)), services.SMS_LIMIT)
        long_contact = {**services.CFG, "CONTACT_EMAIL": "x" * 150 + "@example.org"}
        with mock.patch.object(services, "CFG", long_contact):
            text = services.confirmation_sms_text(student)
        self.assertLessEqual(len(text), services.SMS_LIMIT)  # a too-long contact address is left out, not cut
        self.assertIn("WS-2027-999999999", text)
        self.assertIn("exam announcements", text)  # the reminder stays
        self.assertNotIn("example.org", text)

    def test_sms_problem_never_breaks_registration_or_email(self):
        from unittest import mock

        from apps.notifications.providers.sms import ConsoleSmsProvider
        with mock.patch.object(ConsoleSmsProvider, "send", side_effect=RuntimeError("gateway down")), \
                self.captureOnCommitCallbacks(execute=True):
            s = self.register(email="smsfails@gmail.com")
        self.assertTrue(s["wikischolar_id"].startswith("WS-"))
        self.assertEqual(mail.outbox[-1].to, ["smsfails@gmail.com"])
        log = Student.objects.get(wikischolar_id=s["wikischolar_id"]).notifications.get(channel="sms")
        self.assertEqual(log.status, "failed")
        self.assertIn("gateway down", log.error)


class EmailReminderTests(WSTestCase):
    """Exam announcements are sent by email: the success page, the confirmation email and the SMS
    (ConfirmationSmsTests) ask students to check their email regularly."""

    def test_success_page_and_confirmation_email(self):
        page = self.client.get("/").content.decode()
        self.assertIn("Check your email regularly.", page)
        self.assertIn("Exam announcements and other", page)
        self.assertIn("স্প্যাম/জাঙ্ক ফোল্ডারও চেক করুন", page)
        with self.captureOnCommitCallbacks(execute=True):
            self.register()
        email = mail.outbox[-1]
        line = "Please check this email address regularly: exam announcements"
        self.assertIn(line, email.body)
        self.assertLess(email.body.index(line), email.body.index("Questions?"))
        self.assertIn(line, email.alternatives[0][0])  # the HTML part too

    def test_customised_confirmation_gets_the_line_once(self):
        from importlib import import_module

        from django.apps import apps

        from apps.notifications.models import EmailTemplate
        migration = import_module("apps.registration.migrations.0010_exam_reminder_in_saved_email")
        custom = EmailTemplate.objects.create(
            key="registration.confirmation", subject="Done: {wikischolar_id}", is_customized=True,
            body="Hello {student_name},\nID: {wikischolar_id}\nQuestions? Write to {contact_email}\n")
        migration.forwards(apps, None)
        custom.refresh_from_db()
        self.assertEqual(custom.body, "Hello {student_name},\nID: {wikischolar_id}\n" + migration.LINE
                         + "\nQuestions? Write to {contact_email}\n")
        migration.forwards(apps, None)  # running again changes nothing
        custom.refresh_from_db()
        self.assertEqual(custom.body.count(migration.LINE), 1)
        # no contact line: added at the end
        self.assertEqual(migration.add_line("Hi\nID: {wikischolar_id}\n"),
                         "Hi\nID: {wikischolar_id}\n\n" + migration.LINE + "\n")
        # the saved wording is what gets sent
        with self.captureOnCommitCallbacks(execute=True):
            self.register()
        self.assertIn(migration.LINE, mail.outbox[-1].body)
        self.assertTrue(mail.outbox[-1].body.startswith("Hello Rahim Uddin,"))


class AnalyticsTagTests(WSTestCase):
    def test_no_tags_without_ids(self):
        html = self.client.get("/").content.decode()
        self.assertNotIn("fbevents.js", html)
        self.assertNotIn("ViewContent", html)
        self.assertNotIn("clarity.ms", html)

    @override_settings(WIKISCHOLAR={**settings.WIKISCHOLAR, "META_PIXEL_ID": "123456789", "CLARITY_ID": "abc123xyz"})
    def test_tags_on_form_page_when_ids_set(self):
        html = self.client.get("/").content.decode()
        self.assertIn("fbq('init', '123456789')", html)
        self.assertIn('fbq("track", "ViewContent")', html)
        # the base code (which defines fbq) comes before the page's ViewContent call
        self.assertLess(html.index("fbevents.js"), html.index("ViewContent"))
        self.assertIn('"clarity", "script", "abc123xyz"', html)

    @override_settings(WIKISCHOLAR={**settings.WIKISCHOLAR, "META_PIXEL_ID": "123456789", "CLARITY_ID": "abc123xyz"})
    def test_no_tags_on_dashboard(self):
        html = self.client.get("/dashboard/login/").content.decode()
        self.assertNotIn("fbevents.js", html)
        self.assertNotIn("clarity.ms", html)


class AutofillOffTests(WSTestCase):
    """Browser autofill put the guardian's saved name into the student's name and offered earlier
    students' details on shared devices, so the form turns it off everywhere (Nov 2026)."""

    def test_every_field_has_autofill_off(self):
        import re
        page = self.client.get("/").content.decode()
        form = re.search(r'<form[^>]*id="regForm"[^>]*>', page).group(0)
        self.assertIn('autocomplete="off"', form)
        fields = re.findall(r'<(?:input|select|textarea)\b[^>]*>', page[page.index(form):])
        checked = 0
        for tag in fields:
            kind = (re.search(r'type="([^"]+)"', tag) or [None, "text"])[1]
            if kind in ("hidden", "checkbox", "radio", "submit", "button"):
                continue
            name = re.search(r'name="([^"]+)"', tag)[1]
            want = {"email_otp": "one-time-code", "student_name": "ws-student-name",
                    "guardian_name": "ws-guardian-name"}.get(name, "off")
            self.assertIn(f'autocomplete="{want}"', tag, name)
            if name not in ("email_otp", "website") and tag.startswith("<input"):
                self.assertIn("data-1p-ignore", tag, name)
                self.assertIn('data-lpignore="true"', tag, name)
            checked += 1
        self.assertGreaterEqual(checked, 14)
        for token in ("name", "tel", "email", "on"):
            self.assertNotIn(f'autocomplete="{token}"', page)


class ContactLineTests(WSTestCase):
    """Families emailed questions the programme page already answers (Nov 2026), so the contact
    line links to that page before giving the email address."""

    def test_contact_line_links_info_page_then_email(self):
        page = self.client.get("/").content.decode()
        url = settings.WIKISCHOLAR["INFO_URL"]
        self.assertEqual(url, "https://wikischolar.bd/wikischolar-2027/")
        self.assertEqual(page.count(f'<a href="{url}" target="_blank" rel="noopener">WikiScholar 2027 page</a>'), 2)
        self.assertEqual(page.count(f'href="mailto:{settings.WIKISCHOLAR["CONTACT_EMAIL"]}"'), 2)
        self.assertNotIn("Questions? Contact us", page)

class GuardianNameMixupTests(WSTestCase):
    """About 1 in 10 guardians typed their own name as the student's, with or without autofill
    (Nov 2026), so the guardian's name is asked first and an identical student name is refused."""

    def test_guardian_name_comes_before_student_name(self):
        page = self.client.get("/").content.decode()
        self.assertLess(page.index('id="guardian_name"'), page.index('id="student_name"'))
        self.assertIn("not your own name", page)
        self.assertIn('placeholder="এখানে আপনার নাম (অভিভাবক) ইংরেজিতে লিখুন"', page)
        self.assertIn('placeholder="এখানে শিক্ষার্থীর নাম ইংরেজিতে লিখুন"', page)
        self.assertNotIn("your child", page[:page.index('id="student_name"')][-600:])
        self.assertIn('id="reviewList"', page)

    def test_same_name_is_refused(self):
        for student in ("Karim Uddin", "karim  uddin", "KARIM UDDIN.", "Karim-Uddin"):
            vid = self.verify_email("rahim@gmail.com")
            r = self.post_json("/api/registration/submit/", self.payload(vid, student_name=student))
            self.assertEqual(r.status_code, 400, student)
            self.assertIn("same as your name", r.json()["errors"]["student_name"][0])
        self.assertFalse(Student.objects.exists())

    def test_different_names_pass(self):
        s = self.register(student_name="Rahim Uddin", guardian_name="Karim Uddin")
        self.assertTrue(Student.objects.filter(wikischolar_id=s["wikischolar_id"]).exists())

    def test_same_name_message_has_bangla(self):
        from apps.registration import bangla
        from apps.registration.forms import SAME_NAME_ERROR
        self.assertIn(SAME_NAME_ERROR, bangla.MESSAGES)
