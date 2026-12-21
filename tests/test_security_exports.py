"""Security review, Dec 2026: contact details in batch CSVs, spreadsheet formulas in CSV downloads, and
the public submit endpoint answering "already registered" without a verified email."""
import csv
import io
import uuid

from apps.core.models import AuditLog
from apps.core.utils import csv_cell
from apps.notifications import services as notify
from apps.notifications.models import Channel
from apps.registration.models import Student

from .base import WSTestCase

FORMULA_NAME = "-HYPERLINK(CHAR(104)&CHAR(116))"


def read_csv(response):
    body = b"".join(response.streaming_content).decode("utf-8-sig")
    return list(csv.reader(io.StringIO(body)))


class CsvFormulaTests(WSTestCase):
    def test_csv_cell(self):
        for raw in ["=1+1", "+cmd", "-2", "@SUM(A1)", "\tx", "\rx"]:
            self.assertEqual(csv_cell(raw), "'" + raw)
        for raw in ["Rahim", "01712345678", "", 5, -3, None, "a=b"]:
            self.assertEqual(csv_cell(raw), raw)

    def test_student_export_writes_a_formula_name_as_text(self):
        wsid = self.register(student_name=FORMULA_NAME)["wikischolar_id"]
        self.client.force_login(self.admin)
        rows = read_csv(self.client.get("/dashboard/students/export.csv"))
        row = next(r for r in rows if wsid in r)
        self.assertIn("'" + FORMULA_NAME, row)
        self.assertNotIn(FORMULA_NAME, row)

    def test_school_export_writes_a_formula_name_as_text(self):
        self.school.name = "-SUM(1)"
        self.school.save()
        self.client.force_login(self.admin)
        rows = read_csv(self.client.get("/dashboard/schools/export.csv"))
        self.assertTrue(any("'-SUM(1)" in r for r in rows))


class BatchRecipientsCsvTests(WSTestCase):
    def setUp(self):
        super().setUp()
        self.wsid = self.register(student_name=FORMULA_NAME)["wikischolar_id"]
        self.client.force_login(self.admin)
        request = self.client.get("/dashboard/").wsgi_request
        self.batch = notify.create_batch(channel=Channel.SMS, students=Student.objects.all(), body="hi",
                                         name="Round 1", request=request)
        self.url = f"/dashboard/messages/{self.batch.batch_code}/recipients.csv"

    def test_viewer_gets_delivery_but_not_contact_details(self):
        self.client.force_login(self.viewer)
        rows = read_csv(self.client.get(self.url))
        self.assertNotIn("sent_to", rows[0])
        self.assertNotIn("01712345678", str(rows))
        self.assertEqual(rows[1][rows[0].index("wikischolar_id")], self.wsid)
        log = AuditLog.objects.filter(action="messages.recipients_exported").latest("id")
        self.assertFalse(log.meta["contacts"])

    def test_admin_with_export_permission_gets_contact_details(self):
        rows = read_csv(self.client.get(self.url))
        self.assertEqual(rows[1][rows[0].index("sent_to")], "01712345678")
        self.assertEqual(rows[1][rows[0].index("student_name")], "'" + FORMULA_NAME)


class SubmitNeedsVerifiedEmailFirstTests(WSTestCase):
    def test_random_verification_id_does_not_reveal_a_registered_email(self):
        self.register(email="victim@gmail.com")
        self.client.cookies.clear()
        self.client.get("/")
        r = self.post_json("/api/registration/submit/",
                           self.payload(str(uuid.uuid4()), email="victim@gmail.com", phone="01812345678"))
        self.assertEqual(r.json()["error"], "email_not_verified")
        self.assertNotIn("already registered", r.content.decode())

    def test_own_verified_code_does_not_unlock_checking_other_addresses(self):
        self.register(email="victim@gmail.com")
        self.client.cookies.clear()
        vid = self.verify_email("attacker@gmail.com")
        r = self.post_json("/api/registration/submit/",
                           self.payload(vid, email="victim@gmail.com", phone="01812345678"))
        self.assertEqual(r.json()["error"], "email_not_verified")
        self.assertNotIn("already registered", r.content.decode())

    def test_verified_email_still_gets_form_errors(self):
        vid = self.verify_email("rahim@gmail.com")
        r = self.post_json("/api/registration/submit/", self.payload(vid, phone="123"))
        self.assertEqual(r.json()["error"], "validation")
        self.assertIn("phone", r.json()["errors"])

    def test_email_matched_whatever_the_case(self):
        vid = self.verify_email("rahim@gmail.com")
        r = self.post_json("/api/registration/submit/", self.payload(vid, email=" Rahim@Gmail.com "))
        self.assertEqual(r.status_code, 201, r.content)
