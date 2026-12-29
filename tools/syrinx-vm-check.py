#!/usr/bin/env python3
"""SYRINX VM test. Run with python3. Use --build-only to skip QEMU."""
import argparse
from contextlib import ExitStack
import json
import multiprocessing
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boot import Desktop
from journal_store import JournalStore
from lifecycle import Lifecycle

GUEST = r"""
# A disposable BIOS text console for verifying focus and independent RAM.
# No filesystem, network, or disk writes.
.code16
.section .text
.global _start
_start:
    cli
    xor %ax,%ax
    mov %ax,%ss
    mov $0x7c00,%sp
    mov %ax,%ds
    cld
    sti
    mov $3,%ax
    int $0x10
    # Record the virtual CPU's Intel VMX feature bit on this guest's screen.
    mov $1,%eax
    cpuid
    test $32,%ecx
    jz plain
    movb $89,flag
plain:
    mov $heading,%si
next:
    lodsb
    test %al,%al
    jz read
    call put
    jmp next
read:
    xor %ah,%ah
    int $0x16
    cmp $13,%al
    je newline
    cmp $8,%al
    je erase
    cmp $32,%al
    jb read
    cmp $126,%al
    ja read
    call put
    jmp read
newline:
    call put
    mov $10,%al
    call put
    jmp read
erase:
    mov $3,%ah
    xor %bh,%bh
    int $0x10
    test %dl,%dl
    jz read
    mov $8,%al
    call put
    mov $32,%al
    call put
    mov $8,%al
    call put
    jmp read
put:
    mov $0x0e,%ah
    mov $7,%bx
    int $0x10
    ret
heading:
    .ascii "\r\n   SYRINX   /   INPUT TEST   /   "
.if SIDE == 1
    .ascii "GUEST A"
.else
    .ascii "GUEST B"
.endif
    .ascii "   /   VMX "
flag:
    .byte 78
    .ascii "\r\n\r\n   Type a few words here. Switch tabs, type something else, and come back."
    .asciz "\r\n   This console only echoes text. Closing the lab discards it.\r\n\r\n"
.org 510
.word 0xaa55
"""

def check(ok, message):
    if not ok:
        raise RuntimeError(message)

def build(folder, side):
    prefix = folder / side
    obj, img = prefix.with_suffix('.o'), prefix.with_suffix('.img')
    subprocess.run(['as','--32','--defsym','SIDE=' + ('1' if side == 'A' else '2'),
                    '-o',obj,'-'],input=GUEST,text=True,check=True,cwd=folder)
    subprocess.run(['ld','-m','elf_i386','-Ttext','0x7c00','--oformat','binary',
                    '-o',img,obj],check=True,cwd=folder)
    data = img.read_bytes()
    check(len(data)==512 and data[-2:]==b'\x55\xaa' and ('GUEST '+side).encode() in data,
          'Bad boot image')
    with img.open('ab') as f:
        f.truncate(1474560)
    return img

def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    p.stdin.close()
    p.stdout.close()

def require_kvm(call):
    check(call('query-kvm')['enabled'], 'KVM is required for this live test')

def launch(stack, folder, image):
    cmd = ['qemu-system-x86_64','-no-user-config','-name','SYRINX-check-'+image.stem,
           '-machine','pc,accel=kvm','-cpu','host','-m','64','-smp','1','-vga','std',
           '-display','none','-nic','none','-serial','none','-monitor','none',
           '-qmp','stdio','-boot','order=a',
           '-drive','file='+image.name+',if=floppy,format=raw,readonly=on']
    check(os.access('/dev/kvm', os.R_OK | os.W_OK), 'KVM unavailable. Use --build-only to check media.')
    p = subprocess.Popen(cmd,cwd=folder,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    stack.callback(stop,p)
    check('QMP' in json.loads(p.stdout.readline()),'No QMP greeting')
    def call(name, **args):
        p.stdin.write(json.dumps({'execute':name,'arguments':args})+'\n')
        p.stdin.flush()
        while True:
            msg=json.loads(p.stdout.readline())
            if 'event' in msg:
                continue
            if 'error' in msg:
                raise RuntimeError(msg['error'])
            return msg['return']
    call('qmp_capabilities')
    require_kvm(call)
    mode='KVM'
    print(image.stem, mode, '64 MiB, one vCPU, no NIC',flush=True)
    return call

def text_screen(call, folder):
    # BIOS text mode 3, 80 columns by 25 rows. Skip each colour attribute.
    file = folder/'text.bin'
    call('pmemsave',val=0xb8000,size=4000,filename=str(file))
    return file.read_bytes()[::2].decode('cp437')

def wait_for(call,folder,expected):
    deadline=time.monotonic()+8
    while time.monotonic()<deadline:
        screen=text_screen(call,folder)
        _, marker, suffix = screen.partition('Closing the lab discards it.')
        if marker and suffix.strip() == expected:
            return screen
        time.sleep(.025)
    raise RuntimeError('Missing text '+repr(expected)+' in '+repr(screen.strip()[-280:]))

def inventory(images, consoles):
    """Only the two private test images. Never treat a stopped CPU as absent."""
    result = {}
    for label, image in images.items():
        state = "off"
        if label in consoles:
            status = consoles[label]("query-status")
            state = "running" if status["running"] else "unavailable"
        result[label] = Desktop(label, state=state, ready=image.is_file())
    return result


def ready_screen(call, folder, label, expected):
    screen = wait_for(call, folder, expected)
    check("GUEST " + label in screen, "Unexpected guest on the console")
    return screen


def supervise(channel, directory, initial):
    """A fresh controller process. Only the parent owns QEMU and its QMP pipes."""
    with channel:
        store = JournalStore(directory)
        controller = Lifecycle(store)
        request = controller.startup(initial)
        check(request is not None, "No restore attempt: " + controller.reason)
        channel.send((request.uuid, request.action))
        # Parent sends fresh QMP status only after verifying the text console.
        current = channel.recv()
        check(controller.confirm(request, current[request.uuid], console_ready=True),
              "Restore was not confirmed")
        check(controller.before_shutdown(current), "Shutdown snapshot failed")


def restore(stack, folder, store, images, consoles, target, expected):
    """Require a new process to recover the target without being told its ID."""
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    with parent, child:
        worker = ctx.Process(target=supervise,
                             args=(child, store.directory, inventory(images, consoles)))
        worker.start()
        child.close()
        try:
            check(parent.poll(5), "Supervisor startup timed out")
            label, action = parent.recv()
            wanted = "reconnect" if consoles else "launch"
            check((label, action) == (target, wanted), "Wrong restore selection")
            check(store.load().pending == label, "Missing pre-dispatch guard")
            if action == "launch":
                consoles[label] = launch(stack, folder, images[label])
            ready_screen(consoles[label], folder, label, expected)
            check(store.load().pending == label, "Premature confirmation")
            parent.send(inventory(images, consoles))
            worker.join(5)
            check(worker.exitcode == 0, "Supervisor did not confirm and snapshot")
            check(store.load().pending is None, "Recovery guard still armed")
            print("PASS fresh supervisor", action, label, flush=True)
        finally:
            if worker.is_alive():
                worker.kill()
            worker.join()
            worker.close()


def test(folder, images, target):
    store = JournalStore(folder / ("state-" + target))
    controller = Lifecycle(store)
    consoles = {}
    check(controller.startup(inventory(images, consoles)) is None and controller.reason == "setup",
          "First boot must open Setup")
    with ExitStack() as stack:
        for label in images:
            request = controller.select(label, inventory(images, consoles))
            check(request and (request.uuid, request.action) == (label, "launch"),
                  "Setup failed to dispatch " + label)
            check(store.load().pending == label, "Missing Setup guard")
            consoles[label] = launch(stack, folder, images[request.uuid])
            screen = ready_screen(consoles[label], folder, label, "")
            if label == "B":
                # A matching frame can survive a CPU stop. It alone cannot
                # establish that a desktop is ready to accept input.
                consoles[label]("stop")
                paused = inventory(images, consoles)[label]
                check(paused.state == "unavailable", "Missed a paused guest")
                check(not controller.confirm(request, paused, console_ready=True),
                      "Confirmed a stopped CPU")
                check(store.load().pending == label, "Paused guest lost guard")
                consoles[label]("cont")
                screen = ready_screen(consoles[label], folder, label, "")
                print("PASS paused guest kept pending guard", flush=True)
            live = inventory(images, consoles)
            check(controller.confirm(request, live[label], console_ready=True),
                  "Setup could not confirm " + label)
            check(store.load().pending is None, "Setup guard still armed")
            print("Booted guest", label, "Intel VMX exposed:", "VMX Y" in screen, flush=True)

        # Simulate tab selection. Route input using the recorded foreground
        # identity and check each guest against the independent input sequence.
        order = "AB" if target == "B" else "BA"
        expected = dict.fromkeys(images, "")
        for turn in range(100):
            label = order[turn % 2]
            current = inventory(images, consoles)
            check(current[label].state == "running", "Foreground guest is not running")
            if store.load().recent[0] != label:
                check(controller.focus(current[label]), "Focus persistence failed")
            foreground = store.load().recent[0]
            char = label.lower()
            consoles[foreground]("send-key", keys=[{"type": "qcode", "data": char}],
                                 **{"hold-time": 12})
            expected[label] += char
            time.sleep(.022)
            for key, call in consoles.items():
                ready_screen(call, folder, key, expected[key])
        print("PASS 100 alternating QMP key deliveries, both consoles checked after each")
        for label, call in consoles.items():
            frame=folder/(label+'.ppm')
            call('screendump',filename=str(frame))
            with frame.open('rb') as f:
                check(f.readline().strip()==b'P6','Missing video frame')
                width,height=map(int,f.readline().split())
                check(width>0 and height>0 and frame.stat().st_size>=width*height*3,'Short frame')
            check(call('query-status')['running'],'Guest stopped early')
            print(label,'frame',width,height,'running',flush=True)
        # Drop the controller without a shutdown snapshot. A replacement
        # must reconnect to the still-running guest and retain its text.
        del controller
        restore(stack, folder, store, images, consoles, target, expected[target])
    print("Both guest processes reaped")
    with ExitStack() as stack:
        cold = {}
        restore(stack, folder, store, images, cold, target, "")
        check(list(cold) == [target], "Expected exactly one cold boot")
    print("PASS simulated focus, QMP reconnect decision and cold KVM boot of", target)


def interrupted(*_):
    raise TimeoutError('VM test interrupted')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-only',action='store_true')
    args=parser.parse_args()
    check(os.geteuid()!=0,'Run as an ordinary user')
    signal.signal(signal.SIGTERM,interrupted)
    signal.signal(signal.SIGALRM,interrupted)
    signal.alarm(45)
    for driver in ('kvm_intel','kvm_amd'):
        path=Path('/sys/module')/driver/'parameters/nested'
        if path.is_file() and os.access(path,os.R_OK):
            print(driver,'nested flag',path.read_text().strip(),flush=True)
    with tempfile.TemporaryDirectory(prefix='syrinx-test-',dir='/tmp') as location:
        folder=Path(location)
        images = {side: build(folder, side) for side in "AB"}
        print('Both images built',flush=True)
        if not args.build_only:
            for target in "BA":
                test(folder, images, target)
    signal.alarm(0)
    print('Temporary folder removed',not folder.exists())

if __name__=='__main__':
    main()
