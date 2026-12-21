"""Enforce the import boundaries with only the Python standard library."""

import ast
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def dependencies(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from (item.name for item in node.names)
        if isinstance(node, ast.ImportFrom) and not node.level and node.module:
            yield node.module
            yield from (f"{node.module}.{item.name}" for item in node.names)


class Boundaries(unittest.TestCase):
    def test_dependency_direction(self):
        blocked = {
            "archive": {"core", "sources", "sync", "storage", "search", "commands"},
            "storage": {"core", "sources", "sync", "search", "commands"},
            "sync": {"core", "sources", "search", "commands", "storage.git", "storage.s3", "boto3", "botocore", "subprocess"},
            "sources": {"sync", "storage", "core", "commands", "search.qmd"},
            "core": {"sources", "storage", "sync", "search.qmd", "commands", "markitdown"},
            "search": {"sources", "sync", "storage", "commands"},
        }
        for package, excluded in blocked.items():
            for path in (SRC / package).rglob("*.py"):
                for dep in dependencies(path):
                    for prefix in excluded:
                        with self.subTest(path=path.name, dependency=dep, rule=prefix):
                            self.assertFalse(dep == prefix or dep.startswith(prefix + "."))

    def test_index_storage_is_confined_to_adapter(self):
        for path in (SRC / "search").rglob("*.py"):
            if path.name != "qmd.py":
                self.assertNotIn("sqlite3", set(dependencies(path)), str(path))

    def test_application_loads_without_installing_dependencies(self):
        sys.path.insert(0, str(SRC))
        self.addCleanup(sys.path.remove, str(SRC))
        before = set(sys.modules)
        __import__("cli")
        for dep in ("markitdown", "cryptography", "sync.engine", "storage.git", "storage.s3", "boto3"):
            self.assertNotIn(dep, set(sys.modules) - before)


if __name__ == "__main__":
    unittest.main()
