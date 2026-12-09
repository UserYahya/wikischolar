"""Dashboard -> Schools: every column sorts the whole list (in the database, before paging)."""
import re

from apps.reference.models import School

from .base import WSTestCase


class SchoolSortTests(WSTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        # self.school (Tongi Government High School, Gazipur/Tongi) gets 2 students
        self.register(email="a1@gmail.com")
        self.register(email="a2@gmail.com")
        self.b = School.objects.create(name="Alpha School", eiin="200001", district=self.gazipur, thana=self.kaliakair,
                                       verification_status="verified", source="admin")
        self.c = School.objects.create(name="Zulu School", eiin="100001", district=self.jessore, thana=self.sharsha,
                                       verification_status="verified", source="admin")

    def names(self, **params):
        html = self.client.get("/dashboard/schools/", params).content.decode()
        return re.findall(r'<td><a href="/dashboard/schools/\d+/">([^<]+)</a>', html), html

    def test_students_column_sorts_the_whole_list(self):
        names, html = self.names()
        self.assertIn('href="?sort=-students"', html)  # first click: most students first
        self.assertEqual(self.names(sort="-students")[0][0], "TONGI GOVERNMENT HIGH SCHOOL")
        self.assertEqual(self.names(sort="students")[0][-1], "TONGI GOVERNMENT HIGH SCHOOL")

    def test_name_and_eiin_with_blanks_last(self):
        self.assertEqual(self.names(sort="name")[0], ["ALPHA SCHOOL", "TONGI GOVERNMENT HIGH SCHOOL", "ZULU SCHOOL"])
        self.assertEqual(self.names(sort="-name")[0], ["ZULU SCHOOL", "TONGI GOVERNMENT HIGH SCHOOL", "ALPHA SCHOOL"])
        self.assertEqual(self.names(sort="eiin")[0], ["ZULU SCHOOL", "ALPHA SCHOOL", "TONGI GOVERNMENT HIGH SCHOOL"])
        self.assertEqual(self.names(sort="-eiin")[0][-1], "TONGI GOVERNMENT HIGH SCHOOL")  # no EIIN: last both ways
        self.assertEqual(self.names(sort="district")[0][-1], "ZULU SCHOOL")  # Jessore after Gazipur

    def test_headers_keep_filters_drop_page_and_toggle(self):
        _, html = self.names(sort="name", district=self.gazipur.pk, page=1)
        head = re.search(r"<thead>.*?</thead>", html, re.S).group(0)
        self.assertIn(f"district={self.gazipur.pk}", head)
        self.assertNotIn("page=", head)
        self.assertIn('aria-sort="ascending"', head)
        self.assertIn("sort=-name", head)  # second click reverses
        self.assertIn('name="sort" value="name"', html)  # Filter keeps the sort

    def test_unknown_sort_is_the_default_order(self):
        self.assertEqual(self.names(sort="bogus")[0], self.names()[0])

    def test_export_follows_the_sort(self):
        rows = b"".join(self.client.get("/dashboard/schools/export.csv", {"sort": "-name"}).streaming_content).decode()
        names = [line.split(",")[2] for line in rows.splitlines()[1:]]
        self.assertEqual(names, ["ZULU SCHOOL", "TONGI GOVERNMENT HIGH SCHOOL", "ALPHA SCHOOL"])
