"""Map logical records to authenticated ciphertext without changing local page paths."""

import hashlib
import time
from collections import defaultdict

from archive.event_time import event_hour, hour_at
from utils.filesystem import write

from .paths import record_id


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hourly_policy(rules, path):
    namespace, _, rel = path.partition("/")
    policy = rules.hourly.get(namespace) if path.endswith(".md") else None
    return policy, rel


class Updates:
    """A transaction-local inventory. Only a successful archive saves its contents.

    parts[logical_path][hour] is the digest of a plaintext fragment. Never
    mutate an inner cached mapping.
    """

    def __init__(self, vault, store, rules, previous):
        self.vault, self.store, self.rules = vault, store, rules
        self.parts = previous.copy()
        self.default = hour_at(int(time.time()))
        self.objects = {}

    def partitioned(self, path):
        # A fetched subset may match the local page byte for byte even when
        # a different (unchanged) hour has been removed from the local file.
        return len(self.parts.get(path, {})) > 1

    def observe(self, name, path, body):
        """Register one verified blob, checking even siblings outside the delta."""
        hour = name.rpartition(b"/")[0].decode("ascii")
        known = self.parts.get(path, {})
        policy, _ = hourly_policy(self.rules, path)
        if hour not in known and known and policy is None:
            raise ValueError("同一归档记录有冲突的 密文路径")
        if hour and policy is None:
            expected = event_hour(path, body)
            if expected and hour != expected:
                raise ValueError("归档时间与 小时目录不一致")
        self.parts[path] = {**known, hour: digest(body)}
        return hour

    def split(self, path, body):
        old = self.parts.get(path, {})
        policy, rel = hourly_policy(self.rules, path)
        if policy is not None:
            pieces = policy.split_hours(rel, body)
            if not pieces or old.keys() - pieces.keys():
                raise ValueError("本地日报缺少已归档小时，请执行 ./traceleaf sync --full")
            return pieces
        # For untimed records (e.g. checkpoints), keep the first assigned hour.
        hour = event_hour(path, body) or next(iter(old), "") or self.default
        return {hour: body}

    def put(self, raw, body):
        path = raw.decode()
        old = self.parts.get(path, {})
        pieces = self.split(path, body)
        current = {hour: digest(part) for hour, part in pieces.items()}
        staged = {}
        for hour, part in pieces.items():
            if old.get(hour) != current[hour]:
                name, ciphertext = self.vault.encrypt(raw, part, hour)
                staged[name] = self.store.put(ciphertext)
        for hour in old.keys() - pieces.keys():
            self.objects[self.vault.name(raw, hour)] = None
        self.objects.update(staged)
        self.parts[path] = current
        return len(staged)

    def delete(self, raw):
        for hour in self.parts.pop(raw.decode(), {}):
            self.objects[self.vault.name(raw, hour)] = None


class Incoming:
    """Buffer only changed hourly slices on disk, outside the local index.

    Reassemble the fetched subset per day. The source's ordinary shared-page
    merge retains other hours already on disk as well as unpublished messages.
    """

    def __init__(self, rules, folder):
        self.rules = rules
        self.folder = folder
        self.hours = defaultdict(dict)

    def accept(self, name, path, hour, body):
        policy, rel = hourly_policy(self.rules, path)
        if not hour or policy is None:
            if self.folder is not None:
                write(self.folder / path, body)
            return
        if self.folder is None:
            # Catalog and maintenance operations validate without materializing.
            policy.join_hours(rel, {hour: body})
            return
        target = self.folder / ".hours" / record_id(name).decode("ascii")
        write(target, body)
        self.hours[path][hour] = target

    def finish(self):
        for path, staged in self.hours.items():
            policy, rel = hourly_policy(self.rules, path)
            pieces = {hour: f.read_bytes() for hour, f in staged.items()}
            write(self.folder / path, policy.join_hours(rel, pieces))
