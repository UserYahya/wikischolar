"""Previous / next buttons on the student page follow the list the admin came from."""
from urllib.parse import quote

from apps.registration.models import Student

from .base import WSTestCase


class StudentPrevNextTests(WSTestCase):
    def setUp(self):
        super().setUp()
        for i in range(3):
            self.register(email=f"s{i}@gmail.com", student_name=f"Name {'CBA'[i]}")
        self.ids = list(Student.objects.order_by("wikischolar_id").values_list("wikischolar_id", flat=True))
        self.client.force_login(self.admin)

    def page(self, wsid, list_qs=None):
        url = f"/dashboard/students/{wsid}/" + (f"?list={quote(list_qs)}" if list_qs is not None else "")
        return self.client.get(url).content.decode()

    def test_follows_the_sort_of_the_list(self):
        a, b, c = self.ids
        html = self.page(b, "sort=id")
        self.assertIn("2 of 3", html)
        self.assertIn(f'/dashboard/students/{a}/?list=sort%3Did', html)
        self.assertIn(f'/dashboard/students/{c}/?list=sort%3Did', html)
        first = self.page(a, "sort=id")
        self.assertIn('aria-disabled="true">← Previous', first)
        self.assertIn("1 of 3", first)
        # by name (A, B, C = the last, middle and first registered), the order flips
        self.assertIn(f'/dashboard/students/{b}/?list=sort%3Dname', self.page(c, "sort=name"))

    def test_follows_the_filters_and_the_list_links_carry_them(self):
        a, b, c = self.ids
        html = self.page(a, "q=s0@gmail.com&sort=id")
        self.assertIn("1 of 1", html)
        listing = self.client.get("/dashboard/students/", {"sort": "id"}).content.decode()
        self.assertIn(f'/dashboard/students/{a}/?list=sort%3Did', listing)

    def test_without_a_list_uses_all_students(self):
        self.assertIn("of 3", self.page(self.ids[1]))
