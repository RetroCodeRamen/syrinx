from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from boot import Desktop, Journal
from journal_store import JournalStore, InvalidJournal


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = JournalStore(Path(temp.name) / 'case')
        self.desktop = Desktop('linux')
        self.items = {'linux': self.desktop}

    def test_first_boot_is_read_only(self):
        self.assertEqual(self.store.startup(self.items), (None, 'setup'))
        self.assertFalse(self.store.directory.exists())

    def test_reload_and_pending_recovery(self):
        self.store.save(Journal().focus(self.desktop))
        self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.store.startup(self.items), ('linux', 'launch'))
        fresh = JournalStore(self.store.directory)
        self.assertEqual(fresh.startup(self.items), (None, 'pending-launch'))
        fresh.save(fresh.load().confirmed(self.desktop))
        self.assertEqual(self.store.startup(self.items), ('linux', 'launch'))

    def test_corruption_preserved(self):
        self.store.directory.mkdir()
        for data in [b'{', b'null', b'\xff', b' '*65537,
                     b'{"version":2,"recent":[],"pending":null}',
                     b'{"version":1,"recent":["linux","linux"],"pending":null}',
                     b'{"version":1,"recent":[{}],"pending":null}',
                     b'{"version":1,"recent":[],"pending":"unknown"}']:
            with self.subTest(size=len(data)):
                self.store.path.write_bytes(data)
                self.assertEqual(self.store.startup(self.items), (None,'invalid-journal'))
                self.assertEqual(self.store.path.read_bytes(), data)

    def test_quarantine_skips_missing_or_repaired_history(self):
        self.assertIsNone(self.store.quarantine_invalid())
        self.assertFalse(self.store.directory.exists())
        state = Journal().focus(self.desktop)
        self.store.save(state)
        self.assertIsNone(self.store.quarantine_invalid())
        self.assertEqual(self.store.load(), state)
        self.assertEqual(list(self.store.directory.iterdir()), [self.store.path])

    def test_failed_quarantine_preserves_corrupt_history(self):
        self.store.directory.mkdir()
        self.store.path.write_bytes(b'{invalid')
        with patch.object(Path, 'rename', side_effect=OSError):
            with self.assertRaises(OSError):
                self.store.quarantine_invalid()
        self.assertEqual(self.store.path.read_bytes(), b'{invalid')
        self.assertEqual(list(self.store.directory.iterdir()), [self.store.path])

    def test_failed_replace_retains_previous_state(self):
        old = Journal().focus(self.desktop)
        self.store.save(old)
        with patch('journal_store.os.replace',side_effect=OSError):
            self.assertEqual(self.store.startup(self.items), (None,'storage-error'))
        self.assertEqual(self.store.load(), old)
        self.assertEqual(list(self.store.directory.iterdir()), [self.store.path])

    def test_manual_setup_does_not_mark_pending(self):
        self.store.save(Journal().focus(self.desktop))
        self.assertEqual(self.store.startup(self.items,force_setup=True), (None,'manual-setup'))
        self.assertIsNone(self.store.load().pending)

    def test_invalid_write_rejected(self):
        with self.assertRaises(InvalidJournal):
            self.store.save(Journal(('linux',), 'unrelated'))
        self.assertFalse(self.store.path.exists())
