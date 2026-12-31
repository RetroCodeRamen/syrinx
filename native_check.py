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
            self.assertTrue(second.open_button.isEnabled())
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

    def test_switch_while_second_guest_starts(self):
        with patch.object(Console, "start"):
            w = self.window()
            w.open_button.click()
            first = w.console
            first.connected = True
            first.ready.emit()
            w.setCurrentIndex(0)
            w.name.setText("Second")
            w.create_button.click()
            second = w.console
            self.assertEqual(w.count(), 3)
            w.setCurrentWidget(first)
            self.assertEqual(self.store.load().pending, second.machine.uid)
            second.connected = True
            second.ready.emit()
            self.assertIs(w.console, first)
            self.assertTrue(first.hasFocus())
            self.assertEqual(self.store.load().recent[0], first.machine.uid)
            self.assertFalse(w.create_button.isEnabled())
            w.setCurrentIndex(0)
            w.name.setText("Over capacity")
            w.create_button.click()
            self.assertEqual(w.saved.count(), 2)
            w.saved.setCurrentIndex(1)
            w.open_button.click()
            self.assertIs(w.console, second)
            self.assertEqual(w.count(), 3)
            second.fail("Lost guest")
            self.assertIn(first.machine.uid, w.consoles)
            self.assertNotIn(second.machine.uid, w.consoles)
            self.assertTrue(w.create_button.isEnabled())

    def test_pending_guard_survives_background_failure(self):
        with patch.object(Console, "start"):
            w = self.window()
            w.open_button.click()
            first = w.console
            first.connected = True
            first.ready.emit()
            w.setCurrentIndex(0)
            w.name.setText("Second")
            w.create_button.click()
            second = w.console
            first.fail("Background exit")
            self.assertIs(w.console, second)
            self.assertEqual(w.controller.active.uuid, second.machine.uid)
            self.assertEqual(self.store.load().pending, second.machine.uid)
            second.fail("Boot interrupted")
            self.assertIsNone(w.controller.active)
            self.assertEqual(self.store.load().pending, second.machine.uid)
            self.assertEqual(w.count(), 1)

    def test_frame_decoder_requires_complete_bounded_rgb(self):
        from native_setup import decode_frame
        data = b"P6\n2 1\n255\n" + bytes([255, 0, 0, 0, 255, 0])
        image = decode_frame(data)
        self.assertEqual(image.size(), QtCore.QSize(2, 1))
        self.assertEqual(image.pixelColor(0, 0).name(), "#ff0000")
        self.assertEqual(image.pixelColor(1, 0).name(), "#00ff00")
        for bad in (data[:-1], data + b"x", b"", data.replace(b"P6", b"P3"),
                    data.replace(b"255", b"128"), data.replace(b"2 1", b"0 1"),
                    data.replace(b"2 1", b"20000 1")):
            with self.subTest(header=bad[:16]), self.assertRaises(ValueError):
                decode_frame(bad)

    def test_live_video_and_shift_escape(self):
        if not live:
            self.skipTest("Requires --live")
        w = self.window()
        w.open_button.click()
        self.check_guest(w, "A")
        a = w.console

        def escape():
            target = app.focusWidget()
            QtTest.QTest.keyPress(target, Qt.Key_Shift)
            app.sendEvent(target, QtGui.QKeyEvent(
                QtCore.QEvent.KeyPress, Qt.Key_F7, Qt.ShiftModifier))
            self.assertEqual(w.currentIndex(), 0)
            QtTest.QTest.keyRelease(app.focusWidget(), Qt.Key_F7)
            QtTest.QTest.keyRelease(app.focusWidget(), Qt.Key_Shift)

        escape()
        w.name.setText("Video")
        w.template.setCurrentIndex(1)
        w.create_button.click()
        self.check_guest(w, "B")
        b = w.console
        self.assertEqual(a.video.size(), QtCore.QSize(720, 400))
        self.assertEqual(b.video.size(), a.video.size())
        # Idle guests still answer health polls without redumping their VGA output.
        keys = [g.video.cacheKey() for g in (a, b)]
        before = (a.frames, b.frames)
        self.wait_until(lambda: a.frames > before[0] and b.frames > before[1], w)
        self.assertEqual([g.video.cacheKey() for g in (a, b)], keys)
        # The two VGA headings differ even though both received the same key.
        self.assertNotEqual(a.video.copy(0, 16, 720, 16), b.video.copy(0, 16, 720, 16))
        for key, guest in [(Qt.Key_F8, a), (Qt.Key_F9, b)]:
            escape()
            QtTest.QTest.keyClick(app.focusWidget(), key)
            self.assertIs(app.focusWidget(), guest)
            previous = guest.video.copy()
            QtTest.QTest.keyClicks(guest, "m")
            self.wait_until(lambda: guest.toPlainText().rstrip().endswith("zm"), w)
            self.assertNotEqual(guest.video, previous)
            # Offscreen Qt must actually paint the selected guest, including
            # letterboxing when the window is wider than the VGA screen.
            w.resize(980, 500)
            app.processEvents()
            shot = guest.grab().toImage()
            expected = guest.video.scaled(shot.size(), Qt.KeepAspectRatio)
            x = (shot.width() - expected.width()) // 2
            y = (shot.height() - expected.height()) // 2
            self.assertGreater(x, 0)
            self.assertEqual(shot.pixelColor(0, shot.height() // 2).name(), "#000000")
            self.assertEqual(shot.copy(x, y, expected.width(), expected.height())
                             .convertToFormat(QtGui.QImage.Format_RGB32),
                             expected.convertToFormat(QtGui.QImage.Format_RGB32))
        print("PASS distinct VGA pixels, scaled Qt paint and Shift+F7 on A and B")

    def test_graphics_needs_verified_boot_and_complete_changed_pixels(self):
        with patch.object(Console, "start"):
            w = self.window()
            w.open_button.click()
            guest = w.console
            mode = guest.folder / "mode.bin"
            pixels = guest.folder / "pixels.bin"
            with patch.object(guest, "send") as send:
                mode.write_bytes(b"")
                with self.assertRaises(ValueError):
                    guest.sample_display()
                mode.write_bytes(b"\x13")
                guest.sample_display()
                send.assert_not_called()
                self.assertEqual(self.store.load().pending, "starter")
                self.assertFalse(guest.connected)
                guest.verified = guest.connected = True
                guest.graphics = bytes(64000)
                pixels.write_bytes(bytes(63999))
                with self.assertRaises(ValueError):
                    guest.render_graphics()
                pixels.write_bytes(guest.graphics)
                guest.render_graphics()
                send.assert_not_called()
                pixels.write_bytes(bytes(63999) + b"\x01")
                guest.render_graphics()
                send.assert_called_once_with("screendump", filename="video.ppm")
                self.assertEqual(guest.graphics[-1], 0)

    def test_live_graphics_only_refresh(self):
        if not live:
            self.skipTest("Requires --live")
        w = self.window()
        w.open_button.click()
        self.check_guest(w, "A")
        guest = w.console
        pid = guest.proc.processId()
        original = guest.cells

        def bands():
            image = guest.video
            x = image.width() // 2
            return tuple(image.pixelColor(x, y).getRgb()[:3]
                         for y in (image.height() // 4, 3 * image.height() // 4))

        def text_memory(name):
            # Independent QMP sample of B800, outside the normal display loop.
            path = guest.folder / name
            guest.send("pmemsave", reply="probe", val=0xb8000, size=4000, filename=name)
            self.wait_until(lambda: path.exists() and path.stat().st_size == 4000, w)
            return path.read_bytes()

        QtTest.QTest.keyClick(guest, Qt.Key_F2)
        self.wait_until(lambda: bands()[0] != bands()[1], w)
        initial = bands()
        # VGA DAC expansion differs by a few levels between emulators.
        self.assertEqual({tuple(c > 150 for c in rgb) for rgb in initial},
                         {(True, False, False), (False, False, True)})
        before = text_memory("before.bin")
        self.wait_until(lambda: bands() == initial[::-1], w)
        self.assertEqual(text_memory("after.bin"), before)

        QtTest.QTest.keyClick(guest, Qt.Key_F7)
        self.assertEqual(w.currentIndex(), 0)
        # Allow a request already in flight to finish before checking idle work.
        frame = guest.frames
        self.wait_until(lambda: guest.frames >= frame + 2, w)
        key = guest.video.cacheKey()
        QtTest.QTest.keyClick(guest, Qt.Key_F2)
        self.wait_until(lambda: guest.frames >= frame + 10, w)
        self.assertEqual(guest.video.cacheKey(), key)
        w.hide_button.click()
        w.open_button.click()
        self.wait_until(lambda: guest.connected, w)
        self.assertEqual(guest.proc.processId(), pid)
        self.assertNotEqual(guest.video.cacheKey(), key)
        self.assertEqual(set(bands()), set(initial))
        QtTest.QTest.keyClick(guest, Qt.Key_F2)
        self.wait_until(lambda: guest.cells == original and bands()[0] == bands()[1], w)
        QtTest.QTest.keyClicks(guest, "m")
        self.wait_until(lambda: guest.toPlainText().rstrip().endswith("zm"), w)
        print("PASS graphics-only swap, unchanged B800, hidden idle, reconnect and cursor")

    def test_live_switching(self):
        if not live:
            self.skipTest("Requires --live")
        w = self.window()
        w.open_button.click()
        self.check_guest(w, "A")
        first = w.console
        QtTest.QTest.keyClick(app.focusWidget(), Qt.Key_F7)
        self.assertEqual(w.currentIndex(), 0)
        w.name.setText("Second")
        w.template.setCurrentIndex(1)
        w.create_button.click()
        self.check_guest(w, "B")
        second = w.console
        self.assertEqual(w.count(), 3)
        self.assertNotEqual(first.proc.processId(), second.proc.processId())
        expected = {first: "z", second: "z"}

        def check_echoes():
            # Wait for fresh frames from BOTH consoles, including the hidden one.
            start = {c: c.frames for c in expected}
            for _ in range(60):
                QtTest.QTest.qWait(30)
                if all(c.frames >= start[c] + 2 for c in expected):
                    break
            for c, suffix in expected.items():
                self.assertGreaterEqual(c.frames, start[c] + 2)
                self.assertEqual(c.proc.state(), c.proc.Running)
                self.assertEqual(c.toPlainText().partition("Closing the lab discards it.")[2].strip(),
                                 suffix)

        for target, key, char in [(first, Qt.Key_F8, "a"), (second, None, "b"),
                                  (first, Qt.Key_F8, "c"), (second, Qt.Key_F9, "d"),
                                  (first, Qt.Key_F8, "e")]:
            if key is None:
                bar = w.tabBar()
                point = bar.tabRect(w.indexOf(target)).center()
                QtTest.QTest.mouseClick(bar, Qt.LeftButton, pos=point)
            else:
                QtTest.QTest.keyClick(app.focusWidget(), key)
            self.assertIs(w.console, target)
            self.assertIs(app.focusWidget(), target)
            self.assertEqual(self.store.load().recent[0], target.machine.uid)
            # Holding a letter through a tab switch must not type repeats
            # into the new guest. Modifier chords stay on the host.
            repeat = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, Qt.Key_R,
                                     Qt.NoModifier, "r", True)
            app.sendEvent(target, repeat)
            QtTest.QTest.keyClick(target, Qt.Key_G, Qt.ControlModifier)
            QtTest.QTest.keyClicks(app.focusWidget(), char)
            expected[target] += char
            hidden = second if target is first else first
            QtTest.QTest.keyClicks(hidden, "x")
            check_echoes()

        QtTest.QTest.keyClick(app.focusWidget(), Qt.Key_F7)
        self.assertEqual(w.currentIndex(), 0)
        self.assertNotIn(app.focusWidget(), expected)
        QtTest.QTest.keyClicks(first, "y")
        QtTest.QTest.keyClicks(second, "y")
        check_echoes()
        w.close()
        self.assertEqual(self.store.load().recent, ("starter", second.machine.uid))
        for c in expected:
            self.assertFalse(c.folder.exists())
            self.assertEqual(c.proc.state(), c.proc.NotRunning)
        restored = self.window()
        self.check_guest(restored, "A")
        self.assertEqual(restored.count(), 2)
        print("PASS two native KVM tabs, input isolation, Setup return and last-active A")

    def test_live_guest_loss(self):
        if not live:
            self.skipTest("Requires --live")
        w = self.window()
        w.open_button.click()
        self.check_guest(w, "A")
        first = w.console
        w.setCurrentIndex(0)
        w.name.setText("Second")
        w.template.setCurrentIndex(1)
        w.create_button.click()
        self.check_guest(w, "B")
        second = w.console
        pid = second.proc.processId()
        # Only terminate the first disposable guest created by this window.
        first.proc.kill()
        for _ in range(100):
            QtTest.QTest.qWait(30)
            if len(w.consoles) == 1:
                break
        self.assertEqual(w.count(), 2)
        self.assertIs(w.console, second)
        self.assertFalse(first.folder.exists())
        self.assertEqual(second.proc.processId(), pid)
        self.assertEqual(self.store.load(), Journal((second.machine.uid,)))
        self.assertIn("F8", w.tabText(1))
        QtTest.QTest.keyClick(app.focusWidget(), Qt.Key_F7)
        QtTest.QTest.keyClick(app.focusWidget(), Qt.Key_F8)
        self.assertIs(app.focusWidget(), second)
        QtTest.QTest.keyClicks(app.focusWidget(), "k")
        for _ in range(40):
            QtTest.QTest.qWait(50)
            self.assertIs(w.console, second, w.status.text())
            if second.toPlainText().rstrip().endswith("zk"):
                break
        self.assertTrue(second.toPlainText().rstrip().endswith("zk"))
        w.close()
        self.assertFalse(second.folder.exists())
        print("PASS background guest exit preserved the other KVM process and input")

    def test_invalid_history_requires_confirmation_before_create(self):
        self.store.path.write_bytes(b"{invalid")
        with patch.object(Console, "start") as start:
            w = self.window()
            w.name.setText("Rescue")
            w.create_button.click()
            self.assertEqual(w.saved.count(), 1)
            self.assertFalse(w.machines.path.exists())
            start.assert_not_called()
            self.assertTrue(w.reset_button.isVisible())
            with patch.object(QtWidgets.QMessageBox, "question",
                              return_value=QtWidgets.QMessageBox.No):
                w.reset_button.click()
            self.assertEqual(self.store.path.read_bytes(), b"{invalid")
            with patch.object(QtWidgets.QMessageBox, "question",
                              return_value=QtWidgets.QMessageBox.Yes):
                w.reset_button.click()
            backup, = self.folder.glob("invalid-*/boot.json")
            self.assertEqual(backup.read_bytes(), b"{invalid")
            self.assertEqual(self.store.load(), Journal())
            self.assertFalse(w.reset_button.isVisible())
            w.create_button.click()
            start.assert_called_once()
            self.assertEqual(w.saved.count(), 2)
            w.console.connected = True
            w.console.ready.emit()
            self.assertEqual(self.store.load(), Journal((w.console.machine.uid,)))

    def test_live_saved_machine_after_history_reset(self):
        if not live:
            self.skipTest("Requires --live")
        first = self.window()
        saved = first.machines.create("Saved", "B")
        first.close()
        self.store.path.write_bytes(b"{broken")
        w = self.window()
        self.assertIsNone(w.console)
        self.assertTrue(w.reset_button.isVisible())
        with patch.object(QtWidgets.QMessageBox, "question",
                          return_value=QtWidgets.QMessageBox.Yes):
            w.reset_button.click()
        w.saved.setCurrentIndex(w.saved.findData(saved.uid))
        w.open_button.click()
        self.check_guest(w, "B")
        self.assertEqual(self.store.load(), Journal((saved.uid,)))
        backup, = self.folder.glob("invalid-*/boot.json")
        self.assertEqual(backup.read_bytes(), b"{broken")

    def test_live_second_launch_cancel_and_retry_first(self):
        if not live:
            self.skipTest("Requires --live")
        w = self.window()
        w.open_button.click()
        self.check_guest(w, "A")
        first = w.console
        pid = first.proc.processId()
        w.setCurrentIndex(0)
        with patch.object(Console, "start"):
            w.name.setText("Cancelled")
            w.create_button.click()
            second = w.console.machine.uid
            w.setCurrentIndex(0)
            w.stop_button.click()
        self.assertEqual(self.store.load().pending, second)
        w.setCurrentWidget(first)
        self.assertEqual(self.store.load().pending, second)
        w.setCurrentIndex(0)
        w.saved.setCurrentIndex(0)
        w.open_button.click()
        self.wait_until(lambda: self.store.load().pending is None, w)
        self.assertIs(w.console, first)
        self.assertEqual(w.console.proc.processId(), pid)
        w.close()
        self.assertEqual(self.store.load(), Journal(("starter",)))
        restored = self.window()
        self.check_guest(restored, "A")
        self.assertEqual(restored.count(), 2)
        print("PASS explicit choice recovered A after cancelled B", flush=True)

    def wait_until(self, predicate, w):
        for _ in range(100):
            if predicate():
                return
            QtTest.QTest.qWait(30)
        self.fail(w.status.text())

    def test_live_display_recovery(self):
        if not live:
            self.skipTest("Requires --live")
        w = self.window()
        w.open_button.click()
        self.check_guest(w, "A")
        guest = w.console
        pid = guest.proc.processId()
        # Inject an unreadable frame, a transport loss and a user hide.
        for mode in ("frame", "socket", "hide"):
            if mode == "frame":
                with patch.object(guest, "render_text", side_effect=OSError):
                    self.wait_until(lambda: w.currentIndex() == 0, w)
            elif mode == "socket":
                guest.display.abort()
                self.wait_until(lambda: w.currentIndex() == 0, w)
            else:
                w.setCurrentIndex(0)
                w.hide_button.click()
            self.assertIn("starter", w.consoles)
            self.assertEqual(w.count(), 1)
            self.assertFalse(guest.connected)
            self.assertEqual(guest.proc.processId(), pid)
            video_id = guest.video.cacheKey()
            if mode == "hide":
                # A corrupt first capture must not let the cached image
                # confirm this attempt. Retry against the same live guest.
                with patch("native_setup.decode_frame", side_effect=ValueError):
                    w.open_button.click()
                    self.wait_until(lambda: w.controller.active is None, w)
                self.assertIsNone(w.console)
                self.assertEqual(self.store.load().pending, "starter")
                self.assertEqual(guest.proc.processId(), pid)
                self.assertFalse(guest.connected)
                self.assertFalse((guest.folder / "video.ppm").exists())
            frames = guest.frames
            w.open_button.click()
            self.assertEqual(w.controller.active.action, "reconnect")
            self.assertEqual(self.store.load().pending, "starter")
            self.wait_until(lambda: guest.connected, w)
            self.assertGreater(guest.frames, frames)
            self.assertNotEqual(guest.video.cacheKey(), video_id)
            self.assertEqual(guest.proc.processId(), pid)
            self.assertIs(w.console, guest)
            self.assertIsNone(self.store.load().pending)
            self.assertTrue(guest.toPlainText().rstrip().endswith("z"))
        QtTest.QTest.keyClicks(app.focusWidget(), "k")
        self.wait_until(lambda: guest.toPlainText().rstrip().endswith("zk"), w)
        print("PASS fresh video retained PID and text after drops and a bad reconnect frame", flush=True)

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
        from PyQt5 import QtTest, QtWidgets, QtCore, QtGui
        from PyQt5.QtCore import Qt
        from native_setup import Setup, Console
        app = QtWidgets.QApplication([sys.argv[0]])
        app.setQuitOnLastWindowClosed(False)
        result = unittest.main(argv=[sys.argv[0]], verbosity=2, exit=False)
        sys.exit(not result.result.wasSuccessful())
