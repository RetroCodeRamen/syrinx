import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from machines import Machines, private_state, STARTER


class InventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.db = Machines(self.directory)

    def test_private_writer_and_restart(self):
        with private_state(self.directory):
            self.assertFalse(self.db.path.exists())
            item = self.db.create("  Test  ", "B")
            self.assertEqual(self.db.path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(BlockingIOError), private_state(self.directory):
                self.fail("Second writer acquired lock")
        with private_state(self.directory):
            self.assertEqual(Machines(self.directory).items,
                             {STARTER.uid: STARTER, item.uid: item})
            self.assertEqual(item.name, "Test")

    def test_invalid_input_never_replaces_inventory(self):
        self.db.create("Lab", "A")
        before = self.db.path.read_bytes()
        for name in ("", "   ", "lab", "STARTER A", "a\nb", "x" * 33):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.db.create(name, "B")
        with self.assertRaises(ValueError):
            self.db.create("Test", "../image")
        with patch("journal_store.os.replace", side_effect=OSError), self.assertRaises(OSError):
            self.db.create("Test", "B")
        self.assertEqual(self.db.path.read_bytes(), before)
        self.assertEqual(self.db.items, Machines(self.directory).items)

    def test_untrusted_records_preserved(self):
        record = vars(self.db.create("Demo", "B"))
        for rows in ([record, record], [dict(record, uid="starter")],
                     [dict(record, template="/unexpected")], [dict(record, drive="image")]):
            raw = json.dumps({"version": 1, "machines": rows}).encode()
            self.db.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                Machines(self.directory)
            self.assertEqual(self.db.path.read_bytes(), raw)

    def test_unsafe_state_rejected(self):
        self.directory.chmod(0o755)
        with self.assertRaises(ValueError), private_state(self.directory):
            self.fail()
        self.directory.chmod(0o700)
        self.db.path.symlink_to("unrelated")
        with self.assertRaises(ValueError), private_state(self.directory):
            self.fail()

    def test_bad_media_disables_start(self):
        with patch("machines.TEMPLATES", {"A": (str(self.directory / "damaged.img"), "")}):
            self.assertFalse(self.db.offline()["starter"].ready)
            (self.directory / "damaged.img").write_bytes(b"wrong")
            self.assertFalse(self.db.offline()["starter"].ready)
