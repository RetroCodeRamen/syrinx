# SYRINX development queue

The current priority is a usable first boot and a repeatable nested VM demonstration. Keep this queue current. Break larger steps into increments that can be built and tested individually.

- [x] S00 — Seed the native console experiment, pure boot selection, UI concept and two-guest check. Provide a reproducible local build.
- [x] S01 — Persist the boot journal in an explicit application state directory. Add a versioned format, atomic writes, reload tests and safe recovery to Setup for missing, invalid or interrupted state. Never default tests to the user's home directory.
- [x] S02 — Connect the journal to a tested lifecycle controller. Handle desktop selection, shutdown snapshot, pending launch, confirmation, timeout and manual retry. Exclude background NAS services. Prove restart across independent processes.
- [x] S03a — Verify both last-active choices with fresh supervisors, live QMP status and disposable KVM images. Keep Setup recovery available after focus persistence errors.
- [x] S03b — Native Qt Setup offers a starter and a named machine form with two disposable images. Private definitions survive reopening. Verify last-active cold start and keyboard echo in a single KVM text tab.
- [x] S04a — Switch two simultaneous KVM text tabs in Qt. Verify focused input, Setup return, isolation after guest failure and last-active cold boot with offscreen widgets.
- [x] S04b.1 — Hide and reconnect live text tabs without restarting guests. Recover the startup choice after an interrupted launch and preserve damaged history before a confirmed reset.
- [x] S04b.2 — Paint real VGA frames from both BIOS guests in resizable Qt tabs. Verify image changes, reconnect, Shift+F7 and input isolation offscreen.
- [x] S04b.3 — Refresh visible VGA mode 13h pixels independently of text memory. Test timer-driven bands, hidden-tab idle behavior, reconnect and text restoration on KVM with offscreen Qt.
- [ ] S04b.4 — On a physical desktop, validate held modifier release, focus, emergency return, guest failure, hide and reconnect. Check available dependencies before requesting installs. Continue S05 independently while physical tests are pending.
- [x] S05 — Boot a temporary Linux initramfs in an isolated KVM VM and verify two simultaneous nested KVM guests. Confirm both cold starts, reconnects and 200 alternating QMP deliveries. Tested on Intel with Ubuntu runtime files.
- [x] S05a — Boot the same archive with VMX hidden and require the expected Intel KVM driver failure and shutdown.
- [ ] S06 — Exercise a real Linux guest, then Windows with authorized media. Test virtual displays, audio, resize, input latency and memory usage. Keep the host lightweight.
- [ ] S07 — Create a private virtual NAS with per-guest access. Test read-only, denied access and recovery with synthetic data.
- [ ] S08 — Plan hardware qualification on an Intel laptop when available. Test GPU assignment, Windows frame capture and HDMI on a hybrid-graphics PC only after separate approval. Require a verified backup and trial restore before considering migration.
- [ ] Later — Linux containers, supported GPU partition profiles and a PCem-style emulator adapter.
