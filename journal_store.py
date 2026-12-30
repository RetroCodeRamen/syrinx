"""Single-writer persistence for SYRINX boot selection, scoped to a caller-owned directory."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import tempfile

from boot import Journal


class InvalidJournal(ValueError):
    """Invalid data requires Setup and an explicit choice before replacement."""


def validate(journal):
    keys = journal.recent
    if (not isinstance(keys, tuple) or
            any(type(key) is not str or not key.strip() or len(key) > 128 for key in keys)
            or len(set(keys)) != len(keys)):
        raise InvalidJournal('Invalid recent desktops')
    if journal.pending is not None and journal.pending not in keys:
        raise InvalidJournal('Invalid pending desktop')


class JournalStore:
    """Use one store per authenticated user. IO errors propagate to the controller."""
    limit = 65536

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.path = self.directory / 'boot.json'

    def load(self):
        try:
            with self.path.open('rb') as source:
                data = source.read(self.limit + 1)
        except FileNotFoundError:
            return Journal()
        if len(data) > self.limit:
            raise InvalidJournal('Oversized journal')
        try:
            record = json.loads(data.decode('utf-8'))
        except (ValueError, RecursionError) as exc:
            raise InvalidJournal('Unreadable journal') from exc
        if (not isinstance(record, dict) or set(record) != {'version','recent','pending'}
                or type(record['version']) is not int or record['version'] != 1
                or type(record['recent']) is not list):
            raise InvalidJournal('Unsupported journal structure')
        state = Journal(tuple(record['recent']), record['pending'])
        validate(state)
        return state

    def startup(self, inventory, *, force_setup=False):
        """Return (desktop ID, reason). A failed save always prevents launch."""
        if force_setup:
            return None, 'manual-setup'
        try:
            state = self.load()
            target, updated = state.plan(inventory)
            if not target:
                return None, 'pending-launch' if state.pending else 'setup'
            self.save(updated)
        except InvalidJournal:
            return None, 'invalid-journal'
        except OSError:
            return None, 'storage-error'
        return target, 'launch'

    def quarantine_invalid(self):
        """Under the writer lock, move only invalid history to a private backup."""
        try:
            self.load()
        except InvalidJournal:
            backup = Path(tempfile.mkdtemp(prefix="invalid-", dir=self.directory))
            try:
                self.path.rename(backup / self.path.name)
            except OSError:
                backup.rmdir()
                raise
            return backup
        return None

    def save(self, state):
        validate(state)
        data = json.dumps({'version': 1, **asdict(state)}, allow_nan=False).encode() + b'\n'
        if len(data) > self.limit:
            raise InvalidJournal('Oversized journal')
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(self.path, data)


def atomic_write(path, data):
    """Replace one private state file after flushing its complete contents."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        try:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
            output.close()
            os.replace(temp, path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            temp.unlink(missing_ok=True)
