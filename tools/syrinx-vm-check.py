#!/usr/bin/env python3
"""SYRINX VM test. Run with python3. Use --build-only to skip QEMU."""
import argparse
from contextlib import ExitStack
import json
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

def confirm_live(controller, request, call, folder, expected):
    screen = wait_for(call, folder, expected)
    check("GUEST " + request.uuid in screen, "Unexpected desktop after restore")
    check(call("query-status")["running"], "Restored VM not running")
    check(controller.confirm(request, Desktop(request.uuid), console_ready=True),
          "Could not confirm the live console")


def test(folder,images):
    store = JournalStore(folder/"state")
    controller = Lifecycle(store)
    offline = {img.stem: Desktop(img.stem, state="off") for img in images}
    check(controller.startup(offline) is None and controller.reason == "setup",
          "First boot must open Setup")
    with ExitStack() as stack:
        consoles = [launch(stack,folder,img) for img in images]
        for label,call in zip('AB',consoles):
            screen=wait_for(call,folder,'')
            check('GUEST '+label in screen,'Wrong console')
            check(controller.focus(Desktop(label)), 'Could not record guest focus')
            print('Booted guest',label,'Intel VMX exposed:', 'VMX Y' in screen,flush=True)
        expected=['','']
        for turn in range(100):
            target=turn%2
            char='ab'[target]
            consoles[target]('send-key',keys=[{'type':'qcode','data':char}],**{'hold-time':12})
            expected[target]+=char
            time.sleep(.022)
            for i,call in enumerate(consoles):
                screen=wait_for(call,folder,expected[i])
                typed=screen.split('Closing the lab discards it.')[-1].strip()
                check(typed==expected[i],f'Input mismatch on turn {turn+1}, console {i}')
        print('PASS 100 alternating QMP key deliveries, both consoles checked after each')
        for label,call in zip('AB',consoles):
            frame=folder/(label+'.ppm')
            call('screendump',filename=str(frame))
            with frame.open('rb') as f:
                check(f.readline().strip()==b'P6','Missing video frame')
                width,height=map(int,f.readline().split())
                check(width>0 and height>0 and frame.stat().st_size>=width*height*3,'Short frame')
            check(call('query-status')['running'],'Guest stopped early')
            print(label,'frame',width,height,'running',flush=True)
        # Simulate the foreground choice with both real guests still running.
        # The last QMP key went to B. Select A independently of key routing.
        running = {key: Desktop(key) for key in offline}
        check(controller.focus(running["A"]), "Could not select A")
        resumed = Lifecycle(store)
        request = resumed.startup(running)
        check(request and (request.uuid, request.action) == ("A", "reconnect"),
              "A running guest must be reconnected")
        confirm_live(resumed, request, consoles[0], folder, expected[0])
        check(resumed.before_shutdown(running), "Shutdown snapshot failed")
    print('Both guest processes reaped')

    # Restart only the selected guest from its disposable floppy.
    cold = Lifecycle(JournalStore(folder/"state"))
    request = cold.startup(offline)
    check(request and (request.uuid, request.action) == ("A", "launch"),
          "Cold restart selected the wrong guest")
    check(store.load().pending == "A", "Missing pre-launch recovery guard")
    with ExitStack() as stack:
        image = next(img for img in images if img.stem == request.uuid)
        call = launch(stack, folder, image)
        confirm_live(cold, request, call, folder, "")
        check(store.load().pending is None, "Recovery guard still armed")
    print("PASS simulated focus, live KVM reconnect check and cold boot of A")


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
        images=[build(folder,side) for side in 'AB']
        print('Both images built',flush=True)
        if not args.build_only:
            test(folder,images)
    signal.alarm(0)
    print('Temporary folder removed',not folder.exists())

if __name__=='__main__':
    main()
