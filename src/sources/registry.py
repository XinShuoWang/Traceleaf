"""One registry supplies probes, record declarations, and result routing."""

from archive.records import RecordRules
from search.provenance import generic


class Registry:
    def __init__(self, specs):
        self.rules = RecordRules()
        self.specs = {}
        self._resolvers = {}
        for spec in specs:
            prefix = tuple(spec.records.folder.split("/"))
            if spec.name in self.specs or prefix in self._resolvers:
                raise ValueError(f"重复的来源或归档目录 {spec.name}")
            spec.records.register(self.rules)
            self.specs[spec.name] = spec
            self._resolvers[prefix] = spec.provenance

    def resolver(self, parts):
        # More specific declarations override the format for a whole subtree.
        for n in range(len(parts) - 1, 0, -1):
            if parts[:n] in self._resolvers:
                return self._resolvers[parts[:n]]
        return generic

    def collectors(self):
        return (s for s in self.specs.values() if s.collector is not None)

    def detected(self, report=None):
        result = []
        for spec in self.collectors():
            try:
                if spec.collector.available():
                    result.append(spec.name)
            except Exception as exc:
                if report is not None:
                    report(spec.name, exc)
        return result
