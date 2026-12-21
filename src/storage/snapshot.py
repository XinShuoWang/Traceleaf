"""Materialize machine records, then delegate each shared namespace to its policy."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from archive.shared import MergeContext
from archive.validation import safe, validate
from utils.filesystem import digest as fingerprint
from utils.filesystem import encode, files, load_json, read_checked


class Snapshot:
    def __init__(self, machine, paths, rules, changes):
        self.machine, self.paths, self.rules = machine, paths, rules
        self.local, self.shared, self.state = paths.local, paths.shared, paths.state
        self.progress = paths.data / "progress"
        self.changes, self.write = changes, changes.write
        self.base = self.progress / "hosts" / (machine + ".json")

    def validate(self, path, data, *, incoming=False):
        return validate(path, data, self.rules, self.machine, incoming=incoming)

    def foreign(self, path):
        return not path.startswith(("@", self.machine + "/"))

    def destination(self, path):
        kind, _, rel = path.partition("/")
        if kind == "@state":
            return self.state / Path(rel).name
        if kind.startswith("@"):
            return self.rules.shared[kind].destination(self.paths, rel)
        if self.foreign(path):
            return self.shared / path
        return self.local / rel

    def restore(self, tmp, catalogs, cache):
        last = load_json(self.base, {})
        if not isinstance(last, dict):
            last = {}
        self.reads = self.sealed = 0
        self.rows = cache.rows.copy() if cache else {}
        self.markers = deepcopy(cache.markers) if cache else {}
        self.remote, self.plans = {}, {}
        self.old = last.copy() if cache else {}
        self.current = MergeContext(
            self.paths, self.machine, tmp, self.changes, catalogs,
            cache.catalogs if cache else {}, self.markers, self.rows,
        )
        for p in files(tmp):
            rel = p.relative_to(tmp)
            kind = rel.parts[0]
            key = rel.as_posix()
            if kind in self.rules.shared:
                continue
            if kind == "@state" and p.name in self.rules.markers:
                values = self.markers.setdefault(p.name, {})
                values[rel.parts[1]] = json.loads(p.read_bytes())
                continue
            dst = safe(self.destination(key))
            if self.foreign(key):
                self.write(dst, p.read_bytes())
                self.rows[key] = [self.changes.fingerprint(dst), None]
                continue
            remote_hash = fingerprint(p)
            self.old[key] = self.remote[key] = remote_hash
            self.rows.pop(key, None)
            if dst.exists():
                here = fingerprint(dst)
                if here == remote_hash or last.get(key) == remote_hash:
                    continue
                if last.get(key) != here:
                    raise ValueError(
                        "同一 machine 的文件在两端均有变化，已停止覆盖。请为同时在线的主机使用不同 machine"
                    )
            self.write(dst, p.read_bytes())

        # Complete catalog and marker data must be available before merging pages.
        for name, policy in self.rules.shared.items():
            for p in files(tmp / name):
                key = p.relative_to(tmp).as_posix()
                self.rows.pop(key, None)
                self.remote[key] = fingerprint(p)
                policy.merge(self.current, p.relative_to(tmp / name).as_posix(), p)
        if self.old != last:
            self.write(safe(self.base), encode(self.old))

    def records(self):
        for p in self.changes.changed_pages(self.local):
            path = self.machine + "/" + p.relative_to(self.local).as_posix()
            if path not in self.retire:
                yield path, p
        for name in sorted(self.rules.checkpoints):
            p = safe(self.state / name)
            path = f"@state/{self.machine}/{name}"
            if p.exists() and path not in self.retire:
                yield path, p
        for name, plan in self.plans.items():
            yield from plan.extra.items()
            yield from self.rules.shared[name].records(self.current, plan)
            for path, (_, staged) in plan.pending.items():
                yield path, staged.read_bytes()

    def stage(self, updates):
        self.next_base = self.old.copy()
        self.changes.compare(
            {
                self.destination(path): row[0]
                for path, row in self.rows.items() if path.endswith(".md")
            }
        )
        for folder in self.shared.glob('@*'):
            name = folder.name
            if name.startswith("@") and name not in self.rules.shared:
                raise ValueError(f"未注册的共享目录 {name}，无法同步")
        self.plans = {
            name: policy.plan(self.current) for name, policy in self.rules.shared.items()
        }
        self.retire = {key for plan in self.plans.values() for key in plan.retire}
        for path, entry in self.records():
            previous = self.rows.get(path)
            if isinstance(entry, Path):
                if (
                    entry.suffix != ".md"
                    and previous
                    and self.changes.fingerprint(entry) == previous[0]
                ):
                    continue
                body, stamp = read_checked(safe(entry))
                self.changes.remember(entry, stamp)
                self.reads += 1
            else:
                body, stamp = entry, None
            self.validate(path, body)
            h = hashlib.sha256(body).hexdigest()
            known = self.remote.get(path, previous[1] if previous else None)
            if not path.startswith("@") or (
                path.startswith("@state/") and Path(path).name in self.rules.checkpoints
            ):
                self.next_base[path] = h
            if stamp:
                self.rows[path] = [stamp, h]
            if known != h or updates.partitioned(path):
                self.sealed += updates.put(path.encode(), body)
        for path in self.retire:
            if not path.startswith((self.machine + "/", f"@state/{self.machine}/")):
                raise ValueError("迁移只能移除本机旧记录")
            self.next_base.pop(path, None)
            self.rows.pop(path, None)
            updates.delete(path.encode())

    def finish(self):
        if self.next_base != self.old or not self.base.exists():
            self.write(safe(self.base), encode(self.next_base))
        for plan in self.plans.values():
            plan.finish(self.write)
            for path, (target, _) in plan.pending.items():
                self.rows[path] = [self.changes.fingerprint(target), fingerprint(target)]
