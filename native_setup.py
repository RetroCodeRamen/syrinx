"""Two disposable KVM video consoles and a persistent, native Setup tab."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

from PyQt5.QtNetwork import QLocalSocket

from boot import Desktop
from journal_store import InvalidJournal, JournalStore
from lifecycle import Lifecycle
from machines import Machines, TEMPLATES, media, private_state


MAX_FRAME_BYTES = 1920 * 1200 * 3 + 64


def decode_frame(data):
    """Read QEMU's binary PPM output with bounded dimensions and no plugins."""
    magic, size, maximum, rgb = data.split(b"\n", 3)
    if magic != b"P6" or maximum != b"255" or len(size) > 32:
        raise ValueError("Unexpected video header")
    width, height = map(int, size.split())
    if not (0 < width <= 1920 and 0 < height <= 1200 and len(rgb) == width * height * 3):
        raise ValueError("Invalid video frame")
    # The returned image must own its pixels after the input buffer is freed.
    return G.QImage(rgb, width, height, width * 3, G.QImage.Format_RGB888).copy()


class Console(W.QWidget):
    """Verify the boot banner, then track text or mode 13h changes separately."""
    ready = C.pyqtSignal()
    fault = C.pyqtSignal(str)
    display_lost = C.pyqtSignal(str)

    def __init__(self, machine):
        super().__init__()
        self.machine = machine
        self.connected = False
        self.frames = 0
        self.closed = False
        self.setFocusPolicy(C.Qt.StrongFocus)
        self.video = G.QImage()
        self.cells = b""
        self.pending_cells = b""
        self.graphics = None
        self.pending_graphics = None
        self.temp = tempfile.TemporaryDirectory(prefix="syrinx-console-", dir="/tmp")
        self.folder = Path(self.temp.name)
        self.proc = C.QProcess(self)
        self.proc.setWorkingDirectory(str(self.folder))
        self.display = None
        self.verified = False
        self.proc.finished.connect(lambda *_: self.fail("Guest stopped"))
        # During a crash Qt emits errorOccurred before marking QProcess
        # stopped. Reentrant waitForFinished here can stall the other tab
        # long enough to trip its watchdog. Defer until Qt has unwound.
        self.proc.errorOccurred.connect(self.process_error)
        self.poll = C.QTimer(self)
        self.poll.setSingleShot(True)
        self.poll.timeout.connect(lambda: self.send("query-status"))
        self.watchdog = C.QTimer(self)
        self.watchdog.setSingleShot(True)
        self.watchdog.timeout.connect(lambda: self.lost(self.display, "Display timed out"))

    def start(self):
        try:
            (self.folder / "boot.img").write_bytes(media(self.machine.template))
        except (OSError, ValueError):
            self.fail("Rebuild the disposable images with make -C lab check")
            return
        self.proc.start("qemu-system-x86_64", [
            "-no-user-config", "-name", "SYRINX-Setup", "-machine", "pc,accel=kvm",
            "-cpu", "host", "-m", "64", "-smp", "1", "-vga", "std", "-display", "none",
            "-nic", "none", "-serial", "none", "-monitor", "none", "-qmp", "unix:monitor.sock,server=on,wait=off",
            "-drive", "file=boot.img,if=floppy,format=raw,readonly=on", "-boot", "order=a",
        ])
        self.attach()

    def attach(self):
        """Open a fresh private QMP connection without replacing the guest."""
        self.detach()
        self.watchdog.start(10000)
        self.display = sock = QLocalSocket(self)
        sock.readyRead.connect(lambda: self.receive(sock))
        sock.disconnected.connect(lambda: self.lost(sock, "Display disconnected"))
        sock.errorOccurred.connect(lambda _: self.lost(sock, "Display unavailable"))
        self.connect_when_ready(sock)

    def connect_when_ready(self, sock):
        if self.display is not sock:
            return
        path = self.folder / "monitor.sock"
        if path.is_socket():
            sock.connectToServer(str(path))
        else:
            C.QTimer.singleShot(25, lambda: self.connect_when_ready(sock))

    def detach(self):
        self.poll.stop()
        self.watchdog.stop()
        self.connected = False
        sock, self.display = self.display, None
        if sock is not None:
            sock.abort()
            sock.deleteLater()

    def lost(self, sock, message):
        if not self.closed and sock is not None and self.display is sock:
            self.detach()
            self.display_lost.emit(message)

    def send(self, command, *, reply=None, **args):
        sock = self.display
        if sock is not None:
            payload = {"execute": command, "id": reply or command, "arguments": args}
            if sock.write(json.dumps(payload).encode() + b"\n") < 0:
                self.lost(sock, "Cannot send a console request")

    def receive(self, sock):
        try:
            while self.display is sock and sock.canReadLine():
                msg = json.loads(bytes(sock.readLine()))
                if "error" in msg:
                    self.lost(sock, "QEMU rejected a console request")
                elif "QMP" in msg:
                    self.send("qmp_capabilities")
                elif "event" in msg:
                    continue
                elif msg["id"] == "qmp_capabilities":
                    self.send("query-kvm")
                elif msg["id"] == "query-kvm":
                    if not msg["return"]["enabled"]:
                        self.fail("KVM acceleration is required")
                        return
                    self.send("query-status")
                elif msg["id"] == "query-status":
                    if not msg["return"]["running"]:
                        self.lost(sock, "Guest is not running")
                        return
                    # The BIOS data area records the current video mode.
                    self.send("pmemsave", reply="mode", val=0x449, size=1, filename="mode.bin")
                elif msg["id"] == "mode":
                    self.sample_display()
                elif msg["id"] == "graphics":
                    self.render_graphics()
                elif msg["id"] == "pmemsave":
                    self.render_text()
                elif msg["id"] == "screendump":
                    self.render_video()
        except (ValueError, KeyError, OSError, TypeError):
            self.lost(sock, "Cannot read the guest console")

    def sample_display(self):
        mode = (self.folder / "mode.bin").read_bytes()
        if len(mode) != 1:
            raise ValueError("Missing BIOS video mode")
        if mode == b"\x03":
            self.send("pmemsave", val=0xb8000, size=4000, filename="screen.bin")
        elif mode == b"\x13" and self.verified and (not self.connected or self.isVisible()):
            # Only one request at a time. A hidden guest keeps its status
            # checks but does not need a framebuffer read until shown again.
            self.send("pmemsave", reply="graphics", val=0xa0000, size=64000,
                      filename="pixels.bin")
        else:
            self.finish_poll()

    def render_graphics(self):
        pixels = (self.folder / "pixels.bin").read_bytes()
        if len(pixels) != 64000:
            raise ValueError("Incomplete VGA buffer")
        if not self.connected or pixels != self.graphics:
            self.pending_graphics = pixels
            self.pending_cells = b""
            self.send("screendump", filename="video.ppm")
        else:
            self.finish_poll()

    def render_text(self):
        cells = (self.folder / "screen.bin").read_bytes()
        if len(cells) != 4000:
            raise ValueError("Incomplete text buffer")
        chars = cells[::2].decode("cp437")
        # Initial startup always requires the known text banner.
        if (self.verified or ("GUEST " + self.machine.template in chars
                              and "Closing the lab discards it." in chars)):
            if not self.connected or cells != self.cells:
                self.pending_graphics = None
                self.pending_cells = cells
                self.send("screendump", filename="video.ppm")
                return
        self.finish_poll()

    def render_video(self):
        path = self.folder / "video.ppm"
        with path.open("rb") as source:
            data = source.read(MAX_FRAME_BYTES)
        path.unlink()
        self.video = decode_frame(data)
        self.graphics = self.pending_graphics
        self.cells = self.pending_cells
        self.setAccessibleDescription(self.toPlainText())
        self.update()
        if not self.connected:
            self.verified = True
            self.connected = True
            self.ready.emit()
        self.finish_poll()

    def toPlainText(self):
        chars = self.cells[::2].decode("cp437")
        return "\n".join(chars[i:i+80].rstrip() for i in range(0, len(chars), 80))

    def finish_poll(self):
        self.frames += 1
        if self.display is not None:
            if self.connected:
                self.watchdog.start(3000)
            self.poll.start(150)

    def paintEvent(self, event):
        painter = G.QPainter(self)
        painter.fillRect(self.rect(), C.Qt.black)
        if not self.connected or self.video.isNull():
            painter.setPen(C.Qt.white)
            painter.drawText(self.rect(), C.Qt.AlignCenter, "Connecting to guest…")
            return
        frame = self.video.scaled(self.size(), C.Qt.KeepAspectRatio)
        painter.drawImage((self.width() - frame.width()) // 2,
                          (self.height() - frame.height()) // 2, frame)

    def keyPressEvent(self, event):
        # Never deliver OS repeat events from a key held across a switch.
        if event.isAutoRepeat():
            event.accept()
            return
        text = event.text()
        focused = self.connected and self.isVisible() and self.hasFocus()
        if focused and not event.modifiers() and event.key() == C.Qt.Key_F2:
            key = "f2"
        elif (focused and not event.modifiers() and len(text) == 1
              and text in "abcdefghijklmnopqrstuvwxyz0123456789 "):
            key = "spc" if text == " " else text
        else:
            super().keyPressEvent(event)
            return
        self.send("send-key", keys=[{"type": "qcode", "data": key}], **{"hold-time": 16})

    def process_error(self, error):
        message = ("Could not start QEMU" if error == C.QProcess.FailedToStart
                   else "Guest process failed")
        C.QTimer.singleShot(0, lambda: self.fail(message))

    def fail(self, message):
        if not self.closed:
            self.fault.emit(message)

    def stop(self):
        self.closed = True
        self.detach()
        if self.proc.state() != C.QProcess.NotRunning:
            self.proc.terminate()
            if not self.proc.waitForFinished(1500):
                self.proc.kill()
                self.proc.waitForFinished(1500)
        self.temp.cleanup()


class Setup(W.QTabWidget):
    def __init__(self, directory, force_setup=False):
        super().__init__()
        self.machines = Machines(directory)
        self.controller = Lifecycle(JournalStore(directory), timeout=12)
        self.consoles = {}
        self.last_viewed = None
        self.setWindowTitle("SYRINX   •   Desktop lab")
        self.resize(860, 530)
        self.setStyleSheet("""
            QWidget { background: #141925; color: #edf0fa; font-size: 15px }
            QTabWidget::pane { border: 0 }
            QTabBar::tab, QPushButton, QLineEdit, QComboBox {
                background: #293246; padding: 10px 18px; border-radius: 6px; margin: 2px }
            QPushButton:hover, QTabBar::tab:selected { background: #414f68 }
            QPushButton:disabled { color: #949cb1 }
            QPushButton#start { background: #ffb239; color: #191f2d; font-weight: bold }
            QLabel#title { font-size: 26px; font-weight: bold }
        """)
        page = W.QWidget()
        self.addTab(page, "Setup   F7")
        layout = W.QVBoxLayout(page)
        layout.setContentsMargins(45, 24, 45, 24)
        title = W.QLabel("SYRINX   /   Desktop lab")
        title.setObjectName("title")
        layout.addWidget(title)
        layout.addWidget(W.QLabel("Two slots   •   64 MiB and 1 vCPU each   •   Offline   •   Read-only BIOS images"))
        self.status = W.QLabel()
        self.status.setTextFormat(C.Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.form = W.QWidget()
        form = W.QFormLayout(self.form)
        self.saved = W.QComboBox()
        for item in self.machines.items.values():
            self.saved.addItem(item.name, item.uid)
        self.open_button = W.QPushButton("Start selected machine")
        self.open_button.setObjectName("start")
        self.open_button.clicked.connect(self.choose)
        form.addRow("Existing machine", self.saved)
        form.addRow("", self.open_button)
        self.name = W.QLineEdit()
        self.name.setPlaceholderText("Name your new machine")
        self.name.setMaxLength(32)
        self.template = W.QComboBox()
        for key in TEMPLATES:
            self.template.addItem("Keyboard lab " + key, key)
        self.create_button = W.QPushButton("Create and start")
        self.create_button.clicked.connect(self.create)
        form.addRow("New machine", self.name)
        form.addRow("Boot image", self.template)
        form.addRow("", self.create_button)
        layout.addWidget(self.form)
        layout.addStretch()
        self.reset_button = W.QPushButton("Reset damaged boot history…")
        self.reset_button.clicked.connect(self.reset_history)
        self.reset_button.hide()
        layout.addWidget(self.reset_button)
        self.hide_button = W.QPushButton("Hide selected tab and keep guest running")
        self.hide_button.clicked.connect(self.hide_selected)
        layout.addWidget(self.hide_button)
        self.stop_button = W.QPushButton("Stop selected machine")
        self.stop_button.clicked.connect(self.stop_selected)
        layout.addWidget(self.stop_button)
        layout.addWidget(W.QLabel("F7   Setup     •     F8 / F9   Guest tabs     •     Closing discards guest memory."))
        self.saved.currentIndexChanged.connect(self.controls)
        self.currentChanged.connect(self.focus_tab)
        for index, key in enumerate(("F7", "F8", "F9")):
            shortcut = W.QShortcut(G.QKeySequence(key), self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda i=index: self.setCurrentIndex(i))
        # Emergency return must still work with Shift held in a guest.
        escape = W.QShortcut(G.QKeySequence("Shift+F7"), self)
        escape.setAutoRepeat(False)
        escape.activated.connect(lambda: self.setCurrentIndex(0))
        self.controls()
        self.dispatch(self.controller.startup(self.machines.offline(), force_setup=force_setup))

    @property
    def console(self):
        tab = self.currentWidget()
        return tab if isinstance(tab, Console) else None

    def controls(self):
        busy = self.controller.active is not None
        running = self.saved.currentData() in self.consoles
        available = len(self.consoles) < 2 and not busy
        console = self.consoles.get(self.saved.currentData())
        visible = running and self.indexOf(console) >= 0
        self.open_button.setText("Show selected tab" if visible else
                                 "Reconnect to guest" if running else "Start selected machine")
        self.open_button.setEnabled(visible or (running and not busy) or available)
        self.hide_button.setVisible(visible and console.connected)
        self.reset_button.setEnabled(not busy)
        self.stop_button.setVisible(running)
        self.stop_button.setEnabled(running)
        self.create_button.setEnabled(available)
        self.template.setEnabled(available)
        self.name.setEnabled(available)
        for index in range(1, self.count()):
            name = self.widget(index).machine.name.replace("&", "&&")
            self.setTabText(index, f"{name}   F{7 + index}")

    def create(self):
        if self.controller.active or len(self.consoles) >= 2:
            return
        if self.history() is None:
            return
        try:
            media(self.template.currentData())
            item = self.machines.create(self.name.text(), self.template.currentData())
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))
            return
        self.saved.addItem(item.name, item.uid)
        self.saved.setCurrentIndex(self.saved.count() - 1)
        self.name.clear()
        self.choose()

    def history(self):
        try:
            return self.controller.store.load()
        except InvalidJournal:
            self.reset_button.show()
            self.status.setText("Boot history is damaged. Reset it before continuing.")
        except OSError:
            self.status.setText("Cannot read boot history.")
        return None

    def reset_history(self):
        if self.controller.active:
            return
        answer = W.QMessageBox.question(
            self, "Reset boot history?",
            "Keep the damaged file in a private backup and start with empty boot history? "
            "Saved machines will remain available.",
            W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No)
        if answer != W.QMessageBox.Yes:
            return
        try:
            backup = self.controller.store.quarantine_invalid()
        except OSError:
            self.status.setText("Could not preserve the original history. Reset cancelled.")
            return
        self.reset_button.hide()
        self.status.setText(f"History saved in {backup.name}. Choose a machine."
                            if backup else "History is valid. No changes made.")

    def choose(self):
        uid = self.saved.currentData()
        console = self.consoles.get(uid)
        if console is not None:
            history = self.history()
            if history is None:
                return
            if self.controller.active or (console.connected and not history.pending):
                self.setCurrentWidget(console)
            elif console.proc.state() == C.QProcess.Running:
                self.dispatch(self.controller.select(uid, {uid: Desktop(uid)}))
        elif self.controller.active is None and len(self.consoles) < 2:
            self.dispatch(self.controller.select(uid, self.machines.offline()))

    def hide_selected(self):
        console = self.consoles.get(self.saved.currentData())
        if console and console.connected:
            self.hide_console(console, "Tab hidden. Guest is still running.")

    def hide_console(self, console, message):
        uid = console.machine.uid
        if self.consoles.get(uid) is not console:
            return
        console.detach()
        if self.controller.active and self.controller.active.uuid == uid:
            self.controller.failed(self.controller.active)
        if self.console is console:
            self.setCurrentIndex(0)
        self.removeTab(self.indexOf(console))
        self.controls()
        self.status.setText(message + " Select the machine to reconnect.")

    def dispatch(self, attempt):
        if attempt is None:
            self.reset_button.setVisible(self.controller.reason == "invalid-journal")
            self.status.setText({
                "setup": "Choose a starter or create a machine.",
                "manual-setup": "Automatic startup skipped.",
                "pending-launch": "Previous startup was interrupted. Select a machine to retry.",
                "unavailable": "Missing or invalid image. Run make -C lab check.",
                "invalid-journal": "Boot history is invalid. The original file has been preserved.",
                "storage-error": "Cannot read or save boot history.",
            }.get(self.controller.reason, self.controller.reason))
            return
        machine = self.machines.items[attempt.uuid]
        self.saved.setCurrentIndex(self.saved.findData(machine.uid))
        if attempt.action == "reconnect":
            console = self.consoles[machine.uid]
            console.detach()
            self.status.setText("Reconnecting to " + machine.name)
        else:
            try:
                console = Console(machine)
            except OSError:
                self.controller.failed(attempt)
                self.status.setText("Cannot create the temporary guest directory.")
                return
            self.consoles[machine.uid] = console
            console.fault.connect(lambda message: self.discard(console, message))
            console.display_lost.connect(lambda message: self.hide_console(console, message))
            console.ready.connect(lambda: self.confirm(console.attempt, console))
            self.status.setText("Starting " + machine.name)
        console.attempt = attempt
        if self.indexOf(console) < 0:
            self.addTab(console, machine.name)
        self.setCurrentWidget(console)
        self.controls()
        if attempt.action == "reconnect":
            console.attach()
        else:
            console.start()

    def confirm(self, attempt, console):
        if self.consoles.get(attempt.uuid) is not console:
            return
        if not self.controller.confirm(attempt, Desktop(attempt.uuid), console_ready=True):
            self.hide_console(console, "Startup confirmation failed. Check boot history.")
            return
        self.controls()
        self.status.setText(f"{len(self.consoles)} of 2 guest slots in use.")
        # A user may have returned to the older tab during this boot.
        # Confirmation clears pending before we persist that newer choice.
        if self.last_viewed is not console:
            self.remember_focus()

    def remember_focus(self):
        tab = self.last_viewed
        if tab and tab.connected and self.controller.active is None:
            self.controller.focus(Desktop(tab.machine.uid))
            if self.controller.reason in ("invalid-journal", "storage-error"):
                self.status.setText("Cannot save the selected desktop. Check boot history.")
                self.setCurrentIndex(0)

    def focus_tab(self, *_):
        tab = self.console
        if tab is None:
            self.saved.setFocus()
            return
        self.last_viewed = tab
        self.saved.setCurrentIndex(self.saved.findData(tab.machine.uid))
        tab.setFocus()
        self.remember_focus()

    def stop_selected(self):
        console = self.consoles.get(self.saved.currentData())
        if console:
            self.discard(console, "Stopped " + console.machine.name)

    def snapshot(self):
        running = {uid: Desktop(uid) for uid, c in self.consoles.items()
                   if c.verified and c.proc.state() == C.QProcess.Running}
        self.controller.before_shutdown(running)

    def discard(self, console, message):
        uid = console.machine.uid
        if self.consoles.get(uid) is not console:
            return
        del self.consoles[uid]
        if self.last_viewed is console:
            self.last_viewed = None
        pending = self.controller.active
        if pending and pending.uuid == uid:
            self.controller.failed(pending)
        if self.console is console:
            self.setCurrentIndex(0)
        self.removeTab(self.indexOf(console))
        console.stop()
        console.deleteLater()
        try:
            self.snapshot()
        except (OSError, ValueError):
            message = "Could not save the remaining desktops."
        self.controls()
        self.status.setText(message)

    def shutdown(self):
        if not self.consoles:
            return
        try:
            self.snapshot()
        except (OSError, ValueError):
            print("Could not save the shutdown selection.", file=sys.stderr)
        # Snapshot once before stopping either guest. Removing the first
        # tab must never cause the other one to become the startup choice.
        tabs, self.consoles = self.consoles, {}
        self.last_viewed = None
        self.setCurrentIndex(0)
        for tab in tabs.values():
            tab.stop()
            self.removeTab(self.indexOf(tab))
            tab.deleteLater()

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--setup", action="store_true", help="Skip automatic startup")
    opts = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run as a normal user")
    with private_state(opts.state) as directory:
        app = W.QApplication([sys.argv[0]])
        window = Setup(directory, opts.setup)
        app.aboutToQuit.connect(window.shutdown)
        window.show()
        return app.exec_()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(f"SYRINX Setup: {exc}")
