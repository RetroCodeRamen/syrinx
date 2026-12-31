"""Build a temporary Linux initramfs and run the existing KVM lab inside it."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
LAB = ("boot.py", "lifecycle.py", "journal_store.py", "tools/syrinx-vm-check.py")
BINS = ("busybox", "setpriv", "python3", "as", "ld", "qemu-system-x86_64")
MODULES = ("virt/lib/irqbypass", "arch/x86/kvm/kvm", "arch/x86/kvm/kvm-intel")


def inputs(kernel, release):
    if not re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]*", release):
        raise ValueError("Set KERNEL_RELEASE to the matching installed module version")
    if not kernel.is_file() or not os.access(kernel, os.R_OK):
        raise ValueError("Set KERNEL to a readable, trusted x86-64 Linux bzImage")
    with kernel.open("rb") as handle:
        header = handle.read(0x210)
    if header[0x202:0x206] != b"HdrS":
        raise ValueError("Missing Linux boot header")
    return Path("/lib/modules") / release / "kernel"


def copy(root, src, dest=None, mode=0o644):
    path = root / (dest or src).relative_to("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, path)
    path.chmod(mode)


def runtime(root):
    # Use distribution files only. Never copy host configuration or a host initrd.
    binaries = [Path("/usr/bin") / name for name in BINS]
    for binary in binaries:
        copy(root, binary, mode=0o755)
    (root / "bin").symlink_to("usr/bin")
    version = "python%d.%d" % sys.version_info[:2]
    stdlib = Path("/usr/lib") / version
    files = subprocess.check_output(
        ["dpkg-query", "-L", "lib" + version + "-minimal", "lib" + version + "-stdlib"],
        text=True).splitlines()
    extensions = []
    for path in map(Path, files):
        if not path.is_relative_to(stdlib) or path.is_symlink():
            continue
        if path.suffix == ".py":
            copy(root, path)
        elif path.parent == stdlib / "lib-dynload" and path.name.split(".")[0] in {
                "_multiprocessing", "_posixshmem", "_hashlib", "_bz2", "_lzma",
                "_queue", "_contextvars", "_ctypes", "_decimal", "_ssl"}:
            extensions.append(path)
            copy(root, path)
    libraries = set()
    for binary in binaries[1:] + extensions:
        output = subprocess.check_output(["/usr/bin/ldd", binary], text=True,
                                         env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
        if "not found" in output:
            raise ValueError(f"Missing runtime dependency for {binary.name}")
        for path in re.findall(r"(/[^ \t\n]+) \(0x", output):
            if not path.startswith(("/lib/", "/lib64/", "/usr/lib/")):
                raise ValueError("Unexpected library directory")
            libraries.add(Path(path))
    for path in libraries:
        copy(root, path, mode=0o755)
    for path in ("seabios/bios-256k.bin", "seabios/vgabios-stdvga.bin", "qemu/kvmvapic.bin"):
        copy(root, Path("/usr/share") / path)


def build(work, modules):
    root = work / "root"
    root.mkdir()
    for name in ("dev", "proc", "sys", "tmp"):
        (root / name).mkdir()
    runtime(root)
    for module in MODULES:
        src = modules / (module + ".ko.zst")
        with (root / src.stem).open("xb") as target:
            subprocess.run(["zstd", "-dc", src], stdout=target, check=True)
    for name in LAB:
        copy(root, ROOT / name, Path("/lab") / name)
    copy(root, ROOT / "tools/nested-init", Path("/init"), 0o755)
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink() and path.is_dir():
            path.chmod(0o755)
    names = [str(path.relative_to(root)) for path in sorted(root.rglob("*"))]
    archive = work / "lab.cpio"
    with archive.open("xb") as out:
        subprocess.run(["cpio", "--quiet", "-o", "-H", "newc", "--owner=0:0", "--null"],
                       cwd=root, input=("\0".join(names) + "\0").encode(), stdout=out, check=True)
    return archive


def command(kernel, archive, *, mask_vmx=False):
    return ["qemu-system-x86_64", "-no-user-config", "-nodefaults",
            "-machine", "pc,accel=kvm", "-cpu", "host,-vmx" if mask_vmx else "host",
            "-m", "640", "-smp", "2",
            "-nic", "none", "-display", "none", "-monitor", "none", "-serial", "stdio",
            "-no-reboot", "-kernel", str(kernel), "-initrd", str(archive),
            "-append", "console=ttyS0 quiet panic=1 rdinit=/init"]


def verify(output, status):
    # A flag, /dev/kvm or a successful outer boot alone cannot pass this test.
    lines = iter(output.splitlines())
    expected = ["SYRINX outer Linux ready", "SYRINX inner KVM device ready"]
    for target in "BA":
        expected += [
            "A KVM 64 MiB, one vCPU, no NIC",
            "B KVM 64 MiB, one vCPU, no NIC",
            "PASS paused guest kept pending guard",
            "PASS 100 alternating QMP key deliveries, both consoles checked after each",
            "PASS fresh supervisor reconnect " + target,
            "Both guest processes reaped",
            target + " KVM 64 MiB, one vCPU, no NIC",
            "PASS fresh supervisor launch " + target,
            "PASS simulated focus, QMP reconnect decision and cold KVM boot of " + target,
        ]
    expected += ["Temporary folder removed True", "SYRINX nested lab complete"]
    for marker in expected:
        if marker not in lines:
            raise ValueError("Missing nested evidence: " + marker)
    if status:
        raise ValueError("Outer VM exited abnormally")


def verify_masked(output, status):
    markers = [line for line in output.splitlines() if line.startswith("SYRINX ")]
    if status or markers != ["SYRINX outer Linux ready", "SYRINX Intel KVM unavailable",
                             "SYRINX nested lab failed"]:
        raise ValueError("VMX-disabled control did not stop at the Intel KVM driver")


def main():
    if os.geteuid() == 0:
        raise ValueError("Run as an ordinary user")
    kernel = Path(os.environ.get("KERNEL", "")).resolve()
    modules = inputs(kernel, os.environ.get("KERNEL_RELEASE", ""))
    with tempfile.TemporaryDirectory(prefix="syrinx-nested-", dir=ROOT) as directory:
        work = Path(directory)
        archive = build(work, modules)
        print("Temporary initramfs bytes", archive.stat().st_size, flush=True)
        # Boot the same archive twice, sequentially. Only VMX exposure differs.
        for masked in (True, False):
            print("VMX-disabled control" if masked else "Nested guest test", flush=True)
            result = subprocess.run(command(kernel, archive, mask_vmx=masked), cwd=work,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace",
                                    timeout=75)
            print(result.stdout, flush=True)
            if masked:
                verify_masked(result.stdout, result.returncode)
                print("PASS VMX-disabled control")
            else:
                verify(result.stdout, result.returncode)
    print("PASS nested KVM and cleanup")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
