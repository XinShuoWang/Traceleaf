"""The same Markdown roots drive the inventory and the QMD globs."""

import re
from pathlib import Path

from .validation import MACHINE, safe, visible


def roots(paths):
    local = getattr(paths, "page_roots", {"documents", "sessions"})
    shared = getattr(paths, "shared_roots", {"@lark", "@wecom"})
    return local, shared


def managed_page(paths, path: Path) -> bool:
    local, shared = roots(paths)
    own = path.is_relative_to(paths.local)
    rel = path.relative_to(paths.local if own else paths.shared)
    if len(rel.parts) < 2 or path.suffix != ".md" or not visible(rel.as_posix()):
        return False
    name = rel.parts[0]
    return name in local if own else name in shared or bool(re.fullmatch(MACHINE, name))


def collections(paths):
    local, shared = roots(paths)

    def pattern(names):
        return ",".join(f"{name}/**/*.md" for name in sorted(names))

    # Keep QMD and the filesystem inventory on the same machine allowlist.
    foreign = {
        d.name
        for d in safe(paths.shared).iterdir()
        if not d.is_symlink() and d.is_dir() and re.fullmatch(MACHINE, d.name)
    }
    return {
        "local": {"path": str(safe(paths.local)), "pattern": pattern(local)},
        "shared": {"path": str(safe(paths.shared)), "pattern": pattern(shared | foreign)},
    }
