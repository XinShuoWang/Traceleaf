"""One inventory per publish attempt, shared by manifest, staging and search."""

from utils import filesystem as fs
from .scope import managed_page
from .validation import safe


class ChangeSet:
    def __init__(self, paths):
        self.paths = paths
        self.reset()

    def reset(self):
        self._stamps = {}
        self._pages = None
        self._external = set()
        self.added = set()
        self.modified = set()
        self.removed = set()

    def fingerprint(self, path):
        if path.suffix != ".md":
            return fs.stamp(path)
        if path not in self._stamps:
            self._stamps[path] = fs.stamp(path)
        return self._stamps[path]

    def remember(self, path, value):
        if path.suffix == ".md":
            self._stamps[path] = value
            if self._pages is not None:
                self._pages[path] = value

    def write(self, path, data):
        if fs.write(path, data):
            self.forget(path)

    def forget(self, path):
        if path.suffix == ".md":
            self._stamps.pop(path, None)
            self._pages = None

    def external_changes(self, root):
        # An upstream exporter writes without going through our atomic writer.
        self._external.add(root)
        self._pages = None

    def inventory(self):
        if self._pages is None:
            if self._external:
                self._stamps = {
                    p: v
                    for p, v in self._stamps.items()
                    if not any(p.is_relative_to(root) for root in self._external)
                }
                self._external.clear()
            self._pages = {
                p: self.fingerprint(p)
                for folder in (self.paths.local, self.paths.shared)
                for p in fs.files(safe(folder))
                if managed_page(self.paths, p)
            }
        return self._pages

    def compare(self, previous):
        current = self.inventory()
        self.added = current.keys() - previous.keys()
        self.removed = previous.keys() - current.keys()
        self.modified = {
            p for p, value in current.items() if p in previous and previous[p] != value
        }

    def changed_pages(self, root):
        return sorted(p for p in self.added | self.modified if p.is_relative_to(root))
