"""Regression checks for the disposable Linux host and nested evidence."""
from pathlib import Path
import tempfile
import unittest

import nested


class NestedLabTests(unittest.TestCase):
    def evidence(self):
        lines = ["SYRINX outer Linux ready", "SYRINX inner KVM device ready"]
        for side in ("B", "A"):
            lines.extend([
                "A KVM 64 MiB, one vCPU, no NIC",
                "B KVM 64 MiB, one vCPU, no NIC",
                "PASS paused guest kept pending guard",
                "PASS 100 alternating QMP key deliveries, both consoles checked after each",
                f"PASS fresh supervisor reconnect {side}",
                "Both guest processes reaped",
                f"{side} KVM 64 MiB, one vCPU, no NIC",
                f"PASS fresh supervisor launch {side}",
                f"PASS simulated focus, QMP reconnect decision and cold KVM boot of {side}",
            ])
        return lines + ["Temporary folder removed True", "SYRINX nested lab complete"]

    def test_requires_every_stage_in_order_and_clean_exit(self):
        lines = self.evidence()
        nested.verify("\r\n".join(lines), 0)
        for i in range(len(lines)):
            with self.subTest(missing=i), self.assertRaises(ValueError):
                nested.verify("\n".join(lines[:i] + lines[i+1:]), 0)
        for messages, code in [(lines[::-1], 0), (lines, 1), (["VMX Y", "/dev/kvm"], 0)]:
            with self.assertRaises(ValueError):
                nested.verify("\n".join(messages), code)

    def test_outer_guest_offline_and_kvm_only(self):
        args = nested.command(Path("/kernel"), Path("/archive"))
        self.assertIn("-nodefaults", args)
        self.assertIn("-no-reboot", args)
        for flag, value in [("-machine", "pc,accel=kvm"), ("-nic", "none"),
                            ("-monitor", "none"), ("-display", "none"),
                            ("-kernel", "/kernel"), ("-initrd", "/archive")]:
            self.assertEqual(args[args.index(flag) + 1], value)
        for flag in ("-drive", "-blockdev", "-netdev", "-virtfs", "-fsdev"):
            self.assertNotIn(flag, args)

    def test_control_requires_specific_driver_failure(self):
        normal = nested.command(Path("/kernel"), Path("/archive"))
        masked = nested.command(Path("/kernel"), Path("/archive"), mask_vmx=True)
        self.assertEqual([(a, b) for a, b in zip(normal, masked) if a != b],
                         [("host", "host,-vmx")])
        log = ("SYRINX outer Linux ready\nSYRINX Intel KVM unavailable\n"
               "SYRINX nested lab failed\n")
        nested.verify_masked(log, 0)
        for output, status in [(log, 1), ("", 0), ("SYRINX nested lab failed", 0),
                               (log + "SYRINX inner KVM device ready", 0),
                               ("\n".join(self.evidence()), 0)]:
            with self.assertRaises(ValueError):
                nested.verify_masked(output, status)

    def test_requires_explicit_kernel_and_module_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            kernel = Path(tmp) / "kernel"
            for data in (b"", b"not a Linux kernel"):
                kernel.write_bytes(data)
                with self.assertRaises(ValueError):
                    nested.inputs(kernel, "6.8-generic")
            kernel.write_bytes(bytes(0x202) + b"HdrS" + bytes(16))
            for release in ("", "../other", "6.8/../../bad", "/lib"):
                with self.assertRaises(ValueError):
                    nested.inputs(kernel, release)
            self.assertEqual(nested.inputs(kernel, "6.8-generic"),
                             Path("/lib/modules/6.8-generic/kernel"))
