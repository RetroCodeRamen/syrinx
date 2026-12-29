#!/usr/bin/python3
"""Run two disposable VGA guests in one GTK window. Never attach a host disk."""
from contextlib import contextmanager
from pathlib import Path
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent

def command(side, socket):
    if side not in (1, 2):
        raise ValueError("Unknown test guest")
    if "," in str(socket) or len(os.fsencode(socket)) > 100:
        raise ValueError("Invalid socket path")
    return [
        "qemu-system-x86_64", "-name", f"SYRINX-lab-{side}",
        "-no-user-config", "-machine", "pc,accel=kvm", "-cpu", "host", "-m", "64",
        "-vga", "std", "-display", "none", "-nic", "none",
        "-serial", "none", "-monitor", "none",
        "-spice", f"unix=on,addr={socket},disable-ticketing=on,disable-copy-paste=on,disable-agent-file-xfer=on",
        "-drive", f"file={side}.img,format=raw,if=floppy,readonly=on",
        "-boot", "order=a",
    ]

def verify_images():
    for side in (1, 2):
        img = ROOT / f"{side}.img"
        if img.is_symlink() or not img.is_file() or img.stat().st_size != 1474560:
            raise ValueError("Missing or unexpected floppy. Run make clean check.")
        with img.open("rb") as handle:
            sector = handle.read(512)
        if sector[510:] != b'\x55\xaa' or (b'GUEST A' if side == 1 else b'GUEST B') not in sector:
            raise ValueError("Invalid boot sector. Run make clean check.")

@contextmanager
def guests():
    verify_images()
    children = []
    with tempfile.TemporaryDirectory(prefix="syrinx-", dir="/tmp") as temp:
        sockets = [Path(temp) / f"{i}.sock" for i in (1, 2)]
        try:
            for i, path in enumerate(sockets, 1):
                children.append(subprocess.Popen(command(i, path), cwd=ROOT, stdin=subprocess.DEVNULL))
            deadline = time.monotonic() + 12
            while not all(path.is_socket() for path in sockets):
                if any(p.poll() is not None for p in children):
                    raise RuntimeError("QEMU exited during startup. Check SPICE support and the terminal output.")
                if time.monotonic() > deadline:
                    raise RuntimeError("Timed out starting local displays")
                time.sleep(.05)
            yield sockets, children
        finally:
            for p in children:
                if p.poll() is None:
                    p.terminate()
            for p in children:
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()

def show():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("SpiceClientGLib", "2.0")
    gi.require_version("SpiceClientGtk", "3.0")
    from gi.repository import Gtk, Gdk, GLib, SpiceClientGLib as Spice, SpiceClientGtk as UI
    if not Gtk.init_check()[0]:
        raise RuntimeError("Start from a graphical desktop session")
    window = Gtk.Window(title="SYRINX   /   Disposable guest lab")
    window.set_default_size(1080, 720)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    bar = Gtk.Box(spacing=8, margin=8)
    deck = Gtk.Stack()
    window.add(box)
    box.pack_start(bar, False, False, 0)
    box.pack_start(deck, True, True, 0)
    bar.pack_start(Gtk.Label(label="  SYRINX   /   LAB    "), False, False, 0)
    css = Gtk.CssProvider()
    css.load_from_data(b"""
        window { background: #111727; color: #dee4f7; }
        button { background: #202b40; color: #d6e1fb; border: 0; box-shadow: none;
                 text-shadow: none; padding: 7px 20px; border-radius: 7px; }
        button:hover {background: #364460;}
        button.active {background: #a3f1d4; color: #132538;}
    """)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 600)
    displays, sessions, buttons = [], [], []
    def select(_, index):
        for i, d in enumerate(displays):
            if i != index:
                d.mouse_ungrab()
                buttons[i].get_style_context().remove_class("active")
        deck.set_visible_child(displays[index])
        displays[index].grab_focus()
        buttons[index].get_style_context().add_class("active")
    def key(_, event):
        if event.keyval in (Gdk.KEY_F8, Gdk.KEY_F9):
            if event.type == Gdk.EventType.KEY_PRESS:
                select(None, int(event.keyval == Gdk.KEY_F9))
            return True
        return False
    def quit_lab(*_):
        Gtk.main_quit()
        return False
    window.connect("destroy", quit_lab)
    window.connect("key-press-event", key)
    window.connect("key-release-event", key)
    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, quit_lab)
    with guests() as (sockets, children):
        for i, path in enumerate(sockets):
            session = Spice.Session.new()
            session.props.unix_path = str(path)
            session.props.enable_audio = False
            session.props.enable_usbredir = False
            gui = UI.GtkSession.get(session)
            gui.props.auto_clipboard = False
            display = UI.Display.new(session, 0)
            display.props.grab_keyboard = False
            display.props.grab_mouse = False
            display.props.scaling = True
            sessions.append((session, gui))
            displays.append(display)
            deck.add_named(display, str(i))
            button = Gtk.Button(label=f"Guest {'AB'[i]}    F{i+8}")
            buttons.append(button)
            button.connect("clicked", select, i)
            bar.pack_start(button, False, False, 0)
            if not Spice.Session.connect(session):
                raise RuntimeError(f"Cannot start SPICE connection to guest {i+1}")
        status = Gtk.Label()
        bar.pack_end(status, False, False, 6)
        def poll():
            if any(p.poll() is not None for p in children):
                print("Guest exited. Ending test.", file=sys.stderr)
                return quit_lab()
            ready = sum(bool(d.props.ready) for d in displays)
            status.set_text(f"{ready}/2 displays ready    •    Exit discards both guests")
            return True
        GLib.timeout_add(500, poll)
        window.show_all()
        select(None, 0)
        Gtk.main()
        for session, _ in sessions:
            Spice.Session.disconnect(session)

if __name__ == "__main__":
    try:
        if os.geteuid() == 0:
            raise RuntimeError("Use a normal desktop account")
        if not shutil.which("qemu-system-x86_64"):
            raise RuntimeError("Missing qemu-system-x86_64. See README.md.")
        show()
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        sys.exit(f"SYRINX: {exc}")
