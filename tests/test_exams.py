"""Exams module: the Examiner role, who may open what, the answer-key time lock, the question file,
reading simulated photos of the answer sheet, deciding doubtful sheets, marking and results."""
import importlib
import random
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.apps import apps as django_apps
from django.conf import settings
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from apps.core.models import Admin, AuditLog, Role
from apps.core.permissions import ROLE_PERMISSIONS
from apps.exams import crypto, services, sets, xlsx
from apps.exams.forms import DesignForm
from apps.exams.models import (BLANK, MULTI, Candidate, Decision, ExamEvent, ExamStaff, Paper, Result, Scan, Sheet,
                               SheetDesign)
from apps.exams.omr import read, spec
from apps.exams.omr import render as omr_render
from apps.notifications.models import EmailBatch, NotificationLog, SmsBatch
from apps.registration.models import Student

from . import omr_sim as sim
from .base import WSTestCase

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
KEY10 = [0, 1, 2, 3, 0, 1, 2, 3, 0, 1]
# Fixed question orders for the four sets of the ten-question test exam (number p of set s is
# uploaded question (p + s + 1) % 10). With KEY10, two of these sets agree on at most two answers.
ROT = [[(p + r) % 10 for p in range(10)] for r in (1, 2, 3, 4)]


def question_file(n=10, key=None, rows=None):
    key = key or (KEY10 * 10)[:n]
    rows = rows or [[f"প্রশ্ন {i + 1}: সঠিক উত্তর কোনটি?", f"ক-{i}", f"খ-{i}", f"গ-{i}", f"ঘ-{i}", "ABCD"[key[i]]]
                    for i in range(n)]
    return xlsx.write_table(["Question", "A", "B", "C", "D", "Answer"], rows)


class OmrSpecTests(SimpleTestCase):
    def test_version_cells_round_trip_and_reject_damage(self):
        for code in (1, 7, 128, 255):
            bits = spec.form_bits(code)
            self.assertEqual(spec.decode_form_bits(bits), code)
            self.assertEqual(read._decode_bits([bool(b) for b in bits]), code)
            broken = bits[:]
            broken[4] ^= 1
            self.assertIsNone(spec.decode_form_bits(broken))
        with self.assertRaises(ValueError):
            spec.form_bits(256)

    def test_layout_fits_the_page_for_every_size(self):
        for n in (5, 20, 21, 60, 61, 100):
            lay = spec.layout(n, 1)
            self.assertEqual(len(lay["answers"]), n)
            xs = [x for q in lay["answers"] for x, _y in q]
            ys = [y for q in lay["answers"] for _x, y in q]
            self.assertGreater(min(xs), 16)
            self.assertLess(max(xs), 194)
            self.assertLess(max(ys), 276)  # clear of the bottom corner squares
        with self.assertRaises(ValueError):
            spec.layout(101, 1)

    def test_set_code_fits_beside_the_id_and_old_sheets_do_not_move(self):
        for n in (5, 60, 100):
            plain = spec.layout(n, 1)
            self.assertIsNone(plain["set"])
            self.assertEqual(plain, spec.layout(n, 1, 1))
            for count in (2, 3, 4):
                lay = spec.layout(n, 1, count)
                block = lay["set"]
                self.assertEqual((block["count"], len(block["xs"])), (count, count))
                self.assertEqual(block["y"], lay["id"]["rows"][block["row"]])     # read on a row that has edge ticks
                x0, y0, x1, y1 = block["frame"]
                self.assertGreater(block["xs"][0] - block["d"] / 2, x0)
                self.assertLess(block["xs"][-1] + block["d"] / 2, x1)
                self.assertLess(x1, lay["id"]["cols"][0] - lay["id"]["d"] / 2)      # clear of the ID bubbles
                self.assertGreater(x0, lay["name_box"][2])                           # and of the handwriting
                self.assertLess(y1, spec.ROW0 - 8)                                   # and of the answers
                # nothing else moves when a set code is added
                self.assertEqual({k: v for k, v in lay.items() if k != "set"}, {k: v for k, v in plain.items() if k != "set"})
        for bad in (0, 5):
            with self.assertRaises(ValueError):
                spec.layout(60, 1, bad)

    def test_what_is_written_by_hand_goes_in_boxes(self):
        x0, y0, x1, y1 = spec.NAME_BOX
        boxes = [(x, y, x + w, y + h) for _label, x, y, w, h in omr_render.WRITE_FIELDS]
        self.assertEqual(len(boxes), 7)
        for bx0, by0, bx1, by1 in boxes:
            self.assertTrue(x0 < bx0 < bx1 < x1 and y0 < by0 < by1 < y1)     # inside the part people look at on screen
            self.assertGreaterEqual(by1 - by0, 11)                           # room to write under the label
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                self.assertTrue(a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1], (a, b))   # none touch
        for design in (sim.design(60, 7, sets=4), sim.design(100, 9)):
            source = omr_render.sheet_source(design)
            self.assertEqual(source.count("#field("), 7)
            self.assertNotIn("#rule(", source)                               # no loose lines to write on


class QuestionFileTests(SimpleTestCase):
    def test_reads_a_valid_file(self):
        questions, errors, warnings = xlsx.read_questions(question_file(10), expected=10)
        self.assertEqual((errors, warnings), ([], []))
        self.assertEqual([q["answer"] for q in questions], KEY10)
        self.assertEqual(questions[0]["options"], ["ক-0", "খ-0", "গ-0", "ঘ-0"])

    def test_refuses_bad_rows_with_their_row_number(self):
        rows = [["Q1", "a", "b", "c", "d", "E"], ["", "a", "b", "c", "d", "A"], ["Q3", "a", "a", "c", "d", "ক"],
                ["Q4", "a", "b", "c", "", "2"]]
        _q, errors, _w = xlsx.read_questions(question_file(rows=rows))
        text = " ".join(errors)
        self.assertIn("Row 2: the answer must be", text)
        self.assertIn("Row 3: the question is empty", text)
        self.assertIn("Row 4: two options are the same", text)
        self.assertIn("Row 5: option D is empty", text)

    def test_wrong_count_bijoy_and_junk(self):
        _q, errors, _w = xlsx.read_questions(question_file(8), expected=10)
        self.assertIn("8 questions, but this exam is set for 10", errors[0])
        rows = [["evsjv‡`‡ki ivRavbx †Kv_vq?", "XvKv", "Lyjbv", "ivRkvnx", "wm‡jU", "A"]]
        _q, errors, warnings = xlsx.read_questions(question_file(rows=rows))
        self.assertEqual(errors, [])
        self.assertIn("Bijoy", warnings[0])
        with self.assertRaises(xlsx.QuestionFileError):
            xlsx.read_questions(b"not a spreadsheet")
        with self.assertRaises(xlsx.QuestionFileError):
            xlsx.read_questions(xlsx.write_table(["Name", "Phone"], [["x", "y"]]))

    def test_sets_warn_about_a_question_that_leans_on_another(self):
        rows = [[f"প্রশ্ন {i}", "a", "b", "c", "d", "A"] for i in range(5)]
        rows[2][0] = "উদ্দীপকটি পড়ে ৩ ও ৪ নং প্রশ্নের উত্তর দাও"
        data = question_file(5, rows=rows)
        self.assertEqual(xlsx.read_questions(data)[1:], ([], []))
        _questions, errors, warnings = xlsx.read_questions(data, sets=True)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("Row 4", warnings[0])

    def test_written_text_can_never_be_a_formula(self):
        data = xlsx.write_table(["Name"], [["=HYPERLINK(\"http://x\")"]])
        grid = xlsx.read_grid(data)
        self.assertEqual(grid[1]["A"], '=HYPERLINK("http://x")')
        self.assertFalse(grid[1]["_formula"])  # stored as text, not as a formula cell


class SetOrderTests(SimpleTestCase):
    """The question order of each set, and putting a sheet's answers back into the uploaded order."""

    def test_orders_are_complete_and_share_no_place(self):
        for n in (5, 10, 60, 100):
            orders = sets.make_orders(n)
            self.assertTrue(sets.valid(orders, n))
            for i in range(4):
                for j in range(i + 1, 4):   # no question has the same number in two sets
                    self.assertFalse(any(a == b for a, b in zip(orders[i], orders[j])), (n, i, j))
        self.assertNotEqual(sets.make_orders(60), sets.make_orders(60))
        with self.assertRaises(ValueError):
            sets.make_orders(3)
        self.assertFalse(sets.valid([[0, 1], [1, 0]], 2))       # always four orders
        self.assertFalse(sets.valid([[0, 0, 1]] * 4, 3))        # each one every question exactly once
        self.assertFalse(sets.valid([], 10))

    def test_marking_through_a_set_equals_marking_the_uploaded_order(self):
        rng = random.Random(11)
        for n in (10, 60, 100):
            orders = sets.make_orders(n, rng)
            key = [rng.randrange(4) for _ in range(n)]
            chosen = [rng.choice([0, 1, 2, 3, BLANK, MULTI]) for _ in range(n)]   # per uploaded question
            for order in orders:
                on_sheet = [chosen[q] for q in order]               # where the student marks them on this set
                self.assertEqual(sets.to_master(on_sheet, order), chosen)
                placed = sets.set_key(key, order)
                self.assertEqual(sum(a == k for a, k in zip(on_sheet, placed)), sum(a == k for a, k in zip(chosen, key)))
        with self.assertRaises(ValueError):
            sets.to_master([0] * 9, ROT[0])        # one answer short
        with self.assertRaises(ValueError):
            sets.to_master([0] * 10, [0] * 10)     # not an order

    def test_a_wrong_set_shows_only_when_the_answers_say_so_clearly(self):
        rng = random.Random(5)
        n = 60
        orders = sets.make_orders(n, rng)
        key = [rng.randrange(4) for _ in range(n)]

        def sheet(of_set, right):   # a student with `right` correct answers, holding the paper of this set
            chosen = [k if i < right else (k + 1) % 4 for i, k in enumerate(key)]
            return [chosen[q] for q in orders[of_set]]

        strong = sheet(2, 48)
        self.assertEqual(sets.fit(strong, key, orders, 4)[2], 48)
        self.assertIsNone(sets.better_set(strong, key, orders, 4, 2))       # marked as its own set: no doubt
        self.assertEqual(sets.better_set(strong, key, orders, 4, 0), 2)     # marked as another: the answers say which
        self.assertEqual(sets.clear_set(strong, key, orders, 4), 2)
        blank = [BLANK] * n
        self.assertIsNone(sets.better_set(blank, key, orders, 4, 0))
        self.assertIsNone(sets.clear_set(blank, key, orders, 4))
        self.assertIsNone(sets.clear_set(strong, key, orders, 1))
        self.assertEqual((sets.margin(0), sets.margin(60), sets.margin(100)), (5, 12, 16))
        # sheets that are right for their own set are not doubted, strong or weak
        doubted = 0
        for trial in range(300):
            own = trial % 4
            doubted += sets.better_set(sheet(own, 15 + trial % 46), key, orders, 4, own) is not None
        self.assertEqual(doubted, 0)


class ReaderTests(SimpleTestCase):
    """The sheet design and the reader agree, on simulated phone photos."""

    def test_reads_marks_blanks_doubles_and_the_id(self):
        d = sim.design(60, form_code=3)
        answers = [(i % 4) for i in range(60)]
        answers[4] = None
        answers[9] = (0, 2)
        res = read.read_image(sim.shoot(sim.fill_sheet(d, "004217", answers, seed=3), seed=11), spec.layout(60, 3))
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["id"], "004217")
        self.assertEqual(res["answers"][4], "B")
        self.assertEqual(res["answers"][9], "M")
        expected = [a for i, a in enumerate(answers) if i not in (4, 9)]
        self.assertEqual([a for i, a in enumerate(res["answers"]) if i not in (4, 9)], expected)

    def test_upload_size_reads_like_full_size(self):
        """The Scan page sends 1600 px at JPEG 0.80 (EXAMS UPLOAD_*), for slow connections: a 12 MP photo
        scaled down that far reads exactly like the full-size one, including faint, ticked, crossed and dot marks."""
        import cv2
        d = sim.design(100, form_code=3)
        answers = [(i * 7) % 4 for i in range(100)]
        kinds = {5: "faint", 17: "tick", 33: "cross", 48: "dot", 71: "partial"}
        photo = sim.shoot(sim.fill_sheet(d, "004217", answers, seed=6, kinds=kinds), seed=16, out_w=3024, out_h=4032)
        h, w = photo.shape[:2]
        f = settings.EXAMS["UPLOAD_MAX_SIDE"] / max(h, w)
        small = cv2.resize(photo, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)
        data = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, round(settings.EXAMS["UPLOAD_QUALITY"] * 100)])[1]
        self.assertLess(len(data), 400 * 1024)
        full = read.read_image(photo, spec.layout(100, 3))
        sent = read.read_image(cv2.imdecode(data, cv2.IMREAD_COLOR), spec.layout(100, 3))
        self.assertTrue(full["ok"] and sent["ok"], (full, sent))
        self.assertEqual((sent["id"], sent["answers"]), (full["id"], full["answers"]))

    def test_doubtful_marks_are_flagged_never_guessed(self):
        d = sim.design(20, form_code=3)
        answers = [1] * 20
        res = read.read_image(sim.shoot(sim.fill_sheet(d, "0000?1", answers, seed=5, kinds={7: "faint", 12: "tick"}),
                                        seed=6), spec.layout(20, 3))
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["id"], "0000?1")       # an empty ID column is a ?, not a guess
        for q in (7, 12):
            self.assertIn(res["answers"][q - 1], ("F", 1))  # flagged for a person, or read right: never wrong
        self.assertEqual(res["answers"][7 - 1], "F")
        self.assertEqual([a for i, a in enumerate(res["answers"]) if i + 1 not in (7, 12)], [1] * 18)

    def test_sideways_and_upside_down_photos(self):
        d = sim.design(30, form_code=3)
        answers = [(i * 3) % 4 for i in range(30)]
        sheet = sim.fill_sheet(d, "123456", answers, seed=2)
        for turn in (1, 2, 3):
            res = read.read_image(sim.shoot(sheet, seed=20 + turn, turn=turn), spec.layout(30, 3))
            self.assertTrue(res["ok"], (turn, res))
            self.assertEqual((res["id"], res["answers"]), ("123456", answers))

    def test_reads_a_hundred_questions_and_the_set_code(self):
        d = sim.design(100, form_code=3, sets=4)
        template = spec.layout(100, 3, 4)
        answers = [(i * 7) % 4 for i in range(100)]
        answers[98] = None
        res = read.read_image(sim.shoot(sim.fill_sheet(d, "654321", answers, seed=8, set_mark=2), seed=9, turn=2), template)
        self.assertTrue(res["ok"], res)
        self.assertEqual((res["id"], res["set"]), ("654321", 2))
        self.assertEqual(res["answers"], ["B" if a is None else a for a in answers])
        # the set is never guessed: no bubble, two bubbles and a tick are reported as what they are
        for marks, want in (({}, "B"), ({"set_mark": (0, 3)}, "M"), ({"set_mark": 1, "set_kind": "tick"}, "F")):
            res = read.read_image(sim.shoot(sim.fill_sheet(d, "654321", answers, seed=8, **marks), seed=10), template)
            self.assertEqual((res["ok"], res["set"]), (True, want), marks)
        # a sheet without a set code reads as before, and reports no set
        res = read.read_image(sim.shoot(sim.fill_sheet(sim.design(100, 3), "654321", answers, seed=8), seed=9),
                              spec.layout(100, 3))
        self.assertEqual((res["id"], res["set"]), ("654321", None))
        self.assertEqual(res["answers"], ["B" if a is None else a for a in answers])

    def test_a_real_print_sends_no_blank_bubble_to_a_person(self):
        """What the first printed sheets showed (December 2026): the light ink does not vanish in a
        photo and is never even across the page, and the middle of the paper is never where the ticks
        at its edges say. Blank rows and cleanly filled rows must not go to a person because of that."""
        d = sim.design(100, form_code=2, sets=4)
        template = spec.layout(100, 2, 4)
        for seed in (0, 1, 2):
            answers = [(i * 7 + seed) % 4 if (i * 5 + seed) % 3 == 0 else None for i in range(100)]
            sheet = sim.fill_sheet(d, "407215", answers, seed=seed, set_mark=seed % 4, fade=0.8, heavy=(0.7, 1.8))
            res = read.read_image(sim.shoot(sheet, seed=50 + seed, bulge=1.2), template)
            self.assertTrue(res["ok"], res)
            self.assertEqual((res["id"], res["set"]), ("407215", seed % 4))
            self.assertEqual(res["answers"], ["B" if a is None else a for a in answers])   # nothing flagged, nothing wrong
            self.assertGreater(res["quality"]["followed_mm"], 0.6)                          # the paper was followed

    def test_a_resting_pen_is_ignored_and_a_stroke_is_not(self):
        d = sim.design(60, form_code=3)
        answers = [i % 4 for i in range(60)]
        kinds = {4: "speck", 15: "speck", 26: "speck", 48: "speck", 9: "tick", 31: "tick", 20: "dot", 42: "dot",
                 37: "cross", 53: "cross", 58: "faint"}
        for fade, heavy in ((0.0, 1.0), (0.8, (0.7, 1.8))):
            sheet = sim.fill_sheet(d, "118822", answers, seed=4, kinds=kinds, fade=fade, heavy=heavy)
            res = read.read_image(sim.shoot(sheet, seed=7), spec.layout(60, 3))
            self.assertTrue(res["ok"], res)
            for q, kind in kinds.items():
                got = res["answers"][q - 1]
                if kind == "speck":         # where a pen rested for a moment: the row is blank
                    self.assertEqual(got, "B", (fade, q))
                elif kind == "dot":         # a deliberate dot is a mark: a person decides
                    self.assertEqual(got, "F", (fade, q))
                else:                       # a tick, a cross, a faint fill: flagged, or read as that very option
                    self.assertIn(got, ("F", answers[q - 1]), (fade, q, kind))
            self.assertEqual([a for i, a in enumerate(res["answers"]) if i + 1 not in kinds],
                             [a for i, a in enumerate(answers) if i + 1 not in kinds])

    def test_the_version_cells_are_found_on_a_bowed_top_edge(self):
        """No tick is near the version cells, and the top edge of a real sheet bows: on a real photo
        the start cell lay 1.2 mm from its place and good photos were refused."""
        d = sim.design(60, form_code=77)
        answers = [(i * 3) % 4 for i in range(60)]
        sheet = sim.fill_sheet(d, "123456", answers, seed=1)
        for dx, dy in ((0.0, 0.0), (-0.6, 1.2), (0.8, -1.5), (-0.9, 1.8)):
            res = read.read_image(sim.bowed_top(sheet, dx, dy), spec.layout(60, 77), canonical=True)
            self.assertTrue(res["ok"], (dx, dy, res))
            self.assertEqual((res["form_code"], res["id"], res["answers"]), (77, "123456", answers))
        # another version is still another version, and a sheet without the cells is refused
        self.assertEqual(read.read_image(sim.bowed_top(sheet, -0.6, 1.2), spec.layout(60, 78), canonical=True)["reason"],
                         "wrong_form")
        wiped = sim.bowed_top(sheet, 0.0, 0.0)
        wiped[80:160, 1150:1560] = 255
        self.assertEqual(read.read_image(wiped, spec.layout(60, 77), canonical=True)["reason"], "registration")

    def test_smaller_bubbles_keep_their_places_and_sheets_printed_before_still_read(self):
        new = spec.layout(100, 2, 4)
        self.assertEqual((new["answer_d"], new["answer_ds"]), (4.4, [4.4, 5.0]))
        answers = [(i * 3 + 1) % 4 if i % 4 else None for i in range(100)]
        want = ["B" if a is None else a for a in answers]
        with mock.patch.object(spec, "BUB_D", 5.0):                 # the sheet as it was printed until December 2026
            old = spec.layout(100, 2, 4)
            printed = sim.fill_sheet(sim.design(100, 2, sets=4), "306090", answers, seed=6, set_mark=3, fade=0.8,
                                     heavy=(0.7, 1.8))
        self.assertEqual(old["answers"], new["answers"])            # same centres: only the ring got smaller
        self.assertEqual(old["id"], new["id"])
        res = read.read_image(sim.shoot(printed, seed=12, bulge=1.0), new)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["quality"]["bubble_mm"], 5.0)          # measured with the size on the paper
        self.assertEqual((res["id"], res["set"], res["answers"]), ("306090", 3, want))
        fresh = sim.fill_sheet(sim.design(100, 2, sets=4), "306090", answers, seed=6, set_mark=3)
        res = read.read_image(sim.shoot(fresh, seed=12), new)
        self.assertEqual((res["quality"]["bubble_mm"], res["id"], res["set"], res["answers"]), (4.4, "306090", 3, want))

    def test_corner_squares_seen_at_an_angle_are_still_found(self):
        """A phone held at an angle shows each corner square as a leaning four-sided shape. It used to
        be taken for a round bubble, and the photo was refused although the whole sheet was in it."""
        d = sim.design(30, form_code=3)
        answers = [(i * 3) % 4 for i in range(30)]
        sheet = sim.fill_sheet(d, "123456", answers, seed=2)
        for seed in (6, 23, 35):
            res = read.read_image(sim.shoot(sheet, seed=seed, out_w=1080, out_h=1920), spec.layout(30, 3))
            self.assertTrue(res["ok"], (seed, res))
            self.assertEqual((res["id"], res["answers"]), ("123456", answers))

    def test_the_sheet_speaks_impersonally_in_clear_black_text(self):
        for design in (sim.design(100, 2, sets=4), sim.design(60, 5)):
            source = omr_render.sheet_source({**design, "logo": True})
            for word in ("করো", "করবে", "লেখো", "লিখবে", "এসআইডি"):      # no "you do this": "...করতে হবে", "...করা যাবে না"
                self.assertNotIn(word, source)
            self.assertIn("ভরাট করতে হবে", source)
            self.assertIn("স্টুডেন্ট আইডি", source)
            self.assertIn(omr_render.ID_NOTE, source)
            self.assertEqual(omr_render.SET_NOTE in source, design["sets"] > 1)
            self.assertIn('text(size: 7.6pt, fill: ink, weight: "semibold", label)', source)   # labels: black, not the light ink
        self.assertEqual(services.logo_path().name, "logo-black.png")                          # one solid black, nothing grey
        self.assertEqual(len(omr_render.OLD_INSTRUCTIONS), 5)
        self.assertTrue(all(new in omr_render.DEFAULT_INSTRUCTIONS + [omr_render.SET_INSTRUCTION]
                            for new in omr_render.OLD_INSTRUCTIONS.values()))

    def test_refuses_what_is_not_this_sheet(self):
        d = sim.design(30, form_code=3)
        photo = sim.shoot(sim.fill_sheet(d, "123456", [0] * 30), seed=4)
        self.assertEqual(read.read_image(photo, spec.layout(30, 9))["reason"], "wrong_form")
        self.assertIn(read.read_image(photo, spec.layout(100, 3))["reason"], ("registration", "wrong_form"))
        h, w = photo.shape[:2]
        self.assertFalse(read.read_image(photo[: h // 2], spec.layout(30, 3))["ok"])   # half the sheet
        blank = photo.copy()
        blank[:] = 200
        self.assertEqual(read.read_image(blank, spec.layout(30, 3))["reason"], "no_corners")


class ExamBase(WSTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.examiner = Admin.objects.create_user(email="examiner@ws.test", password="x-Strong-pass-123",
                                                 full_name="Lead Examiner", role=Role.EXAMINER)
        cls.helper = Admin.objects.create_user(email="helper@ws.test", password="x-Strong-pass-123",
                                               full_name="Helper Examiner", role=Role.EXAMINER)
        cls.outsider = Admin.objects.create_user(email="other@ws.test", password="x-Strong-pass-123",
                                                 full_name="Other Examiner", role=Role.EXAMINER)

    def setUp(self):
        super().setUp()
        self.scans = Path(tempfile.mkdtemp(prefix="ws-exam-test-"))
        self.addCleanup(shutil.rmtree, self.scans, True)
        override = override_settings(EXAMS={"KEY": "", "SCANS_DIR": self.scans, "READER_SUBPROCESS": False,
                                            "MAX_PHOTO_MB": 12})
        override.enable()
        self.addCleanup(override.disable)
        self.design = services.default_design(self.super)
        self.design.question_count = 10
        self.design.save()
        now = timezone.now()
        self.event = ExamEvent.objects.create(
            name="Padma regional round", region=self.dhaka, venue="Hall 1", starts_at=now - timedelta(hours=2),
            ends_at=now - timedelta(hours=1), design=self.design, question_count=10, created_by=self.super)
        ExamStaff.objects.create(event=self.event, admin=self.examiner, is_lead=True)
        ExamStaff.objects.create(event=self.event, admin=self.helper)
        self.students = [
            self.register(email=f"s{i}@gmail.com", student_name=name, phone=f"0171234567{i}")
            for i, name in enumerate(["Rahim Uddin", "Karima Khatun", "Jamal Hossain"])]
        self.client.force_login(self.super)
        r = self.client.post(self.url("candidates/"), {"op": "add", "ids": "\n".join(s["wikischolar_id"] for s in self.students)})
        self.assertEqual(r.status_code, 302)
        self.cands = list(Candidate.objects.filter(event=self.event).order_by("id_number"))

    def url(self, tail=""):
        return f"/dashboard/exams/{self.event.pk}/{tail}"

    def upload_paper(self, key=None, note=""):
        self.client.force_login(self.super)
        f = SimpleUploadedFile("q.xlsx", question_file(10, key), content_type=XLSX)
        return self.client.post(self.url("paper/"), {"file": f, "note": note})

    def photo(self, candidate, answers, seed=1, **kw):
        digits = f"{candidate.id_number:06d}" if isinstance(candidate, Candidate) else candidate
        data = sim.photo_bytes(services.design_dict(self.design), digits, answers, seed=seed, **kw)
        return SimpleUploadedFile("sheet.jpg", data, content_type="image/jpeg")

    def scan(self, candidate, answers, seed=1, **kw):
        return self.client.post(self.url("scan/upload/"), {"photo": self.photo(candidate, answers, seed, **kw)}).json()


class ExaminerRoleTests(ExamBase):
    def test_examiner_sees_only_the_exams_menu_and_lands_on_it(self):
        self.assertEqual(ROLE_PERMISSIONS["examiner"], {"exams.work"})
        self.client.force_login(self.examiner)
        r = self.client.get("/dashboard/")
        self.assertRedirects(r, "/dashboard/exams/")
        r = self.client.get("/dashboard/exams/")
        self.assertEqual([i.url_name for i in r.context["NAV"]], ["exams:events"])
        self.assertContains(r, "Padma regional round")
        for url in ("/dashboard/stats/", "/dashboard/students/", "/dashboard/schools/", "/dashboard/messages/",
                    "/dashboard/audit/", "/dashboard/admins/", "/dashboard/settings/email/",
                    "/dashboard/exams/new/", "/dashboard/exams/sheets-design/", "/dashboard/exams/questions-template.xlsx",
                    self.url("candidates/"), self.url("examiners/"), self.url("paper/"), self.url("paper/key/"),
                    self.url("paper/questions.pdf"), self.url("edit/")):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.get("/dashboard/account/password/").status_code, 200)

    def test_examiner_cannot_open_an_exam_they_are_not_assigned_to(self):
        self.client.force_login(self.outsider)
        self.assertNotContains(self.client.get("/dashboard/exams/"), "Padma regional round")
        for tail in ("", "attendance/", "scan/", "sheets/", "submit/", "results/", "register.pdf"):
            self.assertEqual(self.client.get(self.url(tail)).status_code, 404, tail)
        r = self.client.post(self.url("scan/upload/"), {"photo": self.photo(self.cands[0], [0] * 10)})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(Scan.objects.count(), 0)

    def test_other_roles_have_no_exam_access_and_keep_their_own_pages(self):
        organiser = Admin.objects.create_user(email="org@ws.test", password="x-Strong-pass-123", full_name="Org",
                                              role=Role.ORGANISER)
        for user in (self.admin, self.viewer, organiser):
            self.client.force_login(user)
            self.assertEqual(self.client.get("/dashboard/exams/").status_code, 403)
            self.assertEqual(self.client.get(self.url()).status_code, 403)
            r = self.client.get("/dashboard/")
            self.assertEqual(r.status_code, 200)
            self.assertNotIn("exams:events", [i.url_name for i in r.context["NAV"]])
        self.client.force_login(self.super)
        r = self.client.get("/dashboard/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("exams:events", [i.url_name for i in r.context["NAV"]])

    def test_super_admin_can_create_an_examiner_and_assign_them(self):
        self.client.force_login(self.super)
        self.assertContains(self.client.get("/dashboard/admins/"), "Examiner (assigned exams only)")
        self.client.post("/dashboard/admins/", {"full_name": "New Examiner", "email": "new@ws.test",
                                                "role": "examiner", "password": "x-Strong-pass-123"})
        new = Admin.objects.get(email="new@ws.test")
        self.assertEqual(new.role, "examiner")
        self.client.post(self.url("examiners/"), {"op": "add", "admin": new.pk})
        self.assertTrue(ExamStaff.objects.filter(event=self.event, admin=new, is_lead=False).exists())
        self.client.force_login(new)
        self.assertEqual(self.client.get(self.url()).status_code, 200)


class SetupTests(ExamBase):
    def test_candidates_are_copied_from_registration(self):
        c = self.cands[0]
        self.school.refresh_from_db()
        self.assertEqual((c.name, c.school_name, c.district_name, c.region_name, c.current_class),
                         ("Rahim Uddin", self.school.name, "Gazipur", "Dhaka", "8"))
        self.assertEqual(c.wikischolar_id, self.students[0]["wikischolar_id"])
        r = self.client.post(self.url("candidates/"), {"op": "add", "ids": f"{c.id_number}, WS-2027-999999 nonsense"},
                             follow=True)
        page = r.content.decode()
        self.assertIn("0 student(s) added. 1 were already on the list.", page)
        self.assertIn("WS-2027-999999: no registered student has this ID.", page)
        self.assertIn("“nonsense” is not a WikiScholar ID.", page)
        self.assertEqual(Candidate.objects.filter(event=self.event).count(), 3)

    def test_a_test_registration_cannot_be_put_on_an_exam(self):
        """Test registrations (the form's test mode) can be deleted for good, and an exam's list must
        never point at a student who can vanish: the exam sees neither their ID nor their contact."""
        from apps.registration import services as registration
        wsid = self.students[2]["wikischolar_id"]
        Candidate.objects.filter(event=self.event, wikischolar_id=wsid).delete()
        student = Student.all_objects.get(wikischolar_id=wsid)
        Student.all_objects.filter(pk=student.pk).update(is_test=True)
        r = self.client.post(self.url("candidates/"), {"op": "add", "ids": wsid}, follow=True)
        self.assertContains(r, f"{wsid}: no registered student has this ID.")
        self.assertEqual(Candidate.objects.filter(event=self.event).count(), 2)
        self.assertEqual(registration.students_by_wikischolar_id([wsid]), [])
        self.assertEqual(registration.student_ids_by_contact(phone=student.phone), [])
        self.assertEqual(registration.student_ids_by_contact(email=student.email), [])

    def test_paper_upload_encrypts_and_key_stays_locked_until_the_end(self):
        self.event.ends_at = timezone.now() + timedelta(hours=1)
        self.event.save()
        r = self.upload_paper()
        self.assertRedirects(r, self.url("paper/"))
        paper = Paper.objects.get(event=self.event)
        self.assertNotIn("প্রশ্ন", paper.questions_enc)
        self.assertEqual(crypto.unseal(paper.key_enc), KEY10)
        # the key: refused by the service and by the page, and never printed on the paper page
        with self.assertRaises(services.ExamError):
            services.answer_key(self.event)
        r = self.client.get(self.url("paper/key/"), follow=True)
        self.assertContains(r, "This opens when the exam ends")
        self.assertNotContains(self.client.get(self.url("paper/")), "Answer key and question statistics")
        # the question paper prints without the key
        r = self.client.get(self.url("paper/questions.pdf"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertTrue(AuditLog.objects.filter(action="exam.paper.downloaded").exists())
        # scanning is closed too
        self.client.force_login(self.examiner)
        r = self.client.post(self.url("scan/upload/"), {"photo": self.photo(self.cands[0], [0] * 10)})
        self.assertEqual(r.status_code, 409)
        self.assertIn("opens when the exam ends", r.json()["message"])
        self.assertEqual(Scan.objects.count(), 0)
        # after the end the key opens for a Super Admin
        self.event.ends_at = timezone.now() - timedelta(minutes=1)
        self.event.save()
        self.client.force_login(self.super)
        r = self.client.get(self.url("paper/key/"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([row["key"] for row in r.context["table"]], KEY10)
        self.assertTrue(AuditLog.objects.filter(action="exam.key.viewed").exists())

    def test_a_bad_question_file_is_refused_whole(self):
        f = SimpleUploadedFile("q.xlsx", question_file(7), content_type=XLSX)
        r = self.client.post(self.url("paper/"), {"file": f})
        self.assertContains(r, "7 questions, but this exam is set for 10")
        self.assertEqual(Paper.objects.count(), 0)
        r = self.client.post(self.url("paper/"), {"file": SimpleUploadedFile("q.xlsx", b"junk", content_type=XLSX)})
        self.assertContains(r, "not an Excel .xlsx file")

    def test_wrong_key_makes_a_stored_paper_unreadable_not_empty(self):
        self.upload_paper()
        paper = Paper.objects.get()
        with override_settings(EXAMS={"KEY": "another-key", "SCANS_DIR": self.scans, "READER_SUBPROCESS": False,
                                      "MAX_PHOTO_MB": 12}):
            with self.assertRaises(crypto.ExamKeyError):
                crypto.unseal(paper.key_enc)

    def test_answer_sheet_pdf_and_register(self):
        r = self.client.get(f"/dashboard/exams/sheets-design/{self.design.pk}/sheet.pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        r = self.client.get(self.url("register.pdf"))
        self.assertTrue(r.content.startswith(b"%PDF"))
        r = self.client.get(f"/dashboard/exams/sheets-design/{self.design.pk}/")
        self.assertContains(r, "Download print-ready PDF")

    def test_a_design_that_stored_the_old_wording_gets_the_new(self):
        reword = importlib.import_module("apps.exams.migrations.0006_impersonal_instructions")
        self.assertEqual(reword.REWORDED, omr_render.OLD_INSTRUCTIONS)
        old = list(omr_render.OLD_INSTRUCTIONS)
        own = "নিজের লেখা একটি নির্দেশনা, যা যেমন আছে তেমনই থাকবে।"
        self.design.instructions = "\n".join([old[0], own, old[3]])
        self.design.footer = "পরীক্ষা ২০২৭ · এই শিটের ফটোকপি ব্যবহার করবে না"
        self.design.save()
        reword.reword(django_apps, None)
        self.design.refresh_from_db()
        self.assertEqual(self.design.instructions.splitlines(),
                         [omr_render.DEFAULT_INSTRUCTIONS[0], own, omr_render.DEFAULT_INSTRUCTIONS[3]])
        self.assertEqual(self.design.footer, "পরীক্ষা ২০২৭ · এই শিটের ফটোকপি ব্যবহার করা যাবে না")
        self.assertIn("ব্যবহার করা যাবে না", services.design_dict(services.default_design(self.super))["footer"])

    def test_database_refuses_deleting_papers_and_changing_decisions(self):
        self.upload_paper()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Paper.objects.all().delete()
        sheet = Sheet.objects.create(event=self.event, status=Sheet.Status.NEEDS_ID, answers=[None] * 10)
        d = Decision.objects.create(event=self.event, sheet=sheet, kind="void", actor=self.super)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Decision.objects.filter(pk=d.pk).update(after="changed")
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("DELETE FROM exam_sheets WHERE id = %s", [sheet.pk])


class ScanToResultsTests(ExamBase):
    def setUp(self):
        super().setUp()
        self.upload_paper()
        self.client.force_login(self.examiner)

    def test_whole_flow_scan_decide_submit_download_finalise(self):
        a, b, c = self.cands
        # attendance
        for cand in (a, b):
            self.client.post(self.url("attendance/"), {"candidate": cand.pk, "mark": "present"})
        self.client.post(self.url("attendance/"), {"candidate": c.pk, "mark": "absent"})

        # 1. a clean sheet: all ten correct
        res = self.scan(a, KEY10, seed=1)
        self.assertEqual((res["state"], res["wikischolar_id"], res["answered"]), ("ok", a.wikischolar_id, 10))
        # the very same photo again (a network retry) changes nothing
        res = self.scan(a, KEY10, seed=1)
        self.assertEqual(res["message"], "This photo was already received.")
        self.assertEqual(Sheet.objects.count(), 1)
        # a second photo of the same sheet agrees
        res = self.scan(a, KEY10, seed=2)
        self.assertEqual(res["state"], "repeat")
        self.assertTrue(Sheet.objects.get().second_scan_ok)

        # 2. a sheet with a blank, a double mark and a faint mark the reader must not guess
        answers = [0, 1, 2, 3, None, (1, 2), 0, 3, 0, 1]   # q5 blank, q6 double, q7 wrong (key 2), q8 faint
        res = self.scan(b, answers, seed=3, kinds={8: "faint"})
        self.assertEqual((res["state"], res["doubts"]), ("needs_review", 1))
        sheet_b = Sheet.objects.get(candidate=b)
        self.assertEqual(sheet_b.doubts, [8])
        self.assertEqual(sheet_b.answers[:7], [0, 1, 2, 3, BLANK, MULTI, 0])

        # 3. a sheet whose ID is not on the list
        res = self.scan("000999", [0] * 10, seed=4)
        self.assertEqual(res["state"], "needs_id")
        stray = Sheet.objects.get(candidate=None)

        # cannot submit while sheets wait for a person
        r = self.client.post(self.url("submit/"), {"sheets_collected": "3"}, follow=True)
        self.assertContains(r, "still need a student chosen")
        self.assertTrue(ExamEvent.objects.get(pk=self.event.pk).is_open)

        # the sheet page shows the crops; the helper decides the doubtful mark
        self.client.force_login(self.helper)
        r = self.client.get(self.url(f"sheets/{sheet_b.pk}/"))
        self.assertContains(r, "Question 8")
        self.assertContains(r, "background-position")
        self.assertEqual(self.client.get(self.url(f"sheets/{sheet_b.pk}/image.jpg")).status_code, 200)
        # ...but may not touch a mark the reader was sure about
        r = self.client.post(self.url(f"sheets/{sheet_b.pk}/"), {"op": "answer", "question": "1", "value": "3"}, follow=True)
        self.assertContains(r, "Only a mark the reader was unsure about")
        self.client.post(self.url(f"sheets/{sheet_b.pk}/"), {"op": "answer", "question": "8", "value": "3"})
        sheet_b.refresh_from_db()
        self.assertEqual((sheet_b.status, sheet_b.answers[7], sheet_b.doubts), ("ok", 3, []))
        d = Decision.objects.get(sheet=sheet_b)
        self.assertEqual((d.kind, d.question, d.before, d.after, d.actor), ("answer", 8, "?", "D", self.helper))

        # the stray sheet is set aside with a reason
        r = self.client.post(self.url(f"sheets/{stray.pk}/"), {"op": "aside", "reason": ""}, follow=True)
        self.assertContains(r, "Write why this sheet is being set aside")
        self.client.post(self.url(f"sheets/{stray.pk}/"), {"op": "aside", "reason": "practice sheet"})
        stray.refresh_from_db()
        self.assertEqual(stray.status, "void")

        # only the lead submits; the count of paper sheets must match or be explained
        r = self.client.post(self.url("submit/"), {"sheets_collected": "2"}, follow=True)
        self.assertContains(r, "Only the lead examiner can submit")
        self.client.force_login(self.examiner)
        self.assertEqual(self.client.get(self.url("results/")).status_code, 403)   # nothing before submission
        r = self.client.post(self.url("submit/"), {"sheets_collected": "3"}, follow=True)
        self.assertContains(r, "3 sheets were collected but 2 are scanned")
        r = self.client.post(self.url("submit/"), {"sheets_collected": "3", "note": "one practice sheet set aside"})
        self.assertRedirects(r, self.url("results/"))

        # results: a has 10/10; b has 7 correct, q7 wrong, q6 double (counts as wrong), q5 blank
        ra, rb = Result.objects.get(candidate=a), Result.objects.get(candidate=b)
        self.assertEqual((ra.rank, ra.correct, ra.score), (1, 10, Decimal("10")))
        self.assertEqual((rb.rank, rb.correct, rb.wrong, rb.multi, rb.blank), (2, 7, 1, 1, 1))
        self.assertIn("marks decided by a person", rb.flags)
        r = self.client.get(self.url("results/"))
        self.assertContains(r, "Provisional")
        self.assertContains(r, "Rahim Uddin")
        self.assertNotContains(r, "Make the results final")

        # scanning is closed for examiners now
        r = self.client.post(self.url("scan/upload/"), {"photo": self.photo(c, KEY10, 9)})
        self.assertEqual(r.status_code, 409)

        # downloads: basic registration details, no contact details for an examiner
        r = self.client.get(self.url("results/download.csv") + "?contacts=1")
        text = r.content.decode("utf-8-sig")
        self.assertIn("Rank,WikiScholar ID,Name,Class,Section,Roll,SID,School,District,Region", text)
        self.assertIn(f"1,{a.wikischolar_id},Rahim Uddin,8,,12,,{a.school_name},Gazipur,Dhaka,10,0,0,10,Marked,", text)
        self.assertIn(f",{c.wikischolar_id},Jamal Hossain,8,,12,,{c.school_name},Gazipur,Dhaka,,,,,Absent,", text)
        self.assertIn("Absent", text)
        self.assertNotIn("0171234567", text)
        self.assertNotIn("@gmail.com", text)
        r = self.client.get(self.url("results/download.xlsx"))
        grid = xlsx.read_grid(r.content)
        self.assertEqual((grid[0]["B"], grid[1]["C"], grid[2]["C"]), ("WikiScholar ID", "Rahim Uddin", "Karima Khatun"))
        self.assertTrue(AuditLog.objects.filter(action="exam.results.exported").count() >= 2)

        # Super Admin: contacts on request, finalise, then nothing changes
        self.client.force_login(self.super)
        r = self.client.get(self.url("results/download.csv") + "?contacts=1")
        self.assertIn("01712345670", r.content.decode("utf-8-sig"))
        self.client.post(self.url("results/"), {"op": "final"})
        self.event.refresh_from_db()
        self.assertTrue(self.event.is_final)
        r = self.client.post(self.url(f"sheets/{sheet_b.pk}/"), {"op": "answer", "question": "1", "value": "3",
                                                                   "reason": "x"}, follow=True)
        self.assertContains(r, "The results are final")
        # reopen needs a reason and is audited
        self.client.post(self.url("results/"), {"op": "reopen", "reason": ""})
        self.assertTrue(ExamEvent.objects.get(pk=self.event.pk).is_final)
        self.client.post(self.url("results/"), {"op": "reopen", "reason": "key correction"})
        self.assertTrue(ExamEvent.objects.get(pk=self.event.pk).is_open)
        self.assertTrue(AuditLog.objects.filter(action="exam.reopened").exists())

    def test_wrong_id_is_corrected_by_a_person_and_flagged(self):
        a, b, _c = self.cands
        res = self.scan("0000?7", KEY10, seed=5)            # one ID column left empty
        self.assertEqual(res["state"], "needs_id")
        sheet = Sheet.objects.get()
        self.assertEqual(sheet.id_read, "0000?7")
        r = self.client.post(self.url(f"sheets/{sheet.pk}/"), {"op": "student", "wsid": "WS-2027-424242 · Nobody"}, follow=True)
        self.assertContains(r, "No student with that ID is on this exam")
        self.client.post(self.url(f"sheets/{sheet.pk}/"), {"op": "student", "wsid": f"{a.wikischolar_id} · {a.name}"})
        sheet.refresh_from_db()
        self.assertEqual((sheet.candidate, sheet.id_manual, sheet.status), (a, True, "ok"))
        # a second paper that claims the same ID cannot silently replace it
        res = self.scan(a, [3] * 10, seed=6)
        self.assertEqual(res["state"], "needs_id")
        self.assertIn("already has a sheet", res["message"])
        second = Sheet.objects.exclude(pk=sheet.pk).get()
        r = self.client.post(self.url(f"sheets/{second.pk}/"), {"op": "student", "wsid": a.wikischolar_id}, follow=True)
        self.assertContains(r, "already has sheet")
        self.client.post(self.url(f"sheets/{second.pk}/"), {"op": "student", "wsid": str(b.id_number)})
        self.client.post(self.url("submit/"), {"sheets_collected": "2"})
        self.assertIn("ID chosen by a person", Result.objects.get(candidate=a).flags)
        self.assertEqual(Decision.objects.filter(kind="id").count(), 2)

    def test_small_differences_between_two_photos_go_to_a_person(self):
        a = self.cands[0]
        self.scan(a, KEY10, seed=1)
        other = KEY10[:]
        other[2] = 0
        res = self.scan(a, other, seed=2)   # same ID, one mark reads differently: not silently accepted
        self.assertEqual(res["state"], "needs_review")
        sheet = Sheet.objects.get()
        self.assertEqual((sheet.doubts, sheet.answers[2]), ([3], None))
        self.assertEqual(Scan.objects.filter(status="conflict").count(), 1)

    def test_a_decision_button_saves_without_reloading_the_page(self):
        a = self.cands[0]
        self.scan(a, KEY10, seed=1)
        other = KEY10[:]
        other[2], other[6] = 0, 1
        self.scan(a, other, seed=2)          # two marks read differently in the second photo: two rows for a person
        sheet = Sheet.objects.get()
        self.assertEqual(sheet.doubts, [3, 7])
        here = self.url(f"sheets/{sheet.pk}/")
        self.assertContains(self.client.get(here), "exams/sheet.js")
        quiet = {"X-Requested-With": "fetch"}    # what sheet.js sends
        r = self.client.post(here, {"op": "answer", "question": "3", "value": "2", "then": "next"}, headers=quiet)
        got = r.json()
        self.assertEqual((r.status_code, got["ok"], got["question"], got["doubts"], got["status"]),
                         (200, True, 3, 1, "needs_review"))
        self.assertEqual(got["label"], services.LETTERS[self.design.labels][2])
        self.assertEqual((got["history"]["before"], got["history"]["after"], got["history"]["who"]),
                         ("?", "C", self.examiner.full_name))
        # a refusal comes back in words, and nothing is changed
        for data, words in (({"question": "1", "value": "3"}, "Only a mark the reader was unsure about"),
                            ({"question": "x", "value": "3"}, "not a possible answer"),
                            ({"question": "7", "value": "9"}, "not a possible answer")):
            r = self.client.post(here, {"op": "answer", **data}, headers=quiet)
            self.assertEqual(r.status_code, 400)
            self.assertIn(words, r.json()["message"])
        r = self.client.post(here, {"op": "answer", "question": "7", "value": "blank", "then": "next"}, headers=quiet)
        got = r.json()
        self.assertEqual((got["status"], got["status_label"], got["doubts"], got["open_items"]), ("ok", "Ready", 0, 0))
        self.assertIn(f"after={sheet.pk}", got["next"])
        sheet.refresh_from_db()
        self.assertEqual((sheet.status, sheet.answers[2], sheet.answers[6], sheet.doubts), ("ok", 2, BLANK, []))
        self.assertEqual(Decision.objects.filter(sheet=sheet, kind="answer").count(), 2)
        self.assertNotContains(self.client.get(here), "exams/sheet.js")      # nothing left to decide: no script
        # the same button without JavaScript is still an ordinary form post
        self.scan(self.cands[1], [0, 1, 2, 3, 0, 1, 2, 3, 0, 1], seed=3, kinds={8: "faint"})
        second = Sheet.objects.get(candidate=self.cands[1])
        r = self.client.post(self.url(f"sheets/{second.pk}/"), {"op": "answer", "question": "8", "value": "3", "then": "next"})
        self.assertEqual(r.status_code, 302)
        second.refresh_from_db()
        self.assertEqual((second.status, second.answers[7]), ("ok", 3))

    def test_reader_runs_in_its_own_process_and_refuses_rubbish(self):
        with override_settings(EXAMS={"KEY": "", "SCANS_DIR": self.scans, "READER_SUBPROCESS": True, "MAX_PHOTO_MB": 12}):
            res = self.scan(self.cands[1], KEY10, seed=7, turn=2)   # upside down
            self.assertEqual((res["state"], res["wikischolar_id"]), ("ok", self.cands[1].wikischolar_id))
            r = self.client.post(self.url("scan/upload/"), {"photo": SimpleUploadedFile("x.jpg", b"not a photo")})
            self.assertEqual((r.json()["state"], r.json()["reason"]), ("rejected", "decode"))   # the page reads the reason
        page = self.client.get(self.url("scan/"))
        for part in ("exams/corners.js", "exams/scan.js", 'id="overlay"', 'id="hint"', "Automatic: on",
                     'data-max-side="1600"', 'data-quality="0.80"', 'id="pending"'):
            self.assertContains(page, part)
        self.assertEqual(Scan.objects.filter(status="rejected").count(), 1)
        self.assertEqual(len(list((self.scans / f"event-{self.event.pk}").glob("*"))), 1)  # only the accepted image is kept

    def test_images_stay_inside_the_private_folder(self):
        self.scan(self.cands[0], KEY10, seed=1)
        sheet = Sheet.objects.get()
        Sheet.objects.filter(pk=sheet.pk).update(image="../../manage.py")
        self.assertEqual(self.client.get(self.url(f"sheets/{sheet.pk}/image.jpg")).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(self.url(f"sheets/{sheet.pk}/image.jpg")).status_code, 302)


class AttendanceTests(ExamBase):
    """Attendance is taken at the door of the hall: who came, with a guardian or not, and who
    pressed it and when. A student who forgot the ID is found by the guardian's phone or email."""

    def setUp(self):
        super().setUp()
        self.att = self.url("attendance/")
        self.client.force_login(self.helper)

    def send(self, **data):
        return self.client.post(self.att, data, headers={"x-requested-with": "fetch"})

    def test_marking_keeps_who_and_when_and_the_first_click_stands(self):
        a, b, _c = self.cands
        body = self.send(candidate=a.pk, mark="present").json()
        self.assertEqual([body[k] for k in ("ok", "candidates", "present", "absent", "unmarked", "guardians")],
                         [True, 3, 1, 0, 2, 0])
        a.refresh_from_db()
        first = a.marked_at
        self.assertEqual((a.is_present, a.marked_by), (True, self.helper))
        self.assertEqual(body["row"], {"id": a.pk, "mark": "present", "guardian": False, "who": "Helper Examiner",
                                       "when": f"{timezone.localtime(first):%H:%M}",
                                       "when_full": f"{timezone.localtime(first):%d/%m/%Y %H:%M}"})
        # a second person at the door presses Present for the same student: the first click stands
        self.client.force_login(self.examiner)
        self.assertEqual(self.send(candidate=a.pk, mark="present").json()["row"]["who"], "Helper Examiner")
        a.refresh_from_db()
        self.assertEqual((a.marked_by, a.marked_at), (self.helper, first))
        # absent, then the mark taken off again: every change is in the audit log with the person
        self.send(candidate=b.pk, mark="absent")
        self.assertEqual(self.send(candidate=b.pk, mark="clear").json()["row"],
                         {"id": b.pk, "mark": "", "guardian": False, "who": "", "when": "", "when_full": ""})
        self.assertIsNone(Candidate.objects.get(pk=b.pk).is_present)
        log = list(AuditLog.objects.filter(action="exam.attendance.marked").order_by("id").values_list("actor_label", "meta"))
        self.assertEqual(log, [
            ("helper@ws.test", {"student": a.wikischolar_id, "before": "", "after": "present"}),
            ("examiner@ws.test", {"student": b.wikischolar_id, "before": "", "after": "absent"}),
            ("examiner@ws.test", {"student": b.wikischolar_id, "before": "absent", "after": ""})])
        # anything else than present, absent or clear is refused, not read as "clear"
        self.assertEqual(self.send(candidate=a.pk, mark="maybe").status_code, 409)
        self.assertTrue(Candidate.objects.get(pk=a.pk).is_present)
        # the page shows the small count and, beside the student, the time and the person
        page = self.client.get(self.att)
        self.assertContains(page, f"{timezone.localtime(first):%H:%M} · Helper Examiner")
        self.assertContains(page, '<span data-k="present">1</span> <small>of <span data-k="candidates">3</span></small>')
        self.assertContains(page, "came with a guardian")
        # the same works without JavaScript
        r = self.client.post(self.att, {"candidate": b.pk, "mark": "present"})
        self.assertRedirects(r, self.att)
        self.assertEqual(Candidate.objects.get(pk=b.pk).marked_by, self.examiner)

    def test_a_guardian_is_noted_only_with_a_present_student(self):
        a, b, _c = self.cands
        r = self.send(candidate=a.pk, op="guardian", guardian="1")
        self.assertEqual(r.status_code, 409)
        self.assertIn("present first", r.json()["message"])
        self.assertContains(self.client.get(self.att), "With guardian</button>", count=3)
        self.send(candidate=a.pk, mark="present")
        body = self.send(candidate=a.pk, op="guardian", guardian="1").json()
        self.assertEqual((body["guardians"], body["row"]["guardian"], body["row"]["mark"]), (1, True, "present"))
        self.assertTrue(Candidate.objects.get(pk=a.pk).guardian_present)
        self.assertEqual(services.counts(self.event)["guardians"], 1)
        self.assertEqual(self.send(candidate=a.pk, op="guardian", guardian="0").json()["guardians"], 0)
        self.send(candidate=a.pk, op="guardian", guardian="1")
        # marked absent (or the mark taken off): the guardian goes with the student
        body = self.send(candidate=a.pk, mark="absent").json()
        self.assertEqual((body["guardians"], body["row"]["guardian"]), (0, False))
        self.assertFalse(Candidate.objects.get(pk=a.pk).guardian_present)
        # the database itself refuses a guardian without the student
        with self.assertRaises(DatabaseError), transaction.atomic():
            Candidate.objects.filter(pk=b.pk).update(guardian_present=True)
        log = list(AuditLog.objects.filter(action="exam.attendance.guardian").order_by("id").values_list("meta", flat=True))
        self.assertEqual([m["guardian"] for m in log], [True, False, True])

    def test_a_student_who_forgot_the_id_is_found_by_whole_phone_or_email(self):
        a, b, c = self.cands
        other = self.register(email="notinvited@gmail.com", phone="01812345678", student_name="Not Invited")
        self.assertTrue(other["wikischolar_id"])
        find = lambda q: self.send(op="find", q=q).json()["ids"]  # noqa: E731
        self.assertEqual(find("01712345671"), [b.pk])
        self.assertEqual(find("+880 1712-345672"), [c.pk])
        self.assertEqual(find("০১৭১২৩৪৫৬৭০"), [a.pk])
        self.assertEqual(find(" S1@Gmail.com "), [b.pk])
        # a whole number or address that nobody on this exam has: nothing, also for a student of another exam
        self.assertEqual(find("01999999999"), [])
        self.assertEqual(find("01812345678"), [])
        self.assertEqual(find("notinvited@gmail.com"), [])
        # part of a number or of an address is not looked up at all
        for part in ("0171234567", "1712345671", "s1@gmail", "@gmail.com", "Rahim", ""):
            self.assertIsNone(find(part), part)
        # the page never carries a phone number or an email address of a student
        page = self.client.get(self.att).content.decode()
        self.assertNotIn("0171234567", page)
        self.assertNotIn("gmail.com", page)
        self.assertIn("ID, name, phone or email", page)
        # without JavaScript the Find button narrows the list on the server (a POST: nothing goes in the URL)
        rows = lambda q: [r.pk for r in self.client.post(self.att, {"op": "find", "q": q}).context["rows"]]  # noqa: E731
        self.assertEqual(rows("01712345671"), [b.pk])
        self.assertEqual(rows("s2@gmail.com"), [c.pk])
        self.assertEqual(rows("rahim"), [a.pk])
        self.assertEqual(rows(a.wikischolar_id[-4:]), [a.pk])
        self.assertContains(self.client.post(self.att, {"op": "find", "q": "0171234567"}), "must be typed in full")
        self.assertEqual(Candidate.objects.filter(is_present__isnull=False).count(), 0)     # searching marks nobody

    def test_the_page_keeps_in_step_and_respects_who_may_mark(self):
        a, b, _c = self.cands
        services.mark_present(a, True, self.super)
        services.set_guardian(a, True, self.super)
        body = self.client.get(self.att, headers={"x-requested-with": "fetch"}).json()
        self.assertEqual((body["present"], body["guardians"], len(body["rows"])), (1, 1, 3))
        mine = next(r for r in body["rows"] if r["id"] == a.pk)
        self.assertEqual((mine["mark"], mine["guardian"], mine["who"]), ("present", True, self.super.full_name))
        # an examiner of another exam gets nothing and changes nothing
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.att, headers={"x-requested-with": "fetch"}).status_code, 404)
        self.assertEqual(self.send(candidate=b.pk, mark="present").status_code, 404)
        self.assertEqual(self.send(op="find", q="01712345671").status_code, 404)
        # once the results are final nothing is marked any more
        self.event.status = ExamEvent.Status.FINAL
        self.event.save()
        self.client.force_login(self.helper)
        r = self.send(candidate=b.pk, mark="present")
        self.assertEqual(r.status_code, 409)
        self.assertIn("final", r.json()["message"])
        self.assertNotContains(self.client.get(self.att), 'data-live="1"')
        self.assertIsNone(Candidate.objects.get(pk=b.pk).is_present)


class MarkingTests(ExamBase):
    def test_negative_marking_ties_and_remarking_with_a_corrected_key(self):
        self.event.marks_wrong = Decimal("0.25")
        self.event.save()
        self.upload_paper()
        a, b, c = self.cands
        for cand, answers in ((a, KEY10), (b, [0, 1, 2, 3, 0, 1, 2, 3, 1, BLANK]), (c, [0, 1, 2, 3, 0, 1, 2, 3, 3, BLANK])):
            Sheet.objects.create(event=self.event, candidate=cand, status="ok", answers=answers)
        services.compute_results(self.event)
        got = {r.candidate_id: (r.rank, r.score, r.is_tied) for r in Result.objects.all()}
        self.assertEqual(got, {a.pk: (1, Decimal("10.00"), False), b.pk: (2, Decimal("7.75"), True),
                               c.pk: (2, Decimal("7.75"), True)})
        # a corrected key is a new version (with a reason) and every sheet is marked again
        key2 = KEY10[:]
        key2[8] = 1
        r = self.upload_paper(key2)
        self.assertContains(r, "Write why the paper is being replaced")
        self.event.status = "submitted"
        self.event.save()
        self.upload_paper(key2, note="Question 9: the key was wrong")
        self.assertEqual(Paper.objects.count(), 2)
        got = {r.candidate_id: (r.rank, r.score) for r in Result.objects.all()}
        self.assertEqual(got, {b.pk: (1, Decimal("9.00")), a.pk: (2, Decimal("8.75")), c.pk: (3, Decimal("7.75"))})
        self.assertEqual({r.paper_version for r in Result.objects.all()}, {2})


class MessageTests(ExamBase):
    """Exam → Messages: email and SMS to the exam's students through the normal batches."""

    def send(self, **over):
        data = {"name": "Padma venue notice", "channel": "email", "subject": "{exam}: where and when",
                "body": "Dear {name} ({wikischolar_id}), come to {venue} on {date} at {time}.",
                "group": "all", "confirm_count": 3}
        data.update(over)
        return self.client.post(self.url("message/"), data)

    def test_email_to_everyone_is_a_normal_named_batch(self):
        mail.outbox.clear()
        r = self.send()
        batch = EmailBatch.objects.get()
        self.assertRedirects(r, f"/dashboard/messages/{batch.batch_code}/", fetch_redirect_response=False)
        self.assertEqual((batch.name, batch.recipient_count, batch.status), ("Padma venue notice", 3, "completed"))
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["s0@gmail.com", "s1@gmail.com", "s2@gmail.com"])
        first = next(m for m in mail.outbox if m.to == ["s0@gmail.com"])
        start = timezone.localtime(self.event.starts_at)
        self.assertEqual(first.subject, "Padma regional round: where and when")
        self.assertIn(f"Dear Rahim Uddin ({self.students[0]['wikischolar_id']}), come to Hall 1 on "
                      f"{start:%d/%m/%Y} at {start.strftime('%I:%M %p').lstrip('0')}.", first.body)
        # the batch page and the exam's own list both say where it came from
        page = self.client.get(f"/dashboard/messages/{batch.batch_code}/")
        self.assertContains(page, "Exam: Padma regional round: everyone on the list")
        self.assertContains(self.client.get(self.url("message/")), batch.batch_code)
        # ...and it is in the audit log, and "Message history" on Students finds the recipients
        self.assertTrue(AuditLog.objects.filter(action="exam.message.created").exists())
        r = self.client.get("/dashboard/students/", {"msg_batch": batch.batch_code})
        self.assertEqual(r.context["page"].paginator.count, 3)

    def test_groups_attendance_results_and_top(self):
        a, b, c = self.cands
        services.mark_present(a, True, self.super)
        services.mark_present(b, False, self.super)
        count = lambda **q: self.client.get(self.url("message/"), q).context["count"]  # noqa: E731
        self.assertEqual([count(group=g) for g in ("all", "present", "absent", "unmarked")], [3, 1, 1, 1])
        self.assertEqual((count(group="result"), count(group="top", top=1)), (0, 0))
        self.assertContains(self.client.get(self.url("message/"), {"group": "top"}), "There are no results yet")
        # results: a first, b and c tied second
        self.upload_paper()
        for cand, answers in ((a, KEY10), (b, KEY10[:9] + [BLANK]), (c, KEY10[:9] + [BLANK])):
            Sheet.objects.create(event=self.event, candidate=cand, status="ok", answers=answers)
        services.compute_results(self.event)
        self.assertEqual([count(group="result"), count(group="top", top=1), count(group="top", top=2)], [3, 1, 3])
        # SMS to the top one only, to the number from registration
        r = self.send(channel="sms", group="top", top=1, confirm_count=1, body="{name}, you are through. {exam}")
        batch = SmsBatch.objects.get()
        self.assertEqual(r.status_code, 302)
        log = NotificationLog.objects.get(sms_batch=batch)
        self.assertEqual((log.destination, log.student_id), ("01712345670", a.student_id))
        self.assertEqual(batch.body, "{name}, you are through. Padma regional round")
        self.assertEqual(batch.filter_snapshot["exam_group"], "top 1 by rank (ties included)")

    def test_opt_in_box_stale_count_and_archived_students(self):
        Student.objects.filter(email="s1@gmail.com").update(updates_opt_in=False)
        r = self.client.get(self.url("message/"), {"opted_in_only": "1"})
        self.assertEqual((r.context["count"], r.context["total_in_group"]), (2, 3))
        self.assertEqual(self.client.get(self.url("message/")).context["count"], 3)  # unticked by default
        # the count on screen no longer matches: nothing is sent
        mail.outbox.clear()
        r = self.send(confirm_count=2)
        self.assertContains(r, "The number of recipients changed to 3")
        self.assertEqual((EmailBatch.objects.count(), len(mail.outbox)), (0, 0))
        # an archived registration gets no message
        Student.objects.get(email="s2@gmail.com").soft_delete(self.super)
        self.assertEqual(self.client.get(self.url("message/")).context["count"], 2)

    def test_only_a_super_admin_can_message(self):
        for user, code in ((self.examiner, 403), (self.admin, 403), (self.viewer, 403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url("message/")).status_code, code, user.role)
            self.assertEqual(self.send().status_code, code)
        self.assertEqual(EmailBatch.objects.count(), 0)
        self.client.force_login(self.examiner)
        self.assertNotContains(self.client.get(self.url()), "message/")
        self.client.force_login(self.super)
        self.assertContains(self.client.get(self.url()), self.url("message/"))


class SetupOrderTests(ExamBase):
    """The committee's order: answer sheet (OMR) first, then the exam with its questions, then the rest."""

    def test_new_exam_from_a_sheet_goes_straight_to_the_questions(self):
        from apps.exams.models import SheetDesign
        sheet = SheetDesign.objects.create(name="Final sheet", form_code=services.next_form_code(), title="Final",
                                           question_count=40, created_by=self.super)
        self.assertContains(self.client.get(f"/dashboard/exams/sheets-design/{sheet.pk}/"),
                            f"/dashboard/exams/new/?design={sheet.pk}")
        form = self.client.get("/dashboard/exams/new/", {"design": sheet.pk}).context["form"]
        self.assertEqual((form.initial["design"], form.initial["question_count"]), (sheet, 40))
        r = self.client.post("/dashboard/exams/new/", {
            "name": "National final", "region": "", "venue": "Dhaka", "starts_at": "2027-05-08T10:00",
            "ends_at": "2027-05-08T11:00", "design": sheet.pk, "question_count": 40, "set_count": 1,
            "marks_correct": "1", "marks_wrong": "0", "paper_instructions": ""})
        exam = ExamEvent.objects.get(name="National final")
        self.assertRedirects(r, f"/dashboard/exams/{exam.pk}/paper/")
        # no students and no examiners yet: the questions can still be uploaded and printed
        r = self.client.post(f"/dashboard/exams/{exam.pk}/paper/", {"file": SimpleUploadedFile(
            "q.xlsx", question_file(40), content_type=XLSX), "note": ""}, follow=True)
        self.assertEqual(Paper.objects.filter(event=exam).count(), 1, r.content[:300])
        self.assertEqual(self.client.get(f"/dashboard/exams/{exam.pk}/paper/questions.pdf").status_code, 200)
        # the overview lists the steps in that order
        html = self.client.get(f"/dashboard/exams/{exam.pk}/").content.decode()
        order = [html.index(s) for s in ("Answer sheet (OMR)", "Upload the questions", "Add the students", "Assign the examiners")]
        self.assertEqual(order, sorted(order))

    def test_pdf_and_reader_keep_to_a_few_threads(self):
        """A shared host shows 40 CPU cores but allows few threads: Typst, numpy and OpenCV must not
        start one per core (found on the cPanel test site, 9 Dec 2026)."""
        import os

        import cv2

        from apps.exams.omr import read, render  # noqa: F401  (importing read sets the limits)
        render.sheet_pdf(sim.design())
        self.assertEqual(os.environ["RAYON_NUM_THREADS"], "2")
        self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "1")
        self.assertEqual(cv2.getNumThreads(), 1)


class SetExamTests(ExamBase):
    """Question sets: the same questions in another order on each set's paper, a set code on the
    answer sheet, and marking that never guesses which set a sheet is."""

    def setUp(self):
        super().setUp()
        fixed = mock.patch.object(sets, "make_orders", side_effect=lambda n, rng=None: [list(o) for o in ROT])
        fixed.start()
        self.addCleanup(fixed.stop)
        self.plain = self.design                                   # 10 questions, no set code
        self.design, made = services.fitting_design(self.super, 10, 4)
        self.assertTrue(made)
        self.assertEqual((self.design.question_count, self.design.set_count), (10, 4))
        self.event.design, self.event.set_count = self.design, 4
        self.event.save()
        self.upload_paper()
        self.paper = Paper.objects.get(event=self.event)
        self.client.force_login(self.examiner)

    def on_sheet(self, chosen, set_index):
        """Answers per uploaded question -> the marks of a student who holds that set's paper."""
        return [None if chosen[q] == BLANK else chosen[q] for q in ROT[set_index]]

    def edit_post(self, **change):
        when = lambda t: timezone.localtime(t).strftime("%Y-%m-%dT%H:%M")  # noqa: E731
        return {"name": self.event.name, "region": self.dhaka.pk, "venue": "Hall 1", "starts_at": when(self.event.starts_at),
                "ends_at": when(self.event.ends_at), "design": self.design.pk, "question_count": 10, "set_count": 4,
                "marks_correct": "1", "marks_wrong": "0", "paper_instructions": "", **change}

    def test_exam_form_offers_a_hundred_questions_and_sets(self):
        self.client.force_login(self.super)
        r = self.client.get("/dashboard/exams/new/")
        self.assertContains(r, "Make a fitting answer sheet for me")
        self.assertContains(r, "Number of sets")
        post = {"name": "National final", "region": "", "venue": "Dhaka", "starts_at": "2027-05-08T10:00",
                "ends_at": "2027-05-08T11:40", "design": "", "question_count": 100, "set_count": 4,
                "marks_correct": "1", "marks_wrong": "0", "paper_instructions": ""}
        r = self.client.post("/dashboard/exams/new/", post, follow=True)
        exam = ExamEvent.objects.get(name="National final")
        self.assertEqual((exam.question_count, exam.set_count, exam.design.question_count, exam.design.set_count),
                         (100, 4, 100, 4))
        self.assertContains(r, "A new answer sheet was made for this exam")
        self.assertTrue(AuditLog.objects.filter(action="exam.design.created", entity_id=str(exam.design.pk)).exists())
        r = self.client.get(f"/dashboard/exams/sheets-design/{exam.design.pk}/sheet.pdf")
        self.assertEqual(r.content[:4], b"%PDF")
        # the same numbers again use that sheet: nothing new is made
        count = SheetDesign.objects.count()
        r = self.client.post("/dashboard/exams/new/", {**post, "name": "Second final"}, follow=True)
        self.assertEqual(ExamEvent.objects.get(name="Second final").design, exam.design)
        self.assertEqual(SheetDesign.objects.count(), count)
        self.assertNotContains(r, "A new answer sheet was made")
        # a sheet chosen by hand must have room for the questions, and a set code for the sets
        r = self.client.post("/dashboard/exams/new/", {**post, "name": "X1", "design": self.plain.pk})
        self.assertContains(r, "has room for 10 questions")
        r = self.client.post("/dashboard/exams/new/", {**post, "name": "X2", "design": self.plain.pk, "question_count": 10})
        self.assertContains(r, "has no set code bubbles")
        r = self.client.post("/dashboard/exams/new/", {**post, "name": "X3", "question_count": 101})
        self.assertContains(r, "Between 5 and 100 questions")
        r = self.client.post("/dashboard/exams/new/", {**post, "name": "X4", "set_count": 5})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(ExamEvent.objects.filter(name__startswith="X").exists())
        # the sheet page offers the set code, and the list shows it
        self.assertContains(self.client.get("/dashboard/exams/sheets-design/new/"), "Set code with 4 bubbles")
        self.assertContains(self.client.get("/dashboard/exams/sheets-design/"), "4 sets")

    def test_every_set_has_its_own_paper_in_its_own_fixed_order(self):
        self.client.force_login(self.super)
        self.assertEqual(self.paper.orders, ROT)
        r = self.client.get(self.url("paper/"))
        for n in (1, 2, 3, 4):
            self.assertContains(r, self.url(f"paper/questions-set-{n}.pdf"))
        self.assertNotContains(r, self.url("paper/questions.pdf"))
        with mock.patch.object(services.render, "paper_pdf", return_value=b"%PDF-test") as made:
            for n, letter in ((1, "ক"), (2, "খ"), (3, "গ"), (4, "ঘ")):
                r = self.client.get(self.url(f"paper/questions-set-{n}.pdf"))
                self.assertEqual(r.status_code, 200)
                self.assertIn(f"questions-set-{'ABCD'[n - 1]}-v1.pdf", r["Content-Disposition"])
                data = made.call_args[0][0]
                self.assertEqual((data["set_label"], data["code"]), (f"সেট {letter}", "v1"))
                self.assertEqual([q["text"] for q in data["questions"]],
                                 [f"প্রশ্ন {q + 1}: সঠিক উত্তর কোনটি?" for q in ROT[n - 1]])
                first = ROT[n - 1][0]     # the options of a question keep their letters on every set
                self.assertEqual(data["questions"][0]["options"], [f"ক-{first}", f"খ-{first}", f"গ-{first}", f"ঘ-{first}"])
                self.assertIn(f"“{letter}”", data["instructions"][0])
        self.assertEqual(self.client.get(self.url("paper/questions-set-4.pdf")).content[:4], b"%PDF")
        self.assertEqual(AuditLog.objects.filter(action="exam.paper.downloaded").order_by("-id").first().meta["set"], 4)
        # the paper without a set, and a set this exam does not have, are refused
        for tail in ("paper/questions.pdf", "paper/questions-set-5.pdf", "paper/questions-set-0.pdf"):
            self.assertContains(self.client.get(self.url(tail), follow=True), "Choose one of this exam", msg_prefix=tail)
        # a corrected file is a new version with the very same order on every set
        key2 = KEY10[:]
        key2[0] = 3
        with mock.patch.object(sets, "make_orders", side_effect=AssertionError("the sets must not be shuffled again")):
            self.upload_paper(key2)
        self.assertEqual(Paper.objects.get(event=self.event, version=2).orders, ROT)
        log = AuditLog.objects.filter(action="exam.paper.uploaded").order_by("-id").first()
        self.assertEqual((log.meta["version"], log.meta["set_orders_kept"], log.meta["sets"]), (2, True, 4))
        # an examiner gets no question paper
        self.client.force_login(self.examiner)
        self.assertEqual(self.client.get(self.url("paper/questions-set-1.pdf")).status_code, 403)

    def test_each_sheet_is_marked_through_its_own_set(self):
        a, b, c = self.cands
        some = [0, 1, 2, 3, 0, 1, 2, 0, 1, BLANK]      # by uploaded question: 1-7 right, 8 and 9 wrong, 10 blank
        for cand, chosen, s, seed in ((a, KEY10, 0, 1), (b, KEY10, 3, 2), (c, some, 1, 3)):
            res = self.scan(cand, self.on_sheet(chosen, s), seed=seed, set_mark=s)
            self.assertEqual((res["state"], res["set"]), ("ok", "কখগঘ"[s]), res)
        # marked straight against the uploaded key, a perfect sheet of set ক would get nothing
        sheet_a = Sheet.objects.get(candidate=a)
        self.assertEqual((sheet_a.set_read, sheet_a.set_index, sheet_a.set_manual), ("0", 0, False))
        self.assertEqual(services.mark_sheet(sheet_a.answers, KEY10, self.event)[0], 0)
        self.client.post(self.url("submit/"), {"sheets_collected": "3"})
        got = {x.candidate_id: (x.correct, x.wrong, x.blank, x.set_index, x.rank) for x in Result.objects.all()}
        self.assertEqual(got, {a.pk: (10, 0, 0, 0, 1), b.pk: (10, 0, 0, 3, 1), c.pk: (7, 2, 1, 1, 3)})
        self.assertEqual({x.flags for x in Result.objects.all()}, {""})
        self.assertContains(self.client.get(self.url("results/")), "<th>Set</th>")
        headings, rows = services.result_rows(self.event)
        self.assertEqual(headings[headings.index("Region") + 1], "Set")
        self.assertEqual({row[1]: row[headings.index("Set")] for row in rows},
                         {a.wikischolar_id: "ক", b.wikischolar_id: "ঘ", c.wikischolar_id: "খ"})
        self.assertEqual(len(rows[0]), len(headings))
        # the key page counts every question in the uploaded order, whatever the set of the sheet
        self.client.force_login(self.super)
        r = self.client.get(self.url("paper/key/"))
        self.assertContains(r, "Key of each set")
        self.assertEqual(r.context["total"], 3)
        self.assertEqual([row["correct"] for row in r.context["table"]], [3, 3, 3, 3, 3, 3, 3, 2, 2, 2])
        # number 1 on the paper of set ক is uploaded question 2, whose answer is B (খ)
        self.assertEqual(r.context["set_rows"][0]["cells"][0], {"question": 2, "letter": "খ"})
        self.assertEqual(len(r.context["set_rows"][0]["cells"]), 4)
        # a corrected key marks every sheet again, each still through its own set
        key2 = KEY10[:]
        key2[9] = 3
        self.upload_paper(key2, note="Question 10: the key was wrong")
        got = {x.candidate_id: (x.correct, x.set_index, x.paper_version) for x in Result.objects.all()}
        self.assertEqual(got, {a.pk: (9, 0, 2), b.pk: (9, 3, 2), c.pk: (7, 1, 2)})

    def test_an_unclear_set_code_waits_for_a_person(self):
        a, b, _c = self.cands
        res = self.scan(a, self.on_sheet(KEY10, 2), seed=1)                      # no set bubble filled
        self.assertEqual((res["state"], res["set"]), ("needs_set", ""))
        self.assertIn("No set bubble is filled", res["message"])
        res = self.scan(b, self.on_sheet(KEY10, 1), seed=2, set_mark=(1, 3))     # two bubbles filled
        self.assertEqual(res["state"], "needs_set")
        sa, sb = Sheet.objects.get(candidate=a), Sheet.objects.get(candidate=b)
        self.assertEqual((sa.set_read, sa.set_index, sa.set_issue), ("B", None, "blank"))
        self.assertEqual((sb.set_read, sb.set_index, sb.set_issue), ("M", None, "several"))
        self.assertEqual(services.counts(self.event)["open_items"], 2)
        r = self.client.post(self.url("submit/"), {"sheets_collected": "2"}, follow=True)
        self.assertContains(r, "2 sheet(s) still need their set chosen")
        self.assertEqual(Result.objects.count(), 0)
        self.assertTrue(ExamEvent.objects.get(pk=self.event.pk).is_open)
        # the sheet page shows the set box and what the answers point to; the list says why it waits
        self.client.force_login(self.helper)
        r = self.client.get(self.url(f"sheets/{sa.pk}/"))
        self.assertContains(r, "Which set is this sheet?")
        self.assertContains(r, 'this looks like set <strong lang="bn">গ</strong>')
        self.assertContains(r, "The set code box of the sheet")
        self.assertContains(self.client.get(self.url("sheets/")), "Choose the set")
        r = self.client.get(self.url("sheets/next/"))
        self.assertRedirects(r, self.url(f"sheets/{sa.pk}/"))
        r = self.client.post(self.url(f"sheets/{sa.pk}/"), {"op": "set", "set": "7"}, follow=True)
        self.assertContains(r, "not one of this exam")
        self.client.post(self.url(f"sheets/{sa.pk}/"), {"op": "set", "set": "2"})
        sa.refresh_from_db()
        self.assertEqual((sa.status, sa.set_index, sa.set_manual, sa.set_issue), ("ok", 2, True, ""))
        d = Decision.objects.get(sheet=sa)
        self.assertEqual((d.kind, d.before, d.after, d.actor), ("set", "no bubble filled", "গ", self.helper))
        self.assertTrue(AuditLog.objects.filter(action="exam.sheet.set_chosen").exists())
        # an examiner cannot change a set that is settled; a Super Admin can, with a reason
        r = self.client.post(self.url(f"sheets/{sa.pk}/"), {"op": "set", "set": "0"}, follow=True)
        self.assertContains(r, "Only a set the reader could not settle")
        self.client.force_login(self.super)
        r = self.client.post(self.url(f"sheets/{sa.pk}/"), {"op": "set", "set": "0"}, follow=True)
        self.assertContains(r, "Write why the set is being changed")
        self.client.post(self.url(f"sheets/{sa.pk}/"), {"op": "set", "set": "0", "reason": "The paper handed in is ক"})
        sa.refresh_from_db()
        self.assertEqual((sa.status, sa.set_index), ("ok", 0))
        self.client.post(self.url(f"sheets/{sa.pk}/"), {"op": "set", "set": "2", "reason": "The paper handed in is গ"})
        self.client.post(self.url(f"sheets/{sb.pk}/"), {"op": "set", "set": "1"})
        self.assertEqual(Decision.objects.filter(kind="set").count(), 4)
        self.client.force_login(self.examiner)
        self.client.post(self.url("submit/"), {"sheets_collected": "2"})
        got = {x.candidate_id: (x.correct, x.set_index, x.flags) for x in Result.objects.all()}
        self.assertEqual(got, {a.pk: (10, 2, "set chosen by a person"), b.pk: (10, 1, "set chosen by a person")})

    def test_a_wrong_set_bubble_is_caught_before_marking(self):
        a, b, c = self.cands
        # the student held the paper of set খ and answered it perfectly, but filled the bubble of set ক
        res = self.scan(a, self.on_sheet(KEY10, 1), seed=1, set_mark=0)
        self.assertEqual(res["state"], "needs_set")
        self.assertIn("fit another set far better", res["message"])
        sa = Sheet.objects.get(candidate=a)
        self.assertEqual((sa.set_index, sa.set_issue, sa.set_manual), (0, "misfit", False))
        r = self.client.get(self.url(f"sheets/{sa.pk}/"))
        self.assertContains(r, 'this looks like set <strong lang="bn">খ</strong>')
        self.client.post(self.url(f"sheets/{sa.pk}/"), {"op": "set", "set": "1"})
        # another sheet is doubted the same way; the examiner checks the paper handed in and keeps the set as marked
        self.scan(b, self.on_sheet(KEY10, 2), seed=2, set_mark=3)
        sb = Sheet.objects.get(candidate=b)
        self.assertEqual((sb.status, sb.set_issue), ("needs_set", "misfit"))
        self.client.post(self.url(f"sheets/{sb.pk}/"), {"op": "set", "set": "3"})
        sb.refresh_from_db()
        self.assertEqual((sb.status, sb.set_index, sb.set_manual, sb.set_issue), ("ok", 3, True, ""))
        self.assertEqual(services.refresh_sheets(self.event), 0)     # a person decided: it is not asked again
        # a weak sheet that fits no other set clearly better is left alone
        res = self.scan(c, [0, 0, 1, 1, 2, 2, 3, 3, 0, None], seed=3, set_mark=2)
        self.assertEqual(res["state"], "ok")
        self.client.post(self.url("submit/"), {"sheets_collected": "3"})
        got = {x.candidate_id: (x.correct, x.set_index) for x in Result.objects.all()}
        self.assertEqual(got[a.pk], (10, 1))
        self.assertEqual(got[b.pk], (0, 3))
        self.assertEqual(got[c.pk][1], 2)

    def test_attendance_and_the_register_carry_no_set_code(self):
        a, _b, _c = self.cands
        att = self.url("attendance/")
        r = self.client.get(att)
        self.assertNotContains(r, "Set in the register")
        self.assertNotContains(r, 'name="given"')
        # the old way of typing a set in is gone: it changes nothing
        r = self.client.post(att, {"op": "set", "candidate": a.pk, "given": "1"}, headers={"x-requested-with": "fetch"})
        self.assertEqual(r.status_code, 409)
        self.assertFalse(AuditLog.objects.filter(action="exam.register.set").exists())
        self.assertFalse(hasattr(Candidate.objects.get(pk=a.pk), "set_given"))
        # a clear set bubble stands on its own; the sheet page points to the paper handed in, not to a register
        weak = [0, 0, 1, 1, 2, 2, 3, 3, 0, None]            # fits no set clearly: the answers cannot tell
        self.assertEqual(self.scan(a, weak, seed=1, set_mark=2)["state"], "ok")
        res = self.scan(_b, weak, seed=2)                    # no set bubble filled
        self.assertEqual(res["state"], "needs_set")
        page = self.client.get(self.url(f"sheets/{Sheet.objects.get(candidate=_b).pk}/"))
        self.assertContains(page, "check the question paper the student handed in")
        self.assertNotContains(page, "attendance register")

    def test_the_wrong_set_check_runs_when_the_paper_arrives_after_scanning(self):
        now = timezone.now()
        late = ExamEvent.objects.create(name="No paper yet", starts_at=now - timedelta(hours=2), ends_at=now - timedelta(hours=1),
                                        design=self.design, question_count=10, set_count=4, created_by=self.super)
        ExamStaff.objects.create(event=late, admin=self.examiner, is_lead=True)
        self.client.force_login(self.super)
        self.client.post(f"/dashboard/exams/{late.pk}/candidates/", {"op": "add", "ids": self.students[0]["wikischolar_id"]})
        cand = Candidate.objects.get(event=late)
        photo = self.photo(cand, self.on_sheet(KEY10, 1), seed=4, set_mark=0)   # paper of set খ, bubble of set ক
        res = self.client.post(f"/dashboard/exams/{late.pk}/scan/upload/", {"photo": photo}).json()
        self.assertEqual(res["state"], "ok")                 # nothing to compare with yet
        r = self.client.post(f"/dashboard/exams/{late.pk}/submit/", {"sheets_collected": "1"}, follow=True)
        self.assertContains(r, "No question paper")
        f = SimpleUploadedFile("q.xlsx", question_file(10), content_type=XLSX)
        self.client.post(f"/dashboard/exams/{late.pk}/paper/", {"file": f, "note": "The paper was uploaded late"})
        sheet = Sheet.objects.get(event=late)
        self.assertEqual((sheet.status, sheet.set_issue), ("needs_set", "misfit"))
        r = self.client.post(f"/dashboard/exams/{late.pk}/submit/", {"sheets_collected": "1"}, follow=True)
        self.assertContains(r, "1 sheet(s) still need their set chosen")

    def test_the_set_code_comes_through_the_reader_process(self):
        with override_settings(EXAMS={"KEY": "", "SCANS_DIR": self.scans, "READER_SUBPROCESS": True, "MAX_PHOTO_MB": 12}):
            res = self.scan(self.cands[0], self.on_sheet(KEY10, 2), seed=5, set_mark=2, turn=1)
        self.assertEqual((res["state"], res["set"], res["answered"]), ("ok", "গ", 10))
        self.assertEqual(Scan.objects.get().reading["set"], 2)

    def test_two_photos_that_disagree_about_the_set_go_to_a_person(self):
        a = self.cands[0]
        marks = self.on_sheet(KEY10, 1)
        self.assertEqual(self.scan(a, marks, seed=1, set_mark=1)["state"], "ok")
        self.assertEqual(self.scan(a, marks, seed=2, set_mark=1)["state"], "repeat")
        res = self.scan(a, marks, seed=3, set_mark=(1, 2))      # this photo shows two set bubbles
        self.assertEqual(res["state"], "needs_set")
        self.assertIn("the set code read differently", res["message"])
        sheet = Sheet.objects.get(candidate=a)
        self.assertEqual((sheet.set_index, sheet.set_issue), (None, "unclear"))
        self.assertEqual(Scan.objects.filter(status="conflict").count(), 1)
        self.assertEqual(Sheet.objects.count(), 1)

    def test_changing_the_number_of_sets_after_scanning(self):
        a, b, _c = self.cands
        self.scan(a, self.on_sheet(KEY10, 0), seed=1, set_mark=0)
        self.scan(b, self.on_sheet(KEY10, 3), seed=2, set_mark=3)
        self.client.force_login(self.super)
        r = self.client.post(self.url("edit/"), self.edit_post(set_count=1))   # sheets are read with sets: "no sets" is gone
        self.assertEqual(r.status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual(self.event.set_count, 4)
        self.assertRedirects(self.client.post(self.url("edit/"), self.edit_post(set_count=2)), self.url())
        sb = Sheet.objects.get(candidate=b)
        self.assertEqual((sb.status, sb.set_issue), ("needs_set", "unused"))     # ঘ is not one of two sets
        self.assertEqual(Sheet.objects.get(candidate=a).status, "ok")
        self.assertContains(self.client.get(self.url(f"sheets/{sb.pk}/")), "not one of this exam")
        self.client.post(self.url("edit/"), self.edit_post(set_count=4))
        sb.refresh_from_db()
        self.assertEqual((sb.status, sb.set_issue), ("ok", ""))
        # a sheet an exam uses must keep room for that exam's questions and sets
        self.design.locked_at = None
        self.design.save()
        form = DesignForm({"name": "x", "title": "t", "subtitle": "", "question_count": 8, "set_count": 2, "labels": "bn",
                           "ink": "rose", "instructions": "", "footer": ""}, instance=self.design)
        self.assertFalse(form.is_valid())
        self.assertEqual(set(form.errors), {"question_count", "set_count"})

    def test_an_exam_without_sets_ignores_a_set_code_on_the_sheet(self):
        self.event.set_count = 1       # the sheet still has its four set bubbles
        self.event.save()
        a, b, _c = self.cands
        self.assertEqual(self.scan(a, KEY10, seed=1)["state"], "ok")
        res = self.scan(b, KEY10, seed=2, set_mark=3)
        self.assertEqual((res["state"], res["set"]), ("ok", ""))
        self.assertIsNone(Sheet.objects.get(candidate=b).set_index)
        self.client.post(self.url("submit/"), {"sheets_collected": "2"})
        self.assertEqual({(x.correct, x.set_index) for x in Result.objects.all()}, {(10, None)})
        self.assertNotIn("Set", services.result_rows(self.event)[0])
        self.client.force_login(self.super)
        self.assertEqual(self.client.get(self.url("paper/questions.pdf")).content[:4], b"%PDF")
        self.assertContains(self.client.get(self.url("paper/questions-set-1.pdf"), follow=True), "without sets")
        self.assertNotContains(self.client.get(self.url("paper/key/")), "Key of each set")
        r = self.client.post(self.url(f"sheets/{Sheet.objects.get(candidate=a).pk}/"), {"op": "set", "set": "1", "reason": "x"},
                             follow=True)
        self.assertContains(r, "This exam has no sets")

    def test_results_are_not_made_final_while_a_sheet_waits_for_its_set(self):
        a, b, _c = self.cands
        self.scan(a, self.on_sheet(KEY10, 0), seed=1, set_mark=0)
        self.client.post(self.url("submit/"), {"sheets_collected": "1"})
        self.client.force_login(self.super)
        self.assertEqual(self.scan(b, self.on_sheet(KEY10, 1), seed=2)["state"], "needs_set")   # a late sheet, set not filled
        r = self.client.post(self.url("results/"), {"op": "final"}, follow=True)
        self.assertContains(r, "1 sheet(s) are waiting for a person")
        self.assertFalse(ExamEvent.objects.get(pk=self.event.pk).is_final)
        self.client.post(self.url(f"sheets/{Sheet.objects.get(candidate=b).pk}/"), {"op": "set", "set": "1"})
        self.client.post(self.url("results/"), {"op": "final"})
        self.assertTrue(ExamEvent.objects.get(pk=self.event.pk).is_final)
        self.assertEqual({x.candidate_id: x.correct for x in Result.objects.all()}, {a.pk: 10, b.pk: 10})

    def test_register_has_no_set_column_and_old_papers_get_their_orders(self):
        self.client.force_login(self.super)
        with mock.patch.object(services.render, "compile_typst", return_value=b"%PDF-x") as made:
            self.client.get(self.url("register.pdf"))
        self.assertNotIn("Set", made.call_args[0][0])
        self.assertIn("[*Signature*]", made.call_args[0][0])
        self.assertEqual(self.client.get(self.url("register.pdf")).content[:4], b"%PDF")
        self.assertContains(self.client.get(self.url()), "4 sets of the question paper")
        # a paper stored before sets existed gets its orders from the migration, shared by its versions
        self.upload_paper()
        Paper.objects.filter(event=self.event).update(orders=[])
        step = importlib.import_module("apps.exams.migrations.0003_sets").give_papers_their_orders
        step(django_apps, None)
        stored = list(Paper.objects.filter(event=self.event).values_list("orders", flat=True))
        self.assertEqual(len(stored), 2)
        self.assertTrue(sets.valid(stored[0], 10))
        self.assertEqual(stored[0], stored[1])
