"""Report partial failures without cancelling independent work."""

import sys
from dataclasses import dataclass, field


@dataclass
class RunResult:
    errors: list[str] = field(default_factory=list)

    def step(self, name, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 — isolate independent source failures
            self.errors.append(name)
            print("失败", name, exc, file=sys.stderr)

    def check(self):
        if self.errors:
            raise ValueError("失败步骤（下轮可重试） " + ", ".join(self.errors))
