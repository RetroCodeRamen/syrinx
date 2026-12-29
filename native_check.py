"""Run native Setup offscreen. All state and guests are disposable."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from boot import Journal
from journal_store import JournalStore
from machines import private_state


class SetupTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.store = JournalStore(self.folder)
        stack.enter_context(private_state(self.folder))

    def window(self, force=False):
        window = Setup(self.folder, force)
        self.addCleanup(window.close)
        window.show()
        app.processEvents()
        return window

    def test_first_boot_and_cancel(self):
        with patch.object(Console, "start"):
            w = self.window()
            self.assertEqual(w.count(), 1)
            self.assertFalse(self.store.path.exists())
            w.open_button.click()
            self.assertEqual(self.store.load().pending, "starter")
            w.close()
            second = self.window()
            self.assertIsNone(second.console)
            self.assertIn("interrupted", second.status.text())
            second.open_button.click()
            self.assertEqual(second.count(), 2)
            second.console.fail("Guest failure")
            self.assertTrue(second.form.isEnabled())
            self.assertEqual(self.store.load().pending, "starter")

    def test_no_fallback_or_unverified_launch(self):
        self.store.save(Journal(("missing", "starter")))
        with patch.object(Console, "start") as launch:
            w = self.window()
            self.assertIsNone(w.console)
            w.name.setText("starter A")
            w.create_button.click()
            self.assertEqual(w.saved.count(), 1)
            with patch("machines.media", side_effect=ValueError):
                w.open_button.click()
            launch.assert_not_called()
            self.assertIsNone(self.store.load().pending)

    def test_stale_frame_cannot_confirm_after_cancel(self):
        with patch.object(Console, "start"):
            w = self.window()
            w.open_button.click()
            old = w.console
            w.stop_button.click()
            w.open_button.click()
            old.ready.emit()
            self.assertIsNotNone(w.controller.active)
            self.assertEqual(self.store.load().pending, "starter")
            self.assertIsNot(old, w.console)

    def test_live_restart(self):
        if not live:
            self.skipTest("Requires --live")
        w = self.window()
        w.open_button.click()
        self.check_guest(w, "A")
        w.setCurrentIndex(0)
        w.stop_button.click()
        self.assertEqual(self.store.load(), Journal())
        self.assertIsNone(w.console)
        w.name.setText("Second")
        w.template.setCurrentIndex(1)
        w.create_button.click()
        self.check_guest(w, "B")
        uid = w.console.machine.uid
        w.close()
        self.assertEqual(self.store.load(), Journal((uid,)))
        manual = self.window(True)
        self.assertIsNone(manual.console)
        self.assertEqual(manual.saved.count(), 2)
        manual.close()
        restored = self.window()
        self.check_guest(restored, "B")
        self.assertEqual(restored.console.machine.uid, uid)
        self.assertEqual(restored.currentWidget(), restored.console)
        guest = restored.console
        restored.close()
        self.assertFalse(guest.folder.exists())
        self.assertEqual(guest.proc.state(), guest.proc.NotRunning)

    def check_guest(self, w, label):
        console = w.console
        self.assertIsNotNone(console, w.status.text())
        self.assertEqual(self.store.load().pending, console.machine.uid)
        deadline = time.monotonic() + 12
        while w.console and not console.connected and time.monotonic() < deadline:
            QtTest.QTest.qWait(30)
        self.assertIs(w.console, console, w.status.text())
        self.assertTrue(console.connected, w.status.text())
        self.assertIn("GUEST " + label, console.toPlainText())
        self.assertIsNone(self.store.load().pending)
        self.assertTrue(console.hasFocus())
        QtTest.QTest.keyClicks(console, "z")
        for _ in range(40):
            QtTest.QTest.qWait(50)
            if console.toPlainText().rstrip().endswith("z"):
                break
        self.assertTrue(console.toPlainText().rstrip().endswith("z"))
        print("PASS offscreen native Setup, KVM banner and QMP echo", label, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    live = parser.parse_args().live
    if live and os.geteuid() == 0:
        sys.exit("Run as a normal user")
    with tempfile.TemporaryDirectory() as root:
        os.environ.update(HOME=root, XDG_RUNTIME_DIR=root, QT_QPA_PLATFORM="offscreen",
                          XDG_CONFIG_HOME=root, XDG_CACHE_HOME=root)
        from PyQt5 import QtTest, QtWidgets
        from native_setup import Setup, Console
        app = QtWidgets.QApplication([sys.argv[0]])
        app.setQuitOnLastWindowClosed(False)
        result = unittest.main(argv=[sys.argv[0]], verbosity=2, exit=False)
        sys.exit(not result.result.wasSuccessful())
