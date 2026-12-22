"""Offline integration test using temporary profiles, mock WeCom and real Git/QMD."""

import base64
import concurrent.futures
import json
import os
import shutil
import sqlite3
import subprocess as sp
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

src = Path(__file__).resolve().parents[1]
dep = src
scratch = tempfile.TemporaryDirectory()
tmp = Path(scratch.name).resolve()
a = tmp / "mac"
b = tmp / "linux"
bare = tmp / "remote.git"
os.environ["FIXED"] = (
    datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)
    - timedelta(seconds=8)
).strftime("%Y-%m-%d %H:%M:%S")


def cli(d, *args, ok=True, case="ok", stdin=""):
    p = sp.run(
        [d / "traceleaf", *args],
        check=False,
        cwd=d,
        env=dict(os.environ, HOME=str(d / "profile"), CASE=case),
        stdout=sp.PIPE,
        stderr=sp.STDOUT,
        input=stdin,
        text=True,
        timeout=50,
    )
    if (p.returncode == 0) != ok:
        raise ValueError(args, p.returncode, p.stdout[-1200:])
    return p.stdout


def git(*args, index=None):
    env = dict(
        os.environ,
        GIT_EXEC_PATH=str(src / "runtime/git/libexec/git-core"),
        GIT_TEMPLATE_DIR=str(src / "runtime/git/share/git-core/templates"),
    )
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    return sp.check_output(
        [src / "runtime/git/bin/git", "--git-dir", bare, *args],
        env=env,
    )


def setup(d):
    d.mkdir()
    for f in ("traceleaf", "config.example.json"):
        shutil.copyfile(src / f, d / f)
    (d / "traceleaf").chmod(0o700)
    shutil.copytree(src / "src", d / "src")
    (d / "profile").mkdir()
    for s in [
        "runtime",
        "tools/exporter",
        "tools/pylib",
        "tools/node/node_modules/@tobilu",
    ]:
        (d / s).parent.mkdir(parents=True, exist_ok=True)
        (d / s).symlink_to(dep / s)
    fake = d / "tools/node/node_modules/@wecom/cli/bin/wecom.js"
    fake.parent.mkdir(parents=True)
    shutil.copyfile(src / "tests/wecom-fixture.js", fake)
    cli(d, "help")
    assert not (d / "config.json").exists()
    c = json.loads((d / "config.example.json").read_text())
    assert len(c) == 5 and c["auto_embed"] is True
    c.update(storage={"type":"git","url":str(bare)}, machine=d.name, auto_embed=False)
    if d != a:
        c["key"] = json.loads((a / "config.json").read_text())["key"]
    (d / "config.json").write_text(json.dumps(c))
    if d == a:
        cli(d, "keygen")


def calls(d):
    return [json.loads(x) for x in (d / "calls").read_text().splitlines()]


# Exercise sync in isolation from collectors. Check Git's own trace as well
# as Traceleaf's per-phase counters.
def applied(host):
    raw = (host / "data/progress/applied.v3").read_bytes()
    return json.loads(raw[32:])["token"]


def measured(host, args, mode, counts, skipped):
    trace = tmp / "git.trace"
    trace.write_text("")
    original = os.environ.get("GIT_TRACE")
    os.environ["GIT_TRACE"] = str(trace)
    try:
        out = cli(host, *args, case="no")
    finally:
        if original is None:
            del os.environ["GIT_TRACE"]
        else:
            os.environ["GIT_TRACE"] = original
    line = next(s for s in out.splitlines() if s.startswith("同步 "))
    print(host.name, *args, line, flush=True)
    assert (
        line
        == f"同步 {mode} · 解密 {counts[0]} 条 · 本地读取 {counts[1]} 条 · 加密 {counts[2]} 条"
    ), out
    assert ("跳过 QMD" in out) == skipped, out
    assert applied(host) == git("rev-parse", "main").decode().strip()
    return trace.read_text()


a, b, bare = tmp / "alpha", tmp / "beta", tmp / "delta.git"
git("init", "--bare", "-b", "main")
setup(a)
setup(b)
source = a / "data/local/alpha/documents"
target = b / "data/shared/alpha/documents"
source.mkdir(parents=True)
for i in range(200):
    (source / f"{i}.md").write_text(f"Unique record {i}\n")
measured(a, ["sync"], "全量", (0, 200, 200), False)
measured(b, ["sync"], "全量", (200, 0, 0), False)
idle = measured(b, ["sync"], "增量", (0, 0, 0), True)
assert "ls-remote" in idle
for command in (
    "cat-file",
    "ls-tree",
    "diff-tree",
    " fetch ",
    " push ",
    "hash-object",
    "read-tree",
):
    assert command not in idle, idle
for i in (0, 100, 200):
    (source / f"{i}.md").write_text(f"IncrementalNeedle {i}\n")
measured(a, ["sync"], "增量", (0, 3, 3), False)
old = applied(b)
cli(b, "contact", "list")
assert old == applied(b) and not (target / "200.md").exists()
delta = measured(b, ["sync"], "增量", (3, 0, 0), False)
assert (
    "cat-file --batch" in delta and "diff-tree" not in delta
), delta
assert "IncrementalNeedle" in cli(b, "search", "IncrementalNeedle")
assert all(f.read_bytes() == (target / f.name).read_bytes() for f in source.iterdir())
cli(a, "contact", "add", "--id", "woDeltaTest")
measured(b, ["sync"], "增量", (1, 0, 0), True)
assert "woDeltaTest" in cli(b, "contact", "list")
cli(a, "contact", "remove", "--id", "woDeltaTest")
measured(b, ["sync"], "增量", (0, 0, 0), True)
assert "woDeltaTest" not in cli(b, "contact", "list")
(target / "200.md").unlink()
measured(b, ["sync"], "全量", (201, 0, 0), False)
assert (target / "200.md").read_bytes() == (source / "200.md").read_bytes()
(b / "data/progress/applied.v3").write_bytes(b"damaged")
measured(b, ["sync"], "全量", (201, 0, 0), True)
measured(b, ["sync", "--full"], "全量", (201, 0, 0), False)
(b / "cache/qmd/index.sqlite").unlink()
measured(b, ["sync"], "增量", (0, 0, 0), False)
assert "IncrementalNeedle" in cli(b, "search", "IncrementalNeedle")
# Network failures and a malformed incoming blob must never advance the
# applied ref or silently drop the previous archive.
good = git("rev-parse", "main").decode().strip()
offline = bare.with_name("offline.git")
bare.rename(offline)
try:
    cli(b, "sync", ok=False)
    assert applied(b) == good
finally:
    offline.rename(bare)
paths = git("ls-tree", "-r", "--name-only", "main").splitlines()
entry = next(path for path in paths if path.startswith(b"objects/"))
assert entry.count(b"/") == 2
identity = ["-c", "user.name=Test", "-c", "user.email=test@localhost.invalid"]
bad = git("hash-object", "-w", str(src / "config.example.json")).strip()
# Replace one nested blob, leaving its physical name and all other paths untouched.
scratch_index = tmp / "tamper.index"
git("read-tree", good, index=scratch_index)
git("update-index", "--cacheinfo", "100644", bad, entry, index=scratch_index)
bad_tree = git("write-tree", index=scratch_index).decode().strip()
bad_commit = (
    git(*identity, "commit-tree", bad_tree, "-p", good, "-m", "Damaged object")
    .decode()
    .strip()
)
git("update-ref", "refs/heads/main", bad_commit)
cli(b, "sync", "--full", ok=False)
assert applied(b) == good
assert all(f.read_bytes() == (target / f.name).read_bytes() for f in source.iterdir())
# Same content on a different lineage must be verified in full.
fresh = (
    git(*identity, "commit-tree", good + "^{tree}", "-m", "Fresh history")
    .decode()
    .strip()
)
git("update-ref", "refs/heads/main", fresh)
measured(b, ["sync", "--full"], "全量", (201, 0, 0), False)
measured(b, ["sync"], "增量", (0, 0, 0), True)
cli(a, "run", case="no")
measured(a, ["run"], "增量", (0, 0, 0), True)
print("offline retry, invalid incoming ciphertext and rewritten Git history OK")
print("incremental sync, Git trace, contact-only fetch, fallback and QMD recovery OK")
a, b, bare = tmp / "mac", tmp / "linux", tmp / "remote.git"

git("init", "--bare", "-b", "main")
setup(a)
setup(b)
assert "暂无联系人" in cli(a, "contact", "list")
assert not git("for-each-ref")
cli(a, "contact", "add", "Duplicate", ok=False)
assert "A department" in cli(a, "contact", "search", "UniqueNameProbe")
cli(a, "contact", "add", "UniqueNameProbe")
assert "UniqueNameProbe" in cli(b, "contact", "list")
h = git("rev-parse", "main")
cli(b, "contact", "add", "--id", "woUniqueContactTest")
assert h == git("rev-parse", "main")
assert "UniqueNameProbe" in cli(b, "contact", "list")
print("contact search/ambiguous/add/list/idempotence OK")
cli(a, "run", case="fail", ok=False)
assert not list((a / "data/shared/@wecom").glob("*/direct/*/*.md"))
assert len(list((a / "data/shared/@wecom").rglob("*.md"))) == 1
cli(a, "run", case="loop", ok=False)
assert not list((a / "data/shared/@wecom").glob("*/direct/*/*.md"))
cli(a, "run")
print("failure recovery+pagination OK")
pages0 = {p: p.read_bytes() for p in (a / "data/shared/@wecom").rglob("*.md")}
cli(a, "run")
assert pages0 == {p: p.read_bytes() for p in (a / "data/shared/@wecom").rglob("*.md")}
for d in ["group", "direct"]:
    docs = list((a / "data/shared/@wecom").glob(f"*/{d}/*/*.md"))
    assert len(docs) == 1
    body = docs[0].read_text()
    assert (
        body.count("NeedlePrivate") == 2
        and body.count("MixedBody") == 1
        and "[图片]" in body
    )
    assert not any(
        x in body
        for x in [
            "CheckpointFixture",
            "SampleDocumentValue",
            "PendingDocumentMarker",
            "woSecondProfile",
            "woAuthorizedTest",
            "docs.json",
            "codex.json",
            "DO-NOT-STORE",
            "ID-CONTEXT-PROBE",
        "FeishuGroupProbe", "FeishuDirectProbe", "FeishuFixtureSender",
        "ou_TraceleafFixture", "cli_Fixture", "oc_Project", "@lark",
            "SECRET-MEDIA",
            "woUniqueContactTest",
        ]
    )


def times():
    return [
        datetime.strptime(c[c.index("--begin-time") + 1], "%Y-%m-%d %H:%M:%S")
        for c in calls(a)
        if "woUniqueContactTest" in c
    ]


assert (
    datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None) - times()[0]
).days == 6 and (
    datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None) - times()[-1]
).seconds < 180
print("overlap duplicates, near-seven-day backfill, incremental window OK")
cli(b, "run", case="no")
assert len(calls(b)) == 1
assert "NeedlePrivate" in cli(b, "search", "NeedlePrivate")
chats = json.loads(cli(b, "search", "NeedlePrivate", "--json", "--sort", "time"))
assert chats and all(
    hit["sender"] == "Author"
    and hit["source"] == "企业微信"
    and hit["time_basis"] == "message"
    and hit["timestamp"] == os.environ["FIXED"].replace(" ", "T") + "+08:00"
    for hit in chats
), chats
assert "woUniqueContactTest" not in cli(b, "search", "woUniqueContactTest")
assert len(list((b / "data/shared").rglob("*.md"))) == 2
n = len(times())
cli(b, "contact", "remove", "UniqueNameProbe")
cli(a, "run")
assert len(times()) == n and not json.loads(
    (a / "data/state/contacts.json").read_text()
)
assert "NeedlePrivate" in cli(a, "search", "NeedlePrivate")
assert "UniqueNameProbe" not in cli(a, "contact", "list")
print(
    "remote remove before collection, history retained, no auth skip and real QMD search OK"
)
with concurrent.futures.ThreadPoolExecutor() as ex:
    jobs = [
        ex.submit(cli, d, "contact", "add", "--id", u)
        for d, u in [(a, "woConcurrent1"), (b, "woConcurrent2")]
    ]
    for j in jobs:
        j.result()
s = cli(a, "contact", "list")
assert "woConcurrent1" in s and "woConcurrent2" in s
print("concurrent additions OK")
cli(b, "contact", "add", "UniqueNameProbe")
cli(a, "run")
assert (
    datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None) - times()[-1]
).days == 6
for path in (a / "data/shared/@wecom").rglob("*.md"):
    assert path.read_text().count("NeedlePrivate") == 2
print("re-subscribe and merge history OK")
# The same user on a second host resumes from the remote marks, not a 7-day scan.
cli(b, "run")


def start_for(d):
    requests = [c for c in calls(d) if "woUniqueContactTest" in c]
    c = requests[-1]
    return datetime.strptime(c[c.index("--begin-time") + 1], "%Y-%m-%d %H:%M:%S")


def now():
    return datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)


assert (now() - start_for(b)).total_seconds() < 300
assert len(list((b / "data/shared/@wecom").glob("*/direct/*/*.md"))) == 3
assert len(list((b / "data/shared/@wecom").glob("*/group/*/*.md"))) == 1
before = len([c for c in calls(b) if "woUniqueContactTest" in c])
cli(b, "run", case="noid", ok=False)
assert before == len([c for c in calls(b) if "woUniqueContactTest" in c])
os.environ["FAKE_WECOM_USER"] = "woSecondProfile"
cli(b, "run")
assert (now() - start_for(b)).days == 6
assert len(list((b / "data/shared/@wecom").glob("*/group/*/*.md"))) == 2
del os.environ["FAKE_WECOM_USER"]
cli(a, "sync")
assert len(list((a / "data/progress/wecom").glob("*/wecom.json"))) == 2
print(
    "account-specific resume, no identity fallback to bot, different-user separation OK"
)

# Race two writers collecting distinct messages for the same day / same account.
with concurrent.futures.ThreadPoolExecutor() as ex:
    jobs = [
        ex.submit(cli, d, "run", case=mode)
        for d, mode in [(a, "writerA"), (b, "writerB")]
    ]
    for j in jobs:
        j.result()
cli(b, "sync")
pages = list((b / "data/shared/@wecom").glob("*/group/*/*.md"))
assert len(pages) == 2
assert (
    len([p for p in pages if "writerA" in p.read_text() and "writerB" in p.read_text()])
    == 1
)
stable = git("rev-parse", "main")
cli(a, "sync")
cli(b, "sync")
assert git("rev-parse", "main") == stable
print("concurrent same-account messages merged and converged OK")

# Isolate the source checkpoint allowlist and ensure same-machine restore precedes export.
profile = a / "profile/.codex/sessions"
profile.mkdir(parents=True)
log = profile / "rollout-2026-06-29T09-00-00-traceleaf-probe.jsonl"
events = [
    ("session_meta", {"id": "CheckpointFixture", "cwd": "/project"}),
    ("event_msg", {"type": "user_message", "message": "SampleExporterInput"}),
    (
        "event_msg",
        {
            "type": "agent_message",
            "phase": "final_answer",
            "message": "SampleExporterOutput",
        },
    ),
]
log.write_text(
    "".join(
        json.dumps(
            {"timestamp": f"2026-06-29T09:00:0{i}Z", "type": kind, "payload": payload}
        )
        + "\n"
        for i, (kind, payload) in enumerate(events)
    )
)
docs = a / "data/local/mac/documents"
docs.mkdir(exist_ok=True)
(docs / "sample.md").write_text("SampleDocumentValue")
before = git("rev-parse", "main")
cli(a, "index")
assert before == git("rev-parse", "main")
assert "SampleDocumentValue" in cli(a, "search", "SampleDocumentValue")
(a / "data/state/mac/do-not-upload.json").write_text('{"credentials":"PrivateFixture"}')
(a / "data/state/mac/codex.json.lock").touch()
cli(a, "run", case="no")
snapshot = (a / "data/state/mac/codex.json").read_bytes()
assert not (a / "data/state/mac/docs.json").exists()
assert b"CheckpointFixture" in snapshot
assert not (b / "data/state/linux/codex.json").exists()
# A real pre-receive rejection must publish no new document.
old = git("rev-parse", "main")
hook = bare / "hooks/pre-receive"
hook.parent.mkdir(exist_ok=True)
hook.write_text("#!/bin/sh\nexit 1\n")
hook.chmod(0o700)
(docs / "retry.md").write_text("PendingDocumentMarker")
cli(a, "run", case="no", ok=False)
assert git("rev-parse", "main") == old
assert applied(a) == old.decode().strip()
hook.unlink()
cli(a, "sync")
assert git("rev-parse", "main^") == old
assert (
    (a / "data/local/mac/documents/retry.md")
    .read_text()
    .endswith("PendingDocumentMarker")
)
cli(b, "sync")
assert "PendingDocumentMarker" in cli(b, "search", "PendingDocumentMarker")
(note,) = json.loads(cli(b, "lookup", "PendingDocumentMarker"))
assert (
    note["machine"] == "mac"
    and note["time_basis"] == "unknown"
    and note["timestamp"] is None
)
assert (
    note["origins"]
    == json.loads(cli(a, "lookup", "PendingDocumentMarker"))[0]["origins"]
)
(turn,) = json.loads(cli(b, "lookup", "SampleExporterOutput"))
assert (
    turn["role"] == "assistant"
    and turn["source"] == "codex"
    and turn["timestamp"] == "2026-06-29T09:00:02.000+00:00"
), turn
(user,) = json.loads(cli(b, "lookup", "SampleExporterInput"))
assert (
    user["role"] == "user" and user["timestamp"] == "2026-06-29T09:00:01.000+00:00"
), user
print(
    "real CLI exporter, cross-machine timestamps and atomic retry after rejected push OK"
)
c = tmp / "restored"
setup(c)
(c / "config.json").write_bytes((a / "config.json").read_bytes())
shutil.copytree(a / "profile", c / "profile", dirs_exist_ok=True)
old = git("rev-parse", "main")
cli(c, "run", case="no")
assert git("rev-parse", "main") == old
assert snapshot == (c / "data/state/mac/codex.json").read_bytes()
assert not (c / "data/state/mac/docs.json").exists()
assert not (c / "data/state/mac/do-not-upload.json").exists()
assert len(list((c / "data/local/mac/sessions/codex").glob("*.md"))) == 1
assert "PendingDocumentMarker" in cli(c, "search", "PendingDocumentMarker")
# Exported Markdown intentionally contains the session_id. Verify indexed files
# directly instead of assuming the ID is unique to the checkpoint.
with sqlite3.connect(
    "file:" + str(c / "cache/qmd/index.sqlite") + "?mode=ro", uri=True
) as index:
    indexed = [
        x[0] for x in index.execute("SELECT path FROM documents WHERE active = 1")
    ]
    assert indexed and all(x.endswith(".md") for x in indexed)
    assert not any("data/progress" in x or "data/state" in x for x in indexed)
    assert len([x for x in indexed if x.startswith("sessions/codex/")]) == 1
assert not (c / "inbox").exists()
print(
    "clean same-machine install with no local index restored without duplicate exports OK"
)
# Only the first machine has a Feishu CLI. The other can still restore and search.
fixture = a / "tools/lark/lark-cli"
fixture.parent.mkdir()
shutil.copyfile(src / "tests/lark-fixture.py", fixture)
fixture.chmod(0o700)
cli(a, "lark", "login")
assert "lark" in cli(a, "status")
cli(a, "run", case="no")
pages = list((a / "data/shared/@lark").rglob("*.md"))
assert len(pages) == 2
initial = {p: p.read_bytes() for p in pages}
cli(a, "run", case="no")
assert initial == {p: p.read_bytes() for p in pages}
cli(b, "sync")
for kind, token in (("p2p", "FeishuDirectProbe"), ("group", "FeishuGroupProbe")):
    for part in ("One", "Two"):
        hit, = json.loads(cli(b, "lookup", token + part, "--sort", "time"))
        assert (hit["source"], hit["chat_type"], hit["machine"]) == ("飞书", kind, None), hit
        assert hit["sender"] == "FeishuFixtureSender" and hit["time_basis"] == "message"
        assert hit["timestamp"] == os.environ["FIXED"].replace(" ", "T") + "+08:00"
        assert token + part in hit["snippet"]
cli(a, "lark", "auth", "logout")
assert "'lark'" not in cli(a, "status")
print("Feishu login, group + direct paging, replay, cross-machine lookup and logout OK")
conf = json.loads((b / "config.json").read_text())
for line in git("rev-list", "--objects", "--all").splitlines():
    oid = line.split()[0].decode()
    raw = git("cat-file", "-p", oid)
    for forbidden in [
        "UniqueNameProbe",
        "woUniqueContactTest",
        "NeedlePrivate",
        "TeamConfidential",
        "woConcurrent",
        conf["key"],
        "CheckpointFixture",
        "SampleDocumentValue",
        "PendingDocumentMarker",
        "woSecondProfile",
        "woAuthorizedTest",
        "docs.json",
        "codex.json",
        "DO-NOT-STORE",
        "ID-CONTEXT-PROBE",
        "FeishuGroupProbe", "FeishuDirectProbe", "FeishuFixtureSender",
        "ou_TraceleafFixture", "cli_Fixture", "oc_Project", "@lark",
    ]:
        assert forbidden.encode() not in raw
conf["key"] = base64.urlsafe_b64encode(os.urandom(32)).decode()
(b / "config.json").write_text(json.dumps(conf))
cli(b, "contact", "add", "--id", "woInvalid", ok=False)
assert "woInvalid" not in cli(a, "contact", "list")
print("full Git object check and invalid key rejected OK")

scratch.cleanup()
