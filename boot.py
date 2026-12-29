"""Pure boot policy for the future host service. No VM or device operations."""
from dataclasses import dataclass, replace
from typing import Optional

@dataclass(frozen=True)
class Desktop:
    uuid: str
    kind: str = 'vm'
    state: str = 'running'
    ready: bool = True
    # ready means that storage, memory and the selected devices passed preflight.

@dataclass(frozen=True)
class Journal:
    recent: tuple[str, ...] = ()
    pending: Optional[str] = None

    def focus(self, item: Desktop):
        if item.kind != 'vm' or item.state != 'running' or not item.ready:
            return self
        return replace(self, recent=(item.uuid,) + tuple(u for u in self.recent if u != item.uuid))

    def before_shutdown(self, items: dict[str, Desktop]):
        # Run BEFORE the host shuts guests down. Never infer prior state from
        # the post-reboot inventory, where every domain may appear stopped.
        eligible = tuple(u for u in self.recent if u in items
                         and items[u].kind == 'vm' and items[u].state == 'running')
        return replace(self, recent=eligible)

    def plan(self, items: dict[str, Desktop], force_setup=False):
        """Return (desktop UUID or None for Setup, journal to persist before launch)."""
        if force_setup or self.pending is not None or not self.recent:
            return None, self
        target = items.get(self.recent[0])
        if not target or target.kind != 'vm' or not target.ready:
            return None, self
        return target.uuid, replace(self, pending=target.uuid)

    def confirmed(self, item: Desktop):
        if (item.uuid == self.pending and item.kind == 'vm'
                and item.state == 'running' and item.ready):
            return replace(self, pending=None).focus(item)
        return self
