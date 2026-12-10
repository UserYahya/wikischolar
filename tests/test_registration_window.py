"""Registration window: opening and closing times, the messages shown outside them, the grace time for
someone already filling in the form, the form's test mode, and late-registration invite links."""
from datetime import timedelta

from django.core import mail
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.richtext import clean
from apps.registration import services as reg
from apps.registration.models import RegistrationInvite, RegistrationWindow, Student

from .base import WSTestCase


def window(**kw):
    w = RegistrationWindow.objects.filter(pk=1).first() or RegistrationWindow(pk=1)
    for k, v in kw.items():
        setattr(w, k, v)
    w.save()  # clears the cached copy
    return w


class WindowCase(WSTestCase):
    def now(self, **delta):
        return timezone.now() + timedelta(**delta)

    def send(self, email="rahim@gmail.com", client=None):
        return self.post_json("/api/registration/email/send-otp/", {"email": email}, client)

    def started_before_close(self, minutes_ago=30):
        session = self.client.session
        session[reg.FORM_STARTED] = self.now(minutes=-minutes_ago).timestamp()
        session.save()


class OpenAndClosedTests(WindowCase):
    def test_no_times_means_open_as_before(self):
        self.assertContains(self.client.get("/"), 'id="regForm"')
        self.register()

    def test_before_the_open(self):
        window(opens_at=self.now(days=2), before_message_html='<p>Opens <strong>{opens}</strong></p>')
        page = self.client.get("/")
        self.assertNotContains(page, 'id="regForm"')
        self.assertContains(page, "Opens <strong>")
        self.assertContains(page, 'name="robots" content="noindex"')
        r = self.send()
        self.assertEqual((r.status_code, r.json()["error"]), (403, "not_open_yet"))
        self.assertIn("Opens", r.json()["message_html"])

    def test_after_the_close_every_step_is_refused(self):
        window(closes_at=self.now(minutes=-1))
        self.assertContains(self.client.get("/"), "Registration has closed")  # the default message
        for url, data in [("/api/registration/email/send-otp/", {"email": "a@gmail.com"}),
                          ("/api/registration/email/verify-otp/", {"verification_id": "x", "code": "1"}),
                          ("/api/registration/submit/", {})]:
            r = self.post_json(url, data)
            self.assertEqual((r.status_code, r.json()["error"]), (403, "registration_closed"), url)
        self.assertEqual(self.client.get("/api/registration/email/check/", {"email": "a@gamil.com"}).status_code, 403)

    def test_countdown_banner_near_the_end(self):
        window(closes_at=self.now(days=2, hours=8, minutes=30), countdown_days=3)
        page = self.client.get("/")
        self.assertContains(page, '<span data-left="en">2 days 8 hours</span> left')
        self.assertContains(page, '<span data-left="bn">২ দিন ৮ ঘণ্টা</span> বাকি')
        self.assertContains(page, "নিবন্ধন শেষ হবে")
        window(countdown_days=0)
        self.assertNotContains(self.client.get("/"), 'id="countdownBar"')

    def test_form_and_dashboard_say_the_same(self):
        """Same closing time format and same time left on the form and the dashboard (they used to differ:
        "23:59 (2 days 8 h left)" on the dashboard, "11:59 PM (2 days left)" on the form)."""
        w = window(closes_at=self.now(days=2, hours=8, minutes=30), countdown_days=3)
        closes = timezone.localtime(w.closes_at).strftime(reg.WINDOW_STRFTIME)
        form = self.client.get("/").content.decode()
        self.client.force_login(self.super)
        for page in (form, self.client.get("/dashboard/registration-window/").content.decode(),
                     self.client.get("/dashboard/").content.decode()):
            self.assertIn(closes, page)
            self.assertIn("2 days 8 hours", page)

    def test_bangla_dates(self):
        from datetime import datetime

        from apps.core.utils import bn_datetime
        at = lambda h, m: timezone.make_aware(datetime(2026, 12, 12, h, m))  # noqa: E731 (a Saturday)
        self.assertEqual(bn_datetime(at(23, 59)), "শনিবার, ১২ ডিসেম্বর ২০২৬, রাত ১১:৫৯")
        self.assertEqual(bn_datetime(at(0, 30)), "শনিবার, ১২ ডিসেম্বর ২০২৬, রাত ১২:৩০")
        self.assertEqual(bn_datetime(at(9, 5)), "শনিবার, ১২ ডিসেম্বর ২০২৬, সকাল ৯:০৫")
        self.assertEqual(bn_datetime(at(12, 0)), "শনিবার, ১২ ডিসেম্বর ২০২৬, দুপুর ১২:০০")
        self.assertEqual(bn_datetime(at(15, 30)), "শনিবার, ১২ ডিসেম্বর ২০২৬, বিকাল ৩:৩০")
        self.assertEqual(bn_datetime(at(18, 45)), "শনিবার, ১২ ডিসেম্বর ২০২৬, সন্ধ্যা ৬:৪৫")
        # on the form's banner, and in {closes_bn} / {opens_bn}
        w = window(closes_at=self.now(days=2, hours=8, minutes=30), countdown_days=3)
        self.assertContains(self.client.get("/"), f"নিবন্ধন শেষ হবে <strong>{bn_datetime(w.closes_at)}</strong>")
        w = window(opens_at=self.now(days=1), closes_at=self.now(days=9), before_message_html="<p>{opens_bn} | {opens}</p>")
        self.assertContains(self.client_class().get("/"), f"{bn_datetime(w.opens_at)} | ")
        window(opens_at=self.now(days=1), before_message_html="")  # the default message uses the Bangla date
        self.assertContains(self.client_class().get("/"), f"নিবন্ধন শুরু হবে <strong>{bn_datetime(w.opens_at)}</strong>")

    def test_time_left_words(self):
        cases = {86400 * 2 + 3600 * 8 + 59: ("2 days 8 hours", "২ দিন ৮ ঘণ্টা"),
                 86400: ("1 day", "১ দিন"), 86400 + 60: ("1 day", "১ দিন"),
                 3600 * 5 + 60 * 12 + 30: ("5 hours 12 minutes", "৫ ঘণ্টা ১২ মিনিট"),
                 3600: ("1 hour", "১ ঘণ্টা"), 61: ("1 minute", "১ মিনিট"),
                 59: ("less than a minute", "এক মিনিটেরও কম"), -5: ("less than a minute", "এক মিনিটেরও কম")}
        for seconds, words in cases.items():
            self.assertEqual(reg.time_left(seconds), words, seconds)

    def test_override(self):
        window(closes_at=self.now(minutes=-5), override="open")
        self.assertContains(self.client.get("/"), 'id="regForm"')
        window(closes_at=None, override="closed", override_closed_at=self.now(minutes=-20))
        self.assertNotContains(self.client.get("/"), 'id="regForm"')


class GraceTests(WindowCase):
    def test_someone_already_on_the_form_can_finish_for_15_minutes(self):
        vid = self.verify_email()  # the form was opened (and the email verified) while registration was open
        self.started_before_close(30)  # ...half an hour ago
        window(closes_at=self.now(minutes=-10), grace_minutes=15)
        page = self.client.get("/")
        self.assertContains(page, 'id="graceBar"')
        r = self.post_json("/api/registration/submit/", self.payload(vid))
        self.assertEqual(r.status_code, 201, r.content)

    def test_grace_ends_after_15_minutes(self):
        self.started_before_close(60)
        window(closes_at=self.now(minutes=-16), grace_minutes=15)
        self.assertEqual(self.send().status_code, 403)

    def test_a_new_visitor_after_the_close_gets_no_grace(self):
        window(closes_at=self.now(minutes=-1))
        other = self.client_class()
        self.assertNotContains(other.get("/"), 'id="regForm"')
        self.assertEqual(self.send(client=other).status_code, 403)

    def test_closing_by_hand_gives_grace_from_that_moment(self):
        self.client.force_login(self.super)
        self.client.get("/")
        self.client.post("/dashboard/registration-window/", {"override": "closed", "grace_minutes": 15,
                                                              "countdown_days": 3})
        self.assertEqual(RegistrationWindow.current().override, "closed")
        self.assertEqual(self.send().status_code, 200)  # within the grace time
        self.assertEqual(self.send("x@gmail.com", client=self.client_class()).status_code, 403)


class RichTextTests(WindowCase):
    def test_cleaning(self):
        out = clean('<p style="text-align:center;position:fixed">Hi <span style="color:#ff0000;'
                    'background-color:rgb(255,255,0);font-size:20px">x</span>'
                    '<span style="font-size:99px;color:red;background:url(x)">y</span><script>a()</script>'
                    '<img src=x onerror=a()><a href="javascript:x">j</a><a href="https://wikischolar.bd" onclick="x">ok</a>'
                    '<ul><li style="text-align:right">li</li></ul><h2>H</h2><div>d</div></p>')
        self.assertIn('style="text-align: center"', out)
        self.assertIn("color: #ff0000; background-color: rgb(255, 255, 0); font-size: 20px", out)
        for bad in ("position", "99px", "red", "url(", "<script", "<img", "onerror", "javascript", "onclick", "<div"):
            self.assertNotIn(bad, out)
        self.assertIn('href="https://wikischolar.bd"', out)
        self.assertIn('<li style="text-align: right">', out)

    def test_placeholders_and_saved_messages_are_cleaned(self):
        self.client.force_login(self.super)
        closes = timezone.localtime(self.now(minutes=-1)).strftime("%Y-%m-%dT%H:%M")
        r = self.client.post("/dashboard/registration-window/", {
            "closes_at": closes, "override": "auto", "grace_minutes": 15, "countdown_days": 3,
            "after_message_html": '<p>Closed on {closes}<script>x()</script></p>'})
        self.assertEqual(r.status_code, 302)
        w = RegistrationWindow.current()
        self.assertNotIn("script", w.after_message_html)
        page = self.client_class().get("/").content.decode()
        self.assertRegex(page, r"Closed on \w{3} \d{1,2} \w{3} \d{4}, \d{1,2}:\d{2} [AP]M")
        self.assertTrue(AuditLog.objects.filter(action="registration.window_changed").exists())

    def test_close_must_be_after_open_and_viewers_cannot_change(self):
        self.client.force_login(self.super)
        r = self.client.post("/dashboard/registration-window/", {
            "opens_at": "2026-12-20T10:00", "closes_at": "2026-12-19T10:00", "override": "auto",
            "grace_minutes": 15, "countdown_days": 3})
        self.assertContains(r, "must be after the opening time")
        self.client.force_login(self.viewer)
        self.client.post("/dashboard/registration-window/", {"override": "closed", "grace_minutes": 15, "countdown_days": 3})
        self.assertEqual(RegistrationWindow.current().override, "auto")

    def test_preview(self):
        self.client.force_login(self.admin)
        r = self.client.post("/dashboard/registration-window/preview/", {
            "which": "before", "before_message_html": "<p><strong>Soon</strong><script>x</script></p>",
            "override": "auto", "grace_minutes": 15, "countdown_days": 3})
        self.assertContains(r, "<strong>Soon</strong>")
        self.assertNotContains(r, "<script>x")


class TestModeTests(WindowCase):
    def start(self, user=None):
        self.client.force_login(user or self.admin)
        return self.client.post("/dashboard/registration-window/test/start/")

    def test_test_mode_opens_a_closed_form_for_this_browser_only(self):
        window(closes_at=self.now(days=-1))
        self.assertEqual(self.start().status_code, 302)
        page = self.client.get("/")
        self.assertContains(page, "TEST MODE")
        vid = self.verify_email("tester@gmail.com")
        self.assertTrue(mail.outbox[-1].subject.startswith("[TEST] "))
        r = self.post_json("/api/registration/submit/", self.payload(vid, email="tester@gmail.com"))
        self.assertEqual(r.status_code, 201, r.content)
        wsid = r.json()["summary"]["wikischolar_id"]
        self.assertTrue(wsid.startswith("TEST-"))
        self.assertFalse(Student.objects.filter(wikischolar_id=wsid).exists())  # hidden everywhere
        self.assertTrue(Student.all_objects.filter(wikischolar_id=wsid, is_test=True).exists())
        self.assertFalse(reg.email_registered("tester@gmail.com"))
        self.assertTrue(any(m.subject.startswith("[TEST] ") for m in mail.outbox if "tester@gmail.com" in m.to))
        self.assertNotContains(self.client.get("/dashboard/students/"), wsid)
        export = b"".join(self.client.get("/dashboard/students/export.csv").streaming_content).decode() \
            if self.admin.has_perm_code("students.export") else ""
        self.assertNotIn(wsid, export)
        # the public (another browser) still sees it closed
        self.assertNotContains(self.client_class().get("/"), 'id="regForm"')

    def test_viewer_cannot_start_test_mode(self):
        self.assertEqual(self.start(self.viewer).status_code, 403)

    def test_real_ids_are_not_used_up_and_cleanup(self):
        self.start()
        vid = self.verify_email("t1@gmail.com")
        self.post_json("/api/registration/submit/", self.payload(vid, email="t1@gmail.com"))
        self.client.get("/dashboard/registration-window/test/stop/")
        self.client.logout()
        real = self.register(email="real@gmail.com")
        self.assertTrue(real["wikischolar_id"].startswith("WS-"))
        self.client.force_login(self.admin)
        page = self.client.get("/dashboard/registration-window/test-registrations/")
        self.assertContains(page, "TEST-")
        self.client.post("/dashboard/registration-window/test-registrations/delete/")
        self.assertFalse(Student.all_objects.filter(is_test=True).exists())
        self.assertTrue(Student.objects.filter(email="real@gmail.com").exists())
        log = AuditLog.objects.get(action="registration.test_registrations_deleted")
        self.assertEqual(log.meta["count"], 1)


    def test_database_still_refuses_to_delete_real_students(self):
        from django.db import IntegrityError, models, transaction
        self.register(email="real@gmail.com")
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.QuerySet.delete(Student.objects.filter(email="real@gmail.com"))
        self.assertTrue(Student.objects.filter(email="real@gmail.com").exists())


class InviteTests(WindowCase):
    def make(self, **kw):
        return RegistrationInvite.objects.create(token=kw.pop("token", "tok-123"), note="Late",
                                                 expires_at=kw.pop("expires_at", self.now(hours=2)), **kw)

    def test_invite_opens_a_closed_form_once(self):
        invite = self.make()
        window(closes_at=self.now(days=-1))
        r = self.client.get("/", {"invite": invite.token})
        self.assertEqual(r.status_code, 302)  # the token goes into the session, out of the address bar
        self.assertContains(self.client.get("/"), "this link lets you register")
        vid = self.verify_email("late@gmail.com")
        r = self.post_json("/api/registration/submit/", self.payload(vid, email="late@gmail.com"))
        self.assertEqual(r.status_code, 201, r.content)
        s = Student.objects.get(email="late@gmail.com")
        self.assertEqual(s.invite_id, invite.pk)
        self.assertTrue(s.wikischolar_id.startswith("WS-"))
        invite.refresh_from_db()
        self.assertEqual(invite.uses, 1)
        self.assertNotContains(self.client.get("/"), 'id="regForm"')  # used up

    def test_expired_or_revoked_invite_is_refused(self):
        window(closes_at=self.now(days=-1))
        self.make(token="old", expires_at=self.now(minutes=-1))
        self.make(token="gone", revoked_at=self.now(minutes=-1))
        for token in ("old", "gone", "nope"):
            self.assertContains(self.client.get("/", {"invite": token}), "has expired or has already been used")

    def test_admin_creates_and_revokes_links(self):
        self.client.force_login(self.super)
        r = self.client.post("/dashboard/registration-window/invites/new/", {"note": "Rahim", "hours": 48, "max_uses": 1},
                             follow=True)
        invite = RegistrationInvite.objects.get(note="Rahim")
        self.assertContains(r, f"?invite={invite.token}")
        self.client.post(f"/dashboard/registration-window/invites/{invite.pk}/revoke/")
        invite.refresh_from_db()
        self.assertIsNotNone(invite.revoked_at)
        self.client.force_login(self.admin)  # not a Super Admin
        self.assertEqual(self.client.post("/dashboard/registration-window/invites/new/",
                                          {"note": "x", "hours": 1, "max_uses": 1}).status_code, 403)


class DashboardTests(WindowCase):
    def test_page_overview_and_late_filter(self):
        early = self.register(email="early@gmail.com")["wikischolar_id"]
        Student.objects.filter(email="early@gmail.com").update(created_at=self.now(days=-2))
        late = self.register(email="late@gmail.com")["wikischolar_id"]  # now, i.e. after the close set below
        window(closes_at=self.now(days=-1))
        self.client.force_login(self.super)
        self.assertContains(self.client.get("/dashboard/registration-window/"), "Closed")
        self.assertContains(self.client.get("/dashboard/"), "1 registered after the close")
        page = self.client.get("/dashboard/students/", {"late": "1"})
        self.assertContains(page, late)
        self.assertNotContains(page, early)
