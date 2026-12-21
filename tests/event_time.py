"""The same input must give the same directory on hosts in different time zones."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from archive.event_time import event_hour, hour_at
from archive.origins import wrap

DOC = "alpha/documents/demo/notes.md"
SESSION = "alpha/sessions/codex/work/a.md"


class EventTime(unittest.TestCase):
    def test_beijing_boundaries(self):
        self.assertEqual(hour_at(0), "1970/01/01/08")
        self.assertEqual(hour_at(-8 * 3600 - 1), "1969/12/31/23")
        self.assertEqual(hour_at(16 * 3600), "1970/01/02/00")

    def test_document_precedence(self):
        note = {"kind": "note", "archived_at": "2026-12-30T15:59:59Z"}
        file = dict(note, kind="file", modified_at="2024-02-28T16:00:00+00:00")
        event = dict(file, event_at="2020-12-31T11:30:00-05:00")
        for origins, expected in (
            ([note], "2026/12/30/23"),
            ([file], "2024/02/29/00"),
            ([dict(file, event_at="invalid")], "2024/02/29/00"),
            ([file, event], "2021/01/01/00"),
            ([note, file], "2026/12/30/23"),
        ):
            with self.subTest(origins=origins):
                self.assertEqual(event_hour(DOC, wrap(b"contents", origins)), expected)

    def test_first_valid_turn_wins(self):
        data = (
            b'---\nsession_id: "demo"\ndate: "2026-05-11"\n---\n'
            b'## User [15:59]\n## Assistant [2026-05-11T22:00:00]\n'
            b'## User [2026-05-11T16:00:01.000+00:00]\n'
            b'## Assistant [2026-05-11T17:20:02Z]\n'
        )
        self.assertEqual(event_hour(SESSION, data), "2026/05/12/00")
        later = b'## User [2026-05-12T08:00:01Z]\n'
        self.assertEqual(event_hour(SESSION, data + later), "2026/05/12/00")
        self.assertEqual(event_hour(SESSION, later), "2026/05/12/16")

    def test_session_date_fallback(self):
        for value, expected in (
            ('"2026-05-11"', "2026/05/11/00"),
            ('"2026-05-11T19:00:00Z"', "2026/05/12/03"),
            ('"2026-05-11T19:00:00"', None),
            ('"2026-02-29"', None),
            ("bad", None),
        ):
            data = f'---\ndate: {value}\n---\n## User\n'.encode()
            self.assertEqual(event_hour(SESSION, data), expected)
        self.assertIsNone(event_hour(SESSION, b'# title\ndate: "2026-05-11"\n'))

    def test_ignore_invalid_or_unrelated_metadata(self):
        for invalid in (None, True, 17, "9999-12-31T23:59:59Z", "2025-02-29T12:00:00Z", "2026-05-11"):
            body = wrap(b"note", [{"event_at": invalid}])
            self.assertIsNone(event_hour(DOC, body))
        self.assertIsNone(event_hour(DOC, b"---\ntraceleaf: {\n---\n"))
        valid = wrap(b"note", [{"event_at": "2026-05-11T01:00:00Z"}])
        for path in ("@state/alpha/codex.json", "@lark/documents/d.md", "alpha/other/d.md", "x"):
            self.assertIsNone(event_hour(path, valid))


if __name__ == "__main__":
    unittest.main()
