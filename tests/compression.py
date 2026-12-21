"""Exercise v0.5 payloads, authenticated v0.6 frames and a temporary local bare Git."""

import base64
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools/pylib")]
from storage import crypto as vault
from storage.compression import ZLIB_V1, pack, unpack
from storage.git import GitStore
from sync.binding import Binding
from sync.repository import SnapshotRepository
hour = "2026/12/21/14"

key = base64.urlsafe_b64encode(os.urandom(32)).decode()
encoder = vault.Vault(key)
rng = random.Random(30)
path = b"alpha/documents/notes.md"
body = "SearchablePhrase 归档内容\n".encode() * 4000
name, encrypted = encoder.encrypt(path, body, hour)
payload, unwrapped = encoder.open_record(name, encrypted)
assert encoder.decode(name, unwrapped) == (path, body)
assert payload.startswith(ZLIB_V1) and len(encrypted) < len(body) // 10
assert encoder.encrypt(path, body, hour) == (name, encrypted)
assert encoder.encrypt(b"beta/documents/notes.md", body, hour)[1] != encrypted
for n in (0, 1, 64, 1024, 4096, 131072):
    data = rng.randbytes(n)
    raw = path + b"\0" + data
    assert pack(raw) == raw
    assert encoder.open_record(name, encoder.encrypt(path, data, hour)[1])[1] == raw
    assert unpack(pack(raw)) == raw
for bad in [
    payload[:-1],
    payload + b"garbage",
    b"\0TLZ2xxx",
    b"\0TLZ1",
    ZLIB_V1 + b"\xff" * 4 + payload[9:],
    ZLIB_V1 + (len(unwrapped) - 3).to_bytes(4, "big") + payload[9:],
    ZLIB_V1 + (len(unwrapped) + 3).to_bytes(4, "big") + payload[9:],
]:
    try:
        encoder.open_record(name, encoder.seal(name, bad))
    except ValueError:
        pass
    else:
        raise AssertionError("accepted invalid frame")
try:
    encoder.open_record(name, encrypted[:-1] + bytes([encrypted[-1] ^ 1]))
except ValueError as err:
    assert "密文认证" in str(err)
else:
    raise AssertionError("accepted tampered blob")
print(
    "round-trip, deterministic output, raw fallback, bounded decode and authentication OK"
)


def command(*args):
    return subprocess.check_output(args, env=env, timeout=30, stderr=subprocess.STDOUT)


def git(*args):
    return command(ROOT / "runtime/git/bin/git", "--git-dir", repo, *args)


def cli(*args):
    return command(host / "traceleaf", *args).decode()


def head():
    return git("rev-parse", "main")


with tempfile.TemporaryDirectory() as base:
    tmp = Path(base).resolve()
    repo = tmp / "repo.git"
    host = tmp / "test host"
    host.mkdir()
    for f in ["traceleaf", "config.example.json"]:
        shutil.copy2(ROOT / f, host / f)
    shutil.copytree(ROOT / "src", host / "src")
    for f in ["runtime", "tools"]:
        (host / f).symlink_to(ROOT / f)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(tmp),
        GIT_EXEC_PATH=str(ROOT / "runtime/git/libexec/git-core"),
        GIT_TEMPLATE_DIR=str(ROOT / "runtime/git/share/git-core/templates"),
    )
    git("init", "--bare", "-b", "main")
    (host / "config.json").write_text(
        json.dumps(
            {"machine": "alpha", "storage": {"type":"git","url":str(repo)}, "key": key, "auto_embed": False}
        )
    )
    cli("compress", "--dry-run")
    assert not git("for-each-ref")
    store = GitStore(ROOT / "runtime/git/bin/git", env, tmp / "seed", str(repo))
    remote = SnapshotRepository(store, encoder, Binding(tmp / "progress", "test", encoder))
    draft = remote.begin(remote.load(None, create=True))
    draft.publish({name: draft.put(encoder.seal(name, path + b"\0" + body))}, "a"*32)
    previous = head()
    assert "可再压缩 1 条" in cli("compress")
    assert head() == previous
    cli("sync")
    assert head() == previous
    page = host / "data/local" / path.decode()
    assert page.read_bytes() == body
    pending = page.with_name("pending.md")
    pending.write_bytes(body + b"pending")
    cli("compress", "--apply")
    assert git("rev-parse", "main^") == previous
    current = remote.load(None, create=False)
    assert list(remote.blobs(current.entries.items())) == [(name, encrypted)]
    stable = head()
    assert "可再压缩 0 条" in cli("compress", "--apply")
    assert head() == stable
    page.unlink()
    cli("sync")
    assert page.read_bytes() == body
    assert "SearchablePhrase" in cli("search", "SearchablePhrase")
    logical = b"alpha/documents/pending.md"
    entries = remote.load(None, create=False).entries
    assert name in entries
    other, = (p for p in entries if p != name)
    assert other.count(b"/") == 4
    ciphertext = next(remote.blobs([(other, entries[other])]))[1]
    assert ciphertext == encoder.seal(other, pack(logical + b"\0" + pending.read_bytes()))
    payload, raw = encoder.open_record(other, ciphertext)
    assert payload.startswith(ZLIB_V1)
    assert encoder.decode(other, raw) == (logical, pending.read_bytes())
    assert "已压缩 2 条" in cli("compress")
    print(
        "uncompressed read, preview, opt-in conversion, idempotent push, local isolation, automatic compression, QMD recovery OK"
    )
