import io
import json
import unittest
import urllib.error

from tests.board_fixture import Board
from videoflow.trello import timecode
from videoflow.trello.board import Trello, check_board
from videoflow.trello.cards import NEEDS_INPUT, OUT_OF_SCOPE, READY, WAITING, card_jobs, next_ready, source_ids, timecodes_in


class TimecodeTests(unittest.TestCase):
    def test_forms(self):
        """spec::001::AC-011"""
        self.assertEqual(timecode.parse("90").seconds, 90)
        self.assertEqual(timecode.parse("01:30.5").seconds, 90.5)
        t = timecode.parse("00:30:00")
        self.assertEqual((t.seconds, t.ambiguous), (1800, True))
        self.assertEqual(timecode.parse("00:30:00", "msf").seconds, 30)
        self.assertEqual(timecode.parse("00:00:02:12").seconds, 2.48)
        for bad in ("1:2:3:4:5", "00:61", "abc"):
            with self.assertRaises(ValueError):
                timecode.parse(bad)
        self.assertEqual(timecode.find("cut 10:05 to 11:30, deliver 16:9 too"), ["10:05", "11:30"])


class CardTests(unittest.TestCase):
    def setUp(self):
        self.b = Board()

    def test_statuses(self):
        """spec::001::AC-011"""
        b = self.b
        snap = b.snapshot(
            b.card(pos=2),
            b.card(name="Video Cut Down | X | waiting", placeholder_asset_id=None),
            b.card(name="Video Cut Down | X | no source", desc="- **Links to footage:**\n  https://drive.example/1234567"),
            b.card(name="Video Cut Down | X | bad cut", time_code_out="00:00:01"),
            b.card(name="Graphics | X | other type"),
            b.card(name="Video Cut Down | X | other lane", lane="need_footage"),
        )
        jobs = {j.title: j for j in card_jobs(snap, b.map)}
        self.assertEqual(jobs["Goal of the week"].status, READY)
        self.assertEqual(jobs["Goal of the week"].source_id, "654321")
        self.assertEqual((jobs["Goal of the week"].start, jobs["Goal of the week"].end), (2, 14))
        self.assertEqual(jobs["Goal of the week"].formats, ["horizontal", "vertical"])
        self.assertTrue(any("under the 30 s" in w for w in jobs["Goal of the week"].warnings))
        self.assertEqual(jobs["waiting"].status, WAITING)
        self.assertEqual(jobs["no source"].status, NEEDS_INPUT)
        self.assertIn("web link", jobs["no source"].reasons[0])
        self.assertEqual(jobs["bad cut"].status, NEEDS_INPUT)
        self.assertEqual(jobs["other type"].status, OUT_OF_SCOPE)
        self.assertEqual(jobs["other lane"].status, OUT_OF_SCOPE)
        self.assertEqual(next_ready(list(jobs.values())).title, "Goal of the week")
        self.assertIsNone(next_ready(list(jobs.values()), {jobs["Goal of the week"].card_id}))

    def test_description_fallbacks(self):
        """spec::001::AC-011"""
        self.assertEqual(source_ids("RE ID: **123456**\nhttps://x.example/987654\n00:10:00 note"), ["123456"])
        self.assertEqual(timecodes_in("Use 1:10 to 2:20")[:2], ("1:10", "2:20"))
        self.assertEqual(timecodes_in("Time Code In: 00:01:00\nTime code out 00:02:00")[:2], ("00:01:00", "00:02:00"))
        b = self.b
        snap = b.snapshot(b.card(time_code_in=None, time_code_out=None,
                                 desc="- **Instructions:**\n Time Code In: 00:00:03\n Time Code Out: 00:00:12\n"
                                      "- **Links to footage:**\n 654321"))
        j = card_jobs(snap, b.map)[0]
        self.assertEqual((j.start, j.end, j.status), (3, 12, READY))

    def test_board_check(self):
        """spec::001::AC-011"""
        b = self.b
        lists = b.lists()
        lists[0]["name"] = "Renamed"
        lists.pop()
        errors, warnings = check_board(b.snapshot(lists=lists), b.map)
        self.assertEqual(len(errors), 1)
        self.assertEqual(len(warnings), 1)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class ClientTests(unittest.TestCase):
    def test_header_auth_and_gated_comments(self):
        """spec::001::AC-011"""
        seen = []

        def opener(req, timeout):
            seen.append(req)
            return FakeResponse(json.dumps({"ok": True}).encode())

        t = Trello("KEY", "TOKEN", opener=opener)
        t.get("boards/abc", fields="name")
        self.assertNotIn("TOKEN", seen[0].full_url)
        self.assertIn('oauth_token="TOKEN"', seen[0].headers["Authorization"])
        with self.assertRaises(PermissionError):
            t.comment("card1", "hi")
        t2 = Trello("KEY", "TOKEN", writes_enabled=True, opener=opener)
        t2.comment("card1", "hi")
        self.assertEqual(seen[-1].get_method(), "POST")
        self.assertIn("cards/card1/actions/comments", seen[-1].full_url)

    def test_post_is_never_retried(self):
        """spec::001::AC-011"""
        calls = []

        def opener(req, timeout):
            calls.append(req)
            raise urllib.error.HTTPError(req.full_url, 503, "busy", {}, io.BytesIO(b""))

        t = Trello("K", "T", writes_enabled=True, opener=opener)
        with self.assertRaises(RuntimeError):
            t.comment("c", "x")
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
