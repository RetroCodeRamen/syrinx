from pathlib import Path
import unittest
from unittest.mock import patch
import lab

class Child:
    def __init__(self, argv, **kwargs):
        path = argv[argv.index("-spice")+1].split("addr=")[1].split(",")[0]
        self.socket = Path(path)
        self.socket.touch()
        self.done = False

    def poll(self):
        return 0 if self.done else None

    def terminate(self):
        self.socket.unlink()
        self.done = True

    def wait(self, timeout):
        assert self.done

class TestLab(unittest.TestCase):
    def test_boot_media(self):
        lab.verify_images()
        a,b = [(lab.ROOT/f"{i}.img").read_bytes() for i in (1,2)]
        self.assertEqual(a.replace(b'GUEST A', b'GUEST B'), b)
        self.assertEqual(set(a[512:]), {0})

    def test_argv(self):
        for i in (1,2):
            args = lab.command(i, "/tmp/example")
            self.assertEqual(args[args.index("-nic")+1], "none")
            self.assertEqual(args[args.index("-drive")+1], f"file={i}.img,format=raw,if=floppy,readonly=on")
            self.assertIn("unix=on,addr=/tmp/example,", args[args.index("-spice")+1])
            self.assertNotIn("/dev/", " ".join(args))

    def test_bad_argument(self):
        with self.assertRaises(ValueError):
            lab.command(3,"/tmp/a")
        with self.assertRaises(ValueError):
            lab.command(1,"/tmp/a,port=4444")

    @patch("lab.Path.is_socket", Path.is_file)
    @patch("lab.subprocess.Popen", Child)
    def test_private_sockets_and_cleanup(self):
        with lab.guests() as (paths, children):
            self.assertEqual(len(set(paths)),2)
            self.assertEqual(paths[0].parent.stat().st_mode & 0o777,0o700)
            self.assertTrue(all(s.is_socket() for s in paths))
        self.assertTrue(all(p.done for p in children))
        self.assertFalse(paths[0].parent.exists())

    def test_partial_start_failure(self):
        started=[]
        def start(*args,**kw):
            if started:
                raise OSError("mock startup failure")
            started.append(Child(*args,**kw))
            return started[0]
        with patch("lab.subprocess.Popen",start), self.assertRaises(OSError):
            with lab.guests():
                self.fail("unexpected startup")
        self.assertTrue(started[0].done)

if __name__ == "__main__":
    unittest.main()
