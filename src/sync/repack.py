"""Explicit compression of a remote snapshot, independent of the local archive."""

from dataclasses import dataclass

from storage.compression import ZLIB_V1, pack


@dataclass
class Repack:
    apply: bool
    before: int = 0
    original: int = 0
    after: int = 0
    compressed: int = 0
    changed: int = 0

    def record(self, updates, name, ct, payload, plain):
        self.before += len(ct)
        self.original += len(ct) - len(payload) + len(plain)
        self.after += len(ct)
        if payload.startswith(ZLIB_V1):
            self.compressed += 1
            return
        candidate = pack(plain)
        if len(candidate) < len(payload):
            self.changed += 1
            self.after += len(candidate) - len(payload)
            if self.apply:
                updates.objects[name] = updates.store.put(
                    updates.vault.seal(name, candidate)
                )

    def report(self, count):
        print(
            f"远端当前快照共 {count} 条，已压缩 {self.compressed} 条，可再压缩 {self.changed} 条"
        )
        print(
            f"记录密文合计（不含清单和存储开销）：全部未压缩时 {self.original:,} 字节，当前 {self.before:,} 字节，压缩后 {self.after:,} 字节"
        )
