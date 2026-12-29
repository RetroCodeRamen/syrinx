# SYRINX development queue

The current priority is a usable first boot and a repeatable nested VM demonstration. Keep this queue current. Break larger steps into increments that can be built and tested individually.

- [x] S00 — Seed the native console experiment, pure boot selection, UI concept and two-guest check. Provide a reproducible local build.
- [x] S01 — Persist the boot journal in an explicit application state directory. Add a versioned format, atomic writes, reload tests and safe recovery to Setup for missing, invalid or interrupted state. Never default tests to the user's home directory.
- [x] S02 — Connect the journal to a tested lifecycle controller. Handle desktop selection, shutdown snapshot, pending launch, confirmation, timeout and manual retry. Exclude background NAS services. Prove restart across independent processes.
- [x] S03a — Verify both last-active choices with fresh supervisors, live QMP status and disposable KVM images. Keep Setup recovery available after focus persistence errors.
- [ ] S03b — Build a small native setup flow with an existing-image choice and a new-machine wizard. Use a private machine inventory and disposable test templates. Verify last-active selection. Keep the offline HTML concept as a reference.
- [ ] S04 — Connect two live guest consoles to the shell. Test focus, held modifiers, emergency return to Setup, tab hiding, guest failure and reconnect. Identify local dependencies before asking to install anything.
- [ ] S05 — Build a minimal Linux/KVM host image in project-local output. Boot it in an isolated outer VM. Confirm inner KVM acceleration and repeat the two-guest test inside it. A VMX flag alone is insufficient.
- [ ] S06 — Exercise a real Linux guest, then Windows with authorized media. Test virtual displays, audio, resize, input latency and memory usage. Keep the host lightweight.
- [ ] S07 — Create a private virtual NAS with per-guest access. Test read-only, denied access and recovery with synthetic data.
- [ ] S08 — Plan hardware qualification on an Intel laptop when available. Test GPU assignment, Windows frame capture and HDMI on a hybrid-graphics PC only after separate approval. Require a verified backup and trial restore before considering migration.
- [ ] Later — Linux containers, supported GPU partition profiles and a PCem-style emulator adapter.
