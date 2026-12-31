# SYRINX · The long way to a short tab bar

[Back to the workbench](README.md) · [Interface mockups](README.md#a-tour-of-the-workstation) · [Run the lab](README.md#native-setup)

The first machine I want to replace is my own. Each phase ends with a hands-on test before the next one starts. The order matters more than a release date.

## 01 · Boot and core interface — in progress

**Standard VM** comes first. Pick a name, virtual CPUs, memory, disk, installer ISO, boot order and display. Choose BIOS or UEFI where supported. Keep the host strip visible above the guest, pin Control Plane on the left and put quick controls in a right-side Inspector. Reserve the right Ctrl and Alt keys for the host. The planned escape is **Right Ctrl + Right Alt + Esc**, even if a guest hangs.

**Hands-on test** — Boot the standalone host from a separate external SSD. Install Linux in a VM, save a file, power down, change its memory and boot from its virtual disk. Confirm the file survived and the keyboard and mouse can always return to the host.

## 02 · Multiple desktops and recovery

One tab per machine, a scrollable strip and an overflow menu. Capacity depends on available resources. Closing a tab defaults to running headless, with pause or shutdown available per machine. The window and the guests have independent lifetimes.

**Hands-on test** — Leave an unsaved note in one Linux VM and a counter in another. Hide and reopen tabs, restart the shell and check that the note is intact and the counter advanced.

## 03 · Audio, USB and shared files

Choose host defaults or dedicated audio devices for each machine. Disconnect audio on tab close unless explicitly kept alive. Add USB assignment, networking, guest-agent status, directional clipboard and drag-and-drop permissions, virtiofs shares, snapshots and copy-on-write clones.

**Hands-on test** — Move a USB controller between guests, verify which mic is live and restore a clone without touching its original.

## 04 · Haiku, Windows and GPU passthrough

Start with Haiku, then Windows 11 on virtual graphics. Check device isolation, laptop display routing, reset support and a recovery display before testing VFIO. The target is an Intel Iris Xe host and a Windows guest with a dedicated RTX 3050 Ti.

**Hands-on test** — Save files in both systems. Where hardware supports it, restart an accelerated Windows guest and verify that the host retains its own display and escape shortcut.

## 05 · Focus-aware memory

Keep a host reserve and a minimum for each guest. After 3–5 seconds of focus, lend only memory that has actually become available. Keep Windows allocations static unless explicitly enabled with a supported driver.

**Hands-on test** — Switch rapidly, then stay in one tab. Watch the memory budget while a background build keeps running.

## 06 · Everyday laptop

Wi-Fi, battery reporting, sleep and resume, an installer, rollback updates and recovery media.

**Hands-on test** — Close the lid, resume on battery and reconnect. On a disposable installation, roll back an update and open the same guest files.

## 07 · Back to the beige box

Explore PCem integration for 386, 486 and Pentium-era hardware, from DOS and Windows 3.1 to later Windows releases on compatible backends. Keep ROMs and installation media private. Other goals include FreeBSD, experimental operating systems, a virtual NAS, Linux containers and GPU partitioning on supported hardware.

**Hands-on test** — Run a vintage desktop next to a modern one. Check the sound, change tabs, reboot the old machine and see whether the other one even notices.
