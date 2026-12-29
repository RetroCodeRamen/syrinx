"""One disposable KVM text console and a persistent, native Setup tab."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

from boot import Desktop
from journal_store import JournalStore
from lifecycle import Lifecycle
from machines import Machines, TEMPLATES, media, private_state


class Console(W.QPlainTextEdit):
    """Poll only the BIOS text buffer of our own read-only floppy guest."""
    ready = C.pyqtSignal()
    fault = C.pyqtSignal(str)

    def __init__(self, machine):
        super().__init__()
        self.machine = machine
        self.connected = False
        self.closed = False
        self.setReadOnly(True)
        self.setContextMenuPolicy(C.Qt.NoContextMenu)
        self.setLineWrapMode(self.NoWrap)
        self.setFont(G.QFontDatabase.systemFont(G.QFontDatabase.FixedFont))
        self.setPlainText("Starting the offline KVM guest…")
        self.temp = tempfile.TemporaryDirectory(prefix="syrinx-console-", dir="/tmp")
        self.folder = Path(self.temp.name)
        self.proc = C.QProcess(self)
        self.proc.setWorkingDirectory(str(self.folder))
        self.proc.readyReadStandardOutput.connect(self.receive)
        self.proc.finished.connect(lambda *_: self.fail("Guest stopped"))
        self.proc.errorOccurred.connect(lambda *_: self.fail("Could not run QEMU"))
        self.poll = C.QTimer(self)
        self.poll.setSingleShot(True)
        self.poll.timeout.connect(lambda: self.send("query-status"))
        self.watchdog = C.QTimer(self)
        self.watchdog.setSingleShot(True)
        self.watchdog.timeout.connect(lambda: self.fail("Guest did not respond"))

    def start(self):
        try:
            (self.folder / "boot.img").write_bytes(media(self.machine.template))
        except (OSError, ValueError):
            self.fail("Rebuild the disposable images with make -C lab check")
            return
        self.watchdog.start(10000)
        self.proc.start("qemu-system-x86_64", [
            "-no-user-config", "-name", "SYRINX-Setup", "-machine", "pc,accel=kvm",
            "-cpu", "host", "-m", "64", "-smp", "1", "-vga", "std", "-display", "none",
            "-nic", "none", "-serial", "none", "-monitor", "none", "-qmp", "stdio",
            "-drive", "file=boot.img,if=floppy,format=raw,readonly=on", "-boot", "order=a",
        ])

    def send(self, command, **args):
        if not self.closed:
            payload = {"execute": command, "id": command, "arguments": args}
            self.proc.write(json.dumps(payload).encode() + b"\n")

    def receive(self):
        try:
            while not self.closed and self.proc.canReadLine():
                msg = json.loads(bytes(self.proc.readLine()))
                if "error" in msg:
                    self.fail("QEMU rejected a console request")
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
                        self.fail("Guest is not running")
                        return
                    self.send("pmemsave", val=0xb8000, size=4000, filename="screen.bin")
                elif msg["id"] == "pmemsave":
                    self.render_text()
        except (ValueError, KeyError, OSError, TypeError):
            self.fail("Cannot read the guest console")

    def render_text(self):
        pixels = (self.folder / "screen.bin").read_bytes()
        if len(pixels) != 4000:
            raise ValueError("Incomplete text buffer")
        cells = pixels[::2].decode("cp437")
        if self.connected or ("GUEST " + self.machine.template in cells
                and "Closing the lab discards it." in cells):
            text = "\n".join(cells[i:i+80].rstrip() for i in range(0, 2000, 80))
            if self.toPlainText() != text:
                self.setPlainText(text)
            if not self.connected:
                self.connected = True
                self.ready.emit()
        if not self.closed:
            if self.connected:
                self.watchdog.start(3000)
            self.poll.start(150)

    def keyPressEvent(self, event):
        text = event.text()
        if (self.connected and not event.modifiers() and len(text) == 1
                and text in "abcdefghijklmnopqrstuvwxyz0123456789 "):
            key = "spc" if text == " " else text
            self.send("send-key", keys=[{"type": "qcode", "data": key}], **{"hold-time": 16})
        else:
            super().keyPressEvent(event)

    def fail(self, message):
        if not self.closed:
            self.fault.emit(message)

    def stop(self):
        self.closed = True
        self.poll.stop()
        self.watchdog.stop()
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
        self.console = None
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
        self.addTab(page, "Setup")
        layout = W.QVBoxLayout(page)
        layout.setContentsMargins(45, 24, 45, 24)
        title = W.QLabel("SYRINX   /   Desktop lab")
        title.setObjectName("title")
        layout.addWidget(title)
        layout.addWidget(W.QLabel("64 MiB   •   1 vCPU   •   Offline   •   Read-only BIOS image"))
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
        self.stop_button = W.QPushButton("Stop disposable guest")
        self.stop_button.clicked.connect(lambda: self.finish("Guest stopped. Choose another machine."))
        self.stop_button.hide()
        layout.addWidget(self.stop_button)
        layout.addWidget(W.QLabel("Only names and boot choices persist. Closing discards guest memory."))
        self.currentChanged.connect(self.focus_tab)
        self.dispatch(self.controller.startup(self.machines.offline(), force_setup=force_setup))

    def create(self):
        try:
            item = self.machines.create(self.name.text(), self.template.currentData())
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))
            return
        self.saved.addItem(item.name, item.uid)
        self.saved.setCurrentIndex(self.saved.count() - 1)
        self.name.clear()
        self.choose()

    def choose(self):
        if self.console is not None:
            return
        self.dispatch(self.controller.select(self.saved.currentData(), self.machines.offline()))

    def dispatch(self, attempt):
        if attempt is None:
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
        try:
            console = Console(machine)
        except OSError:
            self.controller.failed(attempt)
            self.status.setText("Cannot create the temporary guest directory.")
            return
        self.console = console
        self.form.setEnabled(False)
        self.stop_button.show()
        self.status.setText("Starting " + machine.name)
        self.addTab(console, machine.name.replace("&", "&&"))
        self.setCurrentWidget(console)
        console.fault.connect(self.finish)
        console.ready.connect(lambda: self.confirm(attempt, console))
        console.start()

    def confirm(self, attempt, console):
        if self.console is not console:
            return
        if not self.controller.confirm(attempt, Desktop(attempt.uuid), console_ready=True):
            self.finish("Startup confirmation failed. Check boot history and retry.")
            return
        self.status.setText("Running " + console.machine.name + ". Stop it before starting another.")
        self.focus_tab()

    def focus_tab(self, *_):
        if self.console and self.currentWidget() is self.console:
            self.console.setFocus()

    def finish(self, message, *, closing=False):
        if self.console is None:
            return
        console, self.console = self.console, None
        if self.controller.active:
            self.controller.failed(self.controller.active)
        elif console.connected:
            uid = console.machine.uid
            try:
                # Closing the shell snapshots the running desktop. Explicit
                # stop or guest loss must not restart it on the next run.
                running = closing and console.proc.state() == C.QProcess.Running
                self.controller.before_shutdown({uid: Desktop(uid)} if running else {})
            except (OSError, ValueError):
                message = "Could not save the shutdown selection."
        console.stop()
        self.removeTab(self.indexOf(console))
        console.deleteLater()
        self.form.setEnabled(True)
        self.stop_button.hide()
        self.status.setText(message)

    def closeEvent(self, event):
        self.finish("Closing", closing=True)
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
        app.aboutToQuit.connect(lambda: window.finish("Closing", closing=True))
        window.show()
        return app.exec_()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(f"SYRINX Setup: {exc}")
