"""Single-writer desktop lifecycle for a supervisor with an event loop.

Dispatch each returned attempt once. Pass that same object back with console
events and poll tick() while waiting. Only the adapter touches VM processes.
"""
from dataclasses import dataclass, replace
from math import isfinite
from time import monotonic

from boot import Desktop, Journal
from journal_store import InvalidJournal, JournalStore


@dataclass(frozen=True, eq=False)
class Attempt:
    uuid: str
    action: str
    deadline: float


def eligible(inventory):
    # Reject ambiguous/transitional states instead of dispatching a second VM.
    return {key: vm for key, vm in inventory.items()
            if key == vm.uuid and vm.kind == "vm" and vm.ready
            and vm.state in ("off", "running")}


class Lifecycle:
    def __init__(self, store: JournalStore, *, clock=monotonic, timeout=30):
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("Timeout must be finite and positive")
        self.store = store
        self.clock = clock
        self.timeout = timeout
        self.active = None
        self.reason = "setup"
        self._started = False

    def _setup(self, reason):
        self.active = None
        self.reason = reason

    def _dispatch(self, vm):
        action = "reconnect" if vm.state == "running" else "launch"
        self.active = Attempt(vm.uuid, action, self.clock() + self.timeout)
        self.reason = action
        return self.active

    def startup(self, inventory, *, force_setup=False):
        """At most one automatic dispatch per supervisor lifetime."""
        if self._started:
            return None
        self._started = True
        ready = eligible(inventory)
        target, reason = self.store.startup(ready, force_setup=force_setup)
        if target is None:
            self._setup(reason)
            return None
        return self._dispatch(ready[target])

    def select(self, uuid, inventory):
        """Explicit user choice from Setup, including retry after a timeout.

        Recheck the live inventory. A guest that finished booting in the
        background only needs a connection to its console.
        """
        if self.active is not None:
            return None
        self._started = True
        vm = eligible(inventory).get(uuid)
        if vm is None:
            self._setup("unavailable")
            return None
        try:
            journal = self.store.load()
            order = (uuid,) + tuple(key for key in journal.recent if key != uuid)
            self.store.save(Journal(order, pending=uuid))
        except InvalidJournal:
            self._setup("invalid-journal")
            return None
        except OSError:
            self._setup("storage-error")
            return None
        return self._dispatch(vm)

    def tick(self):
        """Return True once when the deadline expires. Keep the disk guard."""
        if self.active is not None and self.clock() >= self.active.deadline:
            self._setup("timeout")
            return True
        return False

    def failed(self, attempt: Attempt):
        if self.active is not None and attempt is self.active:
            self._setup("launch-failed")

    def confirm(self, attempt: Attempt, vm: Desktop, *, console_ready: bool):
        """Ignore late events even if a retry targets the very same desktop."""
        if self.active is None or attempt is not self.active or self.tick():
            return False
        if not console_ready or vm.uuid != attempt.uuid:
            return False
        try:
            journal = self.store.load()
            if journal.pending != attempt.uuid:
                self._setup("journal-changed")
                return False
            confirmed = journal.confirmed(vm)
            if confirmed.pending is not None:
                return False
            self.store.save(confirmed)
        except InvalidJournal:
            self._setup("invalid-journal")
            return False
        except OSError:
            self._setup("storage-error")
            return False
        self.active = None
        self.reason = "connected"
        return True

    def focus(self, vm: Desktop):
        """Record actual foreground changes between already connected consoles."""
        if self.active is not None:
            return False
        try:
            state = self.store.load()
            if state.pending is not None:
                return False
            updated = state.focus(vm)
            if updated == state:
                return False
            self.store.save(updated)
        except InvalidJournal:
            self._setup("invalid-journal")
            return False
        except OSError:
            self._setup("storage-error")
            return False
        self.reason = "connected"
        return True

    def before_shutdown(self, inventory):
        """Call before stopping guests. Propagate IO errors to the supervisor.

        Failed or outstanding attempts must still require manual recovery on
        the next boot, even when the failed guest is no longer in inventory.
        """
        state = self.store.load()
        if self.active is not None or state.pending is not None:
            return False
        matching = {key: vm for key, vm in inventory.items() if key == vm.uuid}
        self.store.save(state.before_shutdown(matching))
        return True
