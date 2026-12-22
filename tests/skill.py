"""Exercise symlinked skill entry points with temporary profiles and real QMD."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]


def invoke(agent, *args, data=None, ok=True):
    script = agent / "skills/traceleaf/scripts/traceleaf"
    result = subprocess.run(
        ["sh", script, *args],
        env=env,
        cwd=agent / "working directory",
        input=data if data is not None else b"",
        capture_output=True,
        timeout=40,
        check=False,
    )
    if ok is not None:
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
    return result


with tempfile.TemporaryDirectory() as folder:
    temp = Path(folder).resolve()
    root = temp / "shared project"
    root.mkdir()
    env = dict(os.environ, HOME=str(temp / "empty home"))
    env.pop("TRACELEAF_HOME", None)
    for name in ("traceleaf", "config.example.json"):
        shutil.copy2(SOURCE / name, root / name)
    for name in ("src", "skills"):
        shutil.copytree(SOURCE / name, root / name)
    for name in ("runtime", "tools/pylib", "tools/node/node_modules/@tobilu"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).symlink_to(SOURCE / name)
    fake = root / "tools/node/node_modules/@wecom/cli/bin/wecom.js"
    fake.parent.mkdir(parents=True)
    fake.write_text('console.log("unauthorized")')
    docs = root / "data/local/example/documents"
    (root / "config.json").write_text(
        json.dumps({"machine": "example", "repo": "", "auto_embed": False})
    )
    agents = [temp / "agent A", temp / "agent B"]
    for a in agents:
        (a / "skills").mkdir(parents=True)
        (a / "working directory").mkdir()
        (a / "skills/traceleaf").symlink_to(root / "skills/traceleaf")
    first, second = agents
    name = "我的 笔记.md"
    body = "# Trial\n\nTraceleafSymlinkNeedle 会议结论\n".encode()
    docs.mkdir(parents=True)
    (docs / name).write_bytes(body)
    invoke(first, "add", "--name", name, data=body, ok=False)
    invoke(first, "add", "source.md", ok=False)
    invoke(first, "read", "/other/file", ok=False)
    invoke(first, "lookup", "--help", ok=False)
    invoke(first, "watch", ok=False)
    invoke(first, "index")
    (hit,) = json.loads(invoke(second, "lookup", "TraceleafSymlinkNeedle").stdout)
    assert hit["file"].startswith("qmd://local/")
    assert hit["source"] == "文档" and hit["machine"] == "example" and hit["timestamp"] is None
    assert (
        json.loads(
            invoke(first, "lookup", "TraceleafSymlinkNeedle", "--sort", "time").stdout
        )[0]["time_basis"]
        == "unknown"
    )
    for ref in (hit["docid"], hit["file"] + ":1:5"):
        assert b"TraceleafSymlinkNeedle" in invoke(second, "read", ref).stdout
    assert (
        b"TraceleafSymlinkNeedle"
        in invoke(second, "search", "TraceleafSymlinkNeedle").stdout
    )
    for order in ("relevance", "time"):
        rows = json.loads(invoke(
            second, "search", "TraceleafSymlinkNeedle", "--json", "--sort", order
        ).stdout)
        assert [row["docid"] for row in rows] == [hit["docid"]]
    assert "未运行" in invoke(second, "watch", "--status").stdout.decode()
    assert not any((a / "working directory" / "data").exists() for a in agents)
    print(
        "Two symlinks, independent working directories, direct notes, search and read OK"
    )
