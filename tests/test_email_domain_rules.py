"""Email domain rules: misspelt domains managed from the dashboard instead of code."""
from apps.core.models import AuditLog
from apps.notifications.models import EmailSuppression
from apps.registration.models import EmailDomainRule
from apps.registration.validators import impossible_email_domain, suggest_email_domain

from .base import WSTestCase

SEND = "/api/registration/email/send-otp/"


class EmailDomainRuleTests(WSTestCase):
    def send(self, email, **extra):
        self.client.get("/")
        return self.post_json(SEND, {"email": email, **extra})

    def test_seeded_rules_replace_the_old_hard_coded_lists(self):
        self.assertEqual(impossible_email_domain("a@gamil.com"), "gmail.com")
        self.assertEqual(impossible_email_domain("a@gemail.com"), "gmail.com")  # new pattern, 6 Dec
        self.assertEqual(suggest_email_domain("a@email.com"), "gmail.com")    # warn only
        self.assertIsNone(impossible_email_domain("a@email.com"))
        r = self.send("rahim@gemail.com")
        self.assertEqual(r.json()["error"], "email_impossible")
        self.assertEqual(EmailDomainRule.objects.get(pattern="gemail.com").times_matched, 1)

    def test_a_new_rule_works_at_once_and_turning_it_off_stops_it(self):
        self.assertIsNone(impossible_email_domain("a@gmeil.com"))
        rule = EmailDomainRule.objects.create(pattern="gmeil.com", action="block", correct_to="gmail.com")
        self.assertEqual(impossible_email_domain("a@gmeil.com"), "gmail.com")
        rule.active = False
        rule.save()
        self.assertIsNone(impossible_email_domain("a@gmeil.com"))

    def test_wildcard_catches_digits_before_gmail_but_never_gmail_itself(self):
        EmailDomainRule.objects.create(pattern="*gmail.com", action="block", correct_to="gmail.com")
        self.assertEqual(impossible_email_domain("a@12gmail.com"), "gmail.com")
        self.assertIsNone(impossible_email_domain("a@gmail.com"))
        self.assertEqual(self.send("rahim@gmail.com").status_code, 200)

    def test_warn_rule_asks_and_keep_sends(self):
        EmailDomainRule.objects.create(pattern="gmx.com", action="warn", correct_to="gmail.com")
        r = self.send("rahim@gmx.com")
        self.assertEqual(r.json()["typo_suggestion"], "gmail.com")
        r = self.post_json(SEND, {"email": "rahim@gmx.com", "confirm_typo": True})
        self.assertIn("verification_id", r.json())

    def test_dashboard_add_refuses_real_domains_and_audits(self):
        self.client.force_login(self.admin)
        add = lambda **d: self.client.post("/dashboard/messages/domain-rules/add/",
                                           {"action": "block", "correct_to": "gmail.com", "active": "on", **d})
        for bad in ("gmail.com", "*.com", "*mail.com", "gm*.com"):
            r = add(pattern=bad)
            self.assertEqual(r.status_code, 200, bad)
            self.assertFalse(EmailDomainRule.objects.filter(pattern=bad).exists(), bad)
        self.assertEqual(add(pattern="mail.com", action="block").status_code, 200)  # real provider: warn only
        r = add(pattern="@GMAILL.CO")
        self.assertEqual(r.status_code, 302)
        rule = EmailDomainRule.objects.get(pattern="gmaill.co")
        self.assertEqual(rule.created_by, self.admin)
        self.assertEqual(impossible_email_domain("a@gmaill.co"), "gmail.com")
        self.assertTrue(AuditLog.objects.filter(action="email_domain_rule.created").exists())
        self.client.post(f"/dashboard/messages/domain-rules/{rule.pk}/delete/")
        self.assertIsNone(impossible_email_domain("a@gmaill.co"))
        self.assertTrue(AuditLog.objects.filter(action="email_domain_rule.deleted").exists())

    def test_page_suggests_uncovered_bounce_domains_and_tests_an_address(self):
        for e in ("x@gmal.com", "y@gmal.com", "z@gemail.com", "w@gmail.com"):
            EmailSuppression.objects.create(email=e, reason="550")
        self.client.force_login(self.viewer)
        r = self.client.get("/dashboard/messages/domain-rules/", {"test": "rahim@gemail.com"})
        self.assertEqual(r.status_code, 200)
        domains = [s["domain"] for s in r.context["suggestions"]]
        self.assertEqual(domains, ["gmal.com"])  # gemail.com is already blocked; gmail.com is real
        self.assertEqual(r.context["suggestions"][0]["count"], 2)
        self.assertIn("Blocked", r.context["test_result"])
        self.assertFalse(r.context["can_edit"])
        r = self.client.post("/dashboard/messages/domain-rules/add/",
                             {"pattern": "gmal.com", "action": "block", "correct_to": "gmail.com", "active": "on"})
        self.assertNotEqual(r.status_code, 302)
        self.assertFalse(EmailDomainRule.objects.filter(pattern="gmal.com").exists())
