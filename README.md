<p align="center">
  <img src="assets/syrinx.png" width="210" alt="SYRINX Desktop Hypervisor">
</p>

# SYRINX

**One computer. A whole computer room.**

SYRINX is a **workstation-first, bare-metal hypervisor** I’m building at [Retro Code Ramen](https://github.com/RetroCodeRamen). The goal is to boot straight into a native tabbed workspace. A small Linux host manages the hardware. Each desktop runs in its own VM, and switching computers is as easy as switching tabs.

[The story](#why-im-building-syrinx) · [Try the lab](#native-setup) · [See the mockups](#a-tour-of-the-workstation) · [Roadmap](#roadmap) · [Run the tests](#run-the-tests)

> [!NOTE]
> **On the bench now** — Two real KVM test guests, live VGA graphics and a clickable browser demo. The demo is a simulation. The lab boots disposable BIOS images. A persistent Linux desktop and a standalone installer are still ahead.

![Design mockup of a KDE guest filling the screen below a narrow strip of machine tabs and host controls](docs/workstation/active.jpg)

*Design mockup · A Linux desktop in the foreground. The other machines get a tab each. Everything below the strip belongs to the guest.*

## Why I’m building SYRINX

Back in the early 2000s, when I was 15, I had VMware 3 running on my Windows XP box. I networked a handful of virtual machines with a few other physical computers I had around.

Why? Just because I could.

What blew my mind was that some of the computers on that network were sitting in the room with me, and a bunch of them were sitting inside one of those computers. I’ve been hooked ever since.

Eventually, virtualization became part of my day job. Over the years I’ve worked with VMware ESXi, Hyper-V, Proxmox, VirtualBox and KVM. And when I want to spend an evening with a computer from the ’90s, there’s PCem.

After I set up my home server, I kept thinking about the machine on my desk. I liked having the hypervisor in charge of the hardware, and I liked how easy it was to fire up a VM in VirtualBox. What would it feel like to put those two ideas together and design the whole thing around the person sitting at the keyboard?

**Enter SYRINX.**

I want to open my laptop and land right back in the desktop I was using. Leave a build running in Linux, switch to Windows, then pop over to a beige Pentium with a Voodoo card. Plug in a gamepad and give it to the machine I’m looking at. Close a tab, come back after dinner and find my work right where I left it.

At 15, I built a network just because I could. This time I’m building the computer I want to use every day.

## A tour of the workstation

These are the interface goals. Click any mockup to see it at full size.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/workstation/inspector.jpg"><img src="docs/workstation/inspector.jpg" width="100%" alt="VM Inspector open on the right over a running Linux desktop"></a>
      <br><strong>VM Inspector</strong><br>Pass a USB controller to a guest, change its audio output or take a snapshot without leaving the desktop.
    </td>
    <td width="50%" valign="top">
      <a href="docs/workstation/control-plane.jpg"><img src="docs/workstation/control-plane.jpg" width="100%" alt="Control Plane with host graphs, running machines, PCI devices and storage pools"></a>
      <br><strong>Control Plane</strong><br>Find a hidden machine, see where the RAM went and check which guest has the graphics card.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/workstation/stopped.jpg"><img src="docs/workstation/stopped.jpg" width="100%" alt="Powered-off Windows machine with Boot, Restore Snapshot and settings"></a>
      <br><strong>Before you boot</strong><br>Check the CPU, memory and disk. Boot the machine, restore a snapshot or change its settings.
    </td>
    <td width="50%" valign="top">
      <a href="docs/workstation/stopped-alt.jpg"><img src="docs/workstation/stopped-alt.jpg" width="100%" alt="Windowed launch card with a stopped Windows machine and a running Linux tab"></a>
      <br><strong>Same desk, different machines</strong><br>In this windowed layout, Windows is off and Linux is still running one tab over.
    </td>
  </tr>
</table>

**The idea behind the tabs** is simple. Closing one should tuck the machine away by default. Bring it back with **Ctrl+Shift+T** and the same half-written document should still be there. Shutdown and removal are separate choices. Keep as many machines as storage allows and run as many as the hardware can handle.

## Roadmap

| Phase | What I want to be able to do |
| --- | --- |
| **01 · Standard VM — in progress** | Boot SYRINX from an external SSD, install Linux from an ISO, change CPU and RAM, then reboot and find my files where I left them. |
| **02 · Multiple desktops** | Run two Linux desktops, hide or restore tabs and restart the interface without losing either session. |
| **03 · Sound, devices and files** | Route a mic, attach USB devices, control clipboard access, share a folder, clone a clean install and roll back a snapshot. |
| **04 · Haiku and Windows** | Boot Haiku and Windows 11 with virtual graphics, then test a dedicated GPU for Windows while the host keeps its own display. |
| **05 · Memory on demand** | Let the active machine borrow spare RAM while background jobs keep their minimum. |
| **06 · Everyday laptop** | Close the lid, wake up, reconnect to Wi-Fi and recover from a bad update. |
| **07 · The beige years** | Explore PCem hardware profiles, Windows 3.1 through XP, FreeBSD and more experimental guests. Bring your own ROMs. |

[Full roadmap and hands-on tests](ROADMAP.md)

## Try the desktop concept

Open [the browser prototype](prototype/SYRINX.html) from a local checkout. Choose **Try Linux and Windows together**, edit `Handoff.txt` in one tab and open it in the other. Try pausing a machine or restarting. Reloading the page clears the simulation.

## What works today

| Component | What it demonstrates |
| --- | --- |
| [Lifecycle controller](lifecycle.py) and [journal](journal_store.py) | Remember the focused desktop, exclude services and recover to Setup after an interrupted launch. Retry reconnects if the guest is already running. |
| [Two-guest test](tools/syrinx-vm-check.py) | Run two 100-key sequences on small BIOS guests, checking both screens after every key. Fresh supervisors recover the last selected guest, first B and then A, for both reconnect and cold start. |
| [Native Setup](native_setup.py) | Show actual VGA output from two offline BIOS guests in resizable Qt tabs. Hide and reconnect a tab while its guest keeps running. |
| [Native console experiment](lab/) | A GTK and SPICE implementation for testing tab focus. Graphical switching still needs live validation. |

## Native Setup

Run `make setup` from a graphical Linux desktop with PyQt5, QEMU and KVM. The **Setup** tab offers **Starter A** or a new machine with a name and a choice of two bundled keyboard test images. Start a machine and type lowercase letters, digits or spaces in its tab. Each tab shows QEMU's VGA pixels scaled to fit the window.

Press **F2** in either guest to switch to a 320×200 VGA demo. Red and blue bands swap about once a second without typing. Press **F2** again to return to the same text and cursor. You can also hide and reconnect the guest during the demo.

The lab checks for changed text cells or graphics pixels before requesting a full frame. Background tabs skip graphics sampling until you select them again. This supports the two bundled BIOS modes. Palette-only changes and general desktop video still need a different display path.

Press **F7** (also works with Shift held) for Setup and create a second machine while the first keeps running. Click a tab or press **F8** and **F9** for the first and second guest tabs. Only the visible, focused tab receives input. Repeated keys and modifier chords stay out of the guests. Each guest uses 64 MiB, one vCPU and no network.

In Setup, select a running machine to show its tab, hide it or stop the guest. Hiding a tab disconnects the display and keeps the guest running in its slot. After a hide or a display error, select that machine and click **Reconnect to guest** to pick up where you left off.

Closing the window stops both guests, including hidden ones. The next launch cold-boots only the last active machine that was still running. If a second launch is interrupted, explicitly choose the surviving guest from Setup to make it the next startup choice. Switching tabs alone leaves the interrupted launch pending.

If boot history is damaged, Setup blocks new machine creation and offers **Reset damaged boot history**. Confirm to move the original file into a private `invalid-*` backup directory alongside the machine inventory. This preserves saved machines and clears the startup choice. To skip automatic startup, run `/usr/bin/python3 -B native_setup.py --state .state/native-lab --setup`.

Machine definitions and boot history stay in the private `.state/native-lab` directory. Guest memory and typed text are disposable. Only the two known lab images are accepted. Full desktop graphics and system installation media are future work.

## Run the tests

Use a normal account on x86-64 Linux. The basic checks require GNU Make, GNU binutils, Python 3.10 or newer at /usr/bin/python3 and Node.js 18 or newer.

```sh
git clone https://github.com/RetroCodeRamen/syrinx.git
cd syrinx
make check
```

When PyQt5 is available, the checks also exercise Setup offscreen. Live tests exercise two simultaneous KVM consoles, compare the scaled Qt output with guest pixels, check both screens after switches, verify the surviving guest after a background exit and reopen the last active machine in a fresh window.

For the live headless test, install QEMU for x86 with SeaBIOS and ensure your account has KVM access. Run `make verify`. The two network-disabled guests use 64 MiB each and temporary read-only boot images. A passing run verifies input through QEMU's monitor. Graphical focus and nested virtualization are separate tests.

To experiment with native tabs, use a graphical session with GTK 3, PyGObject, QEMU SPICE support and the SPICE GTK and GLib introspection bindings. Run `make -C lab run`. Type in guest A, press F9, type in B, then return with F8. Exiting discards both test guests.

## Run the nested KVM lab

`make nested` builds a disposable Linux initramfs inside the checkout. It boots an offline 640 MiB, two-vCPU outer VM. Inside that VM, an unprivileged process runs the same two-guest test through the guest's own KVM device. Each inner QEMU instance must confirm acceleration over QMP. The test checks both screens after every key, then exercises reconnect and cold boot for each target. Focus is simulated. There is no graphical shell in this image.

This optional target currently uses the Ubuntu x86-64 package layout and Intel nested virtualization. Run as an ordinary user with KVM access. You need a trusted, readable Linux bzImage with matching installed Zstandard-compressed irqbypass, kvm and kvm-intel modules, static BusyBox with insmod, setpriv, cpio, zstd, binutils, the distribution's Python 3 runtime, QEMU and SeaBIOS. Choose a kernel with initramfs, devtmpfs and serial console support. Keep the kernel outside version control.

```sh
KERNEL=/path/to/vmlinuz KERNEL_RELEASE=matching-module-version make nested
```

Replace both values with the kernel path and its exact release under `/lib/modules`. The target assembles a fresh filesystem from local runtime files. It loads modules only inside the temporary VM and exposes no host disks, shared directories or network devices. Two sequential boots each have a 75-second timeout. The first deliberately hides VMX and must report that Intel KVM is unavailable. The second must complete the inner lab with acceleration. The build tree and archive are removed on exit. A successful run ends with `PASS nested KVM and cleanup`.

## Pull up a chair

If you try the lab, [tell me what happened](https://github.com/RetroCodeRamen/syrinx/issues). Include your CPU, Linux distribution, the command you ran and where things got weird. Leave out personal files, credentials, ROMs and disk images.

---

The one feature still up for debate is whether switching tabs should make the *clunk* of a beige mechanical KVM switch.

**Retro Code Ramen** 🍜
