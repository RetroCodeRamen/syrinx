"""Private inventory for the offline Setup lab. Never accepts guest paths."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

from boot import Desktop
from journal_store import atomic_write

# Only the two floppy images assembled from lab/guest.S are eligible.
TEMPLATES = {
    "A": ("1.img", "a2ab5ea1a6be2dfd4bdfe38d80b79f24a234cfc4479545dbfea61f4ee42017c2"),
    "B": ("2.img", "dc82eb30070395c71920bcbb39d36ac84d3691f2847c4c5b7c55ef7d53d93782"),
}


def media(template):
    name, digest = TEMPLATES[template]
    path = Path(__file__).resolve().parent / "lab" / name
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Expected a regular lab image")
    with path.open("rb") as source:
        data = source.read(1474561)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Lab image mismatch")
    return data


@contextmanager
def private_state(directory):
    """Hold the single-writer lock for the entire window lifetime."""
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Use a private state directory owned by this user")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for name in ("boot.json", "machines.json"):
            try:
                entry = (directory / name).lstat()
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.getuid()
                    or entry.st_nlink != 1 or entry.st_mode & 0o077):
                raise ValueError("Unsafe state file")
        yield directory
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Machine:
    uid: str
    name: str
    template: str


STARTER = Machine("starter", "Starter A", "A")


def validated(entries):
    result = {STARTER.uid: STARTER}
    names = {STARTER.name.casefold()}
    for item in entries:
        if (type(item.uid) is not str or uuid.UUID(item.uid).hex != item.uid
                or item.uid in result or type(item.template) is not str
                or item.template not in TEMPLATES):
            raise ValueError("Invalid machine definition")
        name = item.name
        if (type(name) is not str or name != name.strip() or not name.isprintable()
                or not 1 <= len(name) <= 32 or name.casefold() in names):
            raise ValueError("Choose a unique name of 1 to 32 printable characters")
        names.add(name.casefold())
        result[item.uid] = item
    return result


class Machines:
    limit = 65536

    def __init__(self, directory):
        self.path = directory / "machines.json"
        try:
            with self.path.open("rb") as source:
                raw = source.read(self.limit + 1)
        except FileNotFoundError:
            self.items = validated([])
            return
        if len(raw) > self.limit:
            raise ValueError("Inventory too large")
        try:
            doc = json.loads(raw.decode("utf8"))
            if (type(doc) is not dict or set(doc) != {"version", "machines"}
                    or type(doc["version"]) is not int or doc["version"] != 1
                    or type(doc["machines"]) is not list):
                raise ValueError
            self.items = validated(Machine(**row) for row in doc["machines"])
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("Invalid inventory. Original file preserved.") from exc

    def create(self, name, template):
        item = Machine(uuid.uuid4().hex, name.strip(), template)
        rows = [m for m in self.items.values() if m != STARTER] + [item]
        updated = validated(rows)
        data = json.dumps({"version": 1, "machines": [asdict(m) for m in rows]}).encode()
        if len(data) > self.limit:
            raise ValueError("Inventory full")
        atomic_write(self.path, data)
        self.items = updated
        return item

    def offline(self):
        ready = set()
        for key in TEMPLATES:
            try:
                media(key)
            except (OSError, ValueError):
                continue
            ready.add(key)
        return {uid: Desktop(uid, state="off", ready=m.template in ready)
                for uid, m in self.items.items()}
