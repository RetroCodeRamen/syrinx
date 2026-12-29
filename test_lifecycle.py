"""Controller tests use disposable state and no system VM connections."""
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from boot import Desktop, Journal
from journal_store import JournalStore
from lifecycle import Lifecycle


A = Desktop("a")
B = Desktop("b")
NAS = Desktop("nas", kind="service")
OFF = replace(A, state="off")


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = JournalStore(Path(tmp.name))
        self.now = 100
        self.controller = Lifecycle(self.store, clock=lambda: self.now, timeout=5)

    def test_explicit_choice_and_snapshot(self):
        c = self.controller
        self.assertIsNone(c.startup({}))
        self.assertFalse(c.focus(NAS))
        self.assertIsNone(c.select("nas", {"nas": NAS}))
        attempt = c.select("a", {"a": OFF})
        self.assertEqual(attempt.action, "launch")
        self.assertEqual(self.store.load().pending, "a")
        self.assertIsNone(c.select("b", {"b": B}))
        self.assertFalse(c.confirm(attempt, OFF, console_ready=True))
        self.assertFalse(c.confirm(attempt, A, console_ready=False))
        self.assertFalse(c.confirm(attempt, B, console_ready=True))
        self.assertFalse(c.confirm(attempt, replace(A, kind="service"), console_ready=True))
        self.assertTrue(c.confirm(attempt, A, console_ready=True))
        self.assertTrue(c.focus(B))
        self.assertFalse(c.focus(NAS))
        self.assertEqual(self.store.load().recent, ("b", "a"))
        self.assertTrue(c.before_shutdown({"a": A, "b": replace(B, state="paused"), "nas": NAS}))
        self.assertEqual(self.store.load(), Journal(("a",)))
        self.assertEqual(Lifecycle(self.store).startup({"a": OFF}).uuid, "a")

    def test_focus_failure_after_confirmation_returns_to_setup(self):
        c = self.controller
        attempt = c.select("a", {"a": OFF})
        self.assertTrue(c.confirm(attempt, A, console_ready=True))
        for method in ("load", "save"):
            with self.subTest(method=method), patch.object(self.store, method, side_effect=OSError):
                self.assertFalse(c.focus(B))
                self.assertEqual(c.reason, "storage-error")
                self.assertIsNone(c.active)
            self.assertEqual(self.store.load(), Journal(("a",)))
        self.store.path.write_bytes(b"{broken")
        self.assertFalse(c.focus(B))
        self.assertEqual(c.reason, "invalid-journal")
        self.assertEqual(self.store.path.read_bytes(), b"{broken")
        self.assertFalse(c.focus(A))

    def test_timeout_and_same_id_retry(self):
        c = self.controller
        self.store.save(Journal(("a",)))
        first = c.startup({"a": OFF})
        self.assertIsNone(c.startup({"a": OFF}))
        self.now = first.deadline
        self.assertFalse(c.confirm(first, A, console_ready=True))
        self.assertEqual(c.reason, "timeout")
        self.assertFalse(c.focus(B))
        self.assertFalse(c.before_shutdown({}))
        self.assertEqual(self.store.load().pending, "a")
        retry = c.select("a", {"a": A})
        self.assertEqual(retry.action, "reconnect")
        c.failed(first)
        self.assertFalse(c.confirm(first, A, console_ready=True))
        self.assertIs(c.active, retry)
        self.assertTrue(c.confirm(retry, A, console_ready=True))
        self.assertEqual(self.store.load(), Journal(("a",)))

    def test_deadline_without_events(self):
        c = self.controller
        c.select("a", {"a": OFF})
        self.assertFalse(c.tick())
        self.now += 6
        self.assertTrue(c.tick())
        self.assertFalse(c.tick())
        self.assertEqual(c.reason, "timeout")
        self.assertIsNone(c.startup({"a": OFF}))

    def test_missing_or_unsafe_target_never_falls_back_to_b(self):
        self.store.save(Journal(("a", "b")))
        for item in [None, B, replace(A, ready=False), replace(A, kind="service"),
                     replace(A, state="paused"), replace(A, state="starting")]:
            items = {"b": B}
            if item is not None:
                items["a"] = item
            c = Lifecycle(self.store)
            self.assertIsNone(c.startup(items))
            self.assertIsNone(c.select("a", items))
            self.assertEqual(self.store.load(), Journal(("a", "b")))

    def test_storage_error_prevents_launch_or_confirmation(self):
        c = self.controller
        with patch.object(self.store, "save", side_effect=OSError):
            self.assertIsNone(c.select("a", {"a": OFF}))
            self.assertEqual(c.reason, "storage-error")
        attempt = c.select("a", {"a": OFF})
        with patch.object(self.store, "save", side_effect=OSError):
            self.assertFalse(c.confirm(attempt, A, console_ready=True))
        self.assertEqual(c.reason, "storage-error")
        self.assertEqual(self.store.load().pending, "a")

    def test_corrupt_journal_is_preserved(self):
        self.store.path.write_bytes(b"{")
        self.assertIsNone(self.controller.startup({"a": A}))
        self.assertEqual(self.controller.reason, "invalid-journal")
        self.assertIsNone(self.controller.select("a", {"a": A}))
        self.assertEqual(self.store.path.read_bytes(), b"{")

    def test_restart_after_crash_retry_and_clean_shutdown(self):
        def process(code):
            prefix = """
import sys
from lifecycle import Lifecycle
from journal_store import JournalStore
from boot import Desktop
c = Lifecycle(JournalStore(sys.argv[1]))
vm = Desktop('work')
off = {'work': Desktop('work', state='off')}
"""
            return subprocess.check_output(
                [sys.executable, "-B", "-c", prefix + code, str(self.store.directory)],
                cwd=Path(__file__).resolve().parent, text=True, timeout=10).strip()

        self.assertEqual(process("print(c.select('work', off).action)"), "launch")
        self.assertEqual(process("c.startup(off); print(c.reason)"), "pending-launch")
        self.assertEqual(process("""
request = c.select('work', {'work': vm})
print(request.action, c.confirm(request, vm, console_ready=True),
      c.before_shutdown({'work': vm}))
"""), "reconnect True True")
        self.assertEqual(process("print(c.startup(off).action)"), "launch")

    def test_failure_requires_manual_choice(self):
        c = self.controller
        attempt = c.select("a", {"a": OFF})
        c.failed(attempt)
        self.assertEqual(c.reason, "launch-failed")
        self.assertFalse(c.confirm(attempt, A, console_ready=True))
        self.assertIsNone(Lifecycle(self.store).startup({"a": A}))
        retry = c.select("b", {"b": B})
        self.assertTrue(c.confirm(retry, B, console_ready=True))
        self.assertTrue(c.before_shutdown({}))
        self.assertEqual(self.store.load(), Journal())
