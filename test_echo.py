import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('vm_test', ROOT/'tools'/'syrinx-vm-check.py')
vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm)


class EvidenceTests(unittest.TestCase):
    def test_banner_is_not_the_first_key(self):
        banner = 'Switch tabs. Closing the lab discards it.    '
        with patch.object(vm, 'text_screen', side_effect=[banner, banner, banner+'a']) as read:
            self.assertEqual(vm.wait_for(None,None,'a'), banner+'a')
            self.assertEqual(read.call_count,3)

    def test_empty_console_needs_complete_banner(self):
        banner = 'Closing the lab discards it.'
        with patch.object(vm,'text_screen', side_effect=['',banner+'b',banner]):
            self.assertEqual(vm.wait_for(None,None,''), banner)

    def test_kvm_required(self):
        with self.assertRaisesRegex(RuntimeError, 'KVM'):
            vm.require_kvm(lambda name: {'enabled': False})

    def test_live_inventory_blocks_stopped_cpu_and_missing_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "B.img"
            images = {"B": image}
            self.assertFalse(vm.inventory(images, {})["B"].ready)
            image.touch()
            self.assertEqual(vm.inventory(images, {})["B"].state, "off")

            def paused(command):
                self.assertEqual(command, "query-status")
                return {"running": False, "status": "paused"}

            observed = vm.inventory(images, {"B": paused})
            self.assertEqual(observed["B"].state, "unavailable")
            store = vm.JournalStore(Path(tmp))
            c = vm.Lifecycle(store)
            attempt = c.select("B", vm.inventory(images, {}))
            self.assertFalse(c.confirm(attempt, observed["B"], console_ready=True))
            self.assertEqual(store.load().pending, "B")
            self.assertIsNone(vm.Lifecycle(store).select("B", observed))
            with self.assertRaises(BrokenPipeError):
                vm.inventory(images, {"B": Mock(side_effect=BrokenPipeError)})

    def test_wrong_guest_banner_cannot_confirm_restore(self):
        with patch.object(vm, "wait_for", return_value="GUEST A"):
            with self.assertRaisesRegex(RuntimeError, "Unexpected guest"):
                vm.ready_screen(None, None, "B", "")

    def test_policy_across_fresh_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            def run(code):
                prefix = ('from boot import Journal, Desktop; from journal_store import JournalStore; '
                          'import sys; s=JournalStore(sys.argv[1]); d=Desktop("linux"); ')
                return subprocess.check_output([sys.executable, '-B', '-c', prefix + code,temp],
                                               cwd=ROOT,text=True).strip()
            plan = 'print(s.startup({"linux":d})[1])'
            self.assertEqual(run(plan), 'setup')
            run('s.save(Journal().focus(d))')
            self.assertEqual(run(plan), 'launch')
            self.assertEqual(run(plan), 'pending-launch')
            run('s.save(s.load().confirmed(d))')
            self.assertEqual(run(plan), 'launch')
            (Path(temp)/'boot.json').write_bytes(b'{')
            self.assertEqual(run(plan), 'invalid-journal')
