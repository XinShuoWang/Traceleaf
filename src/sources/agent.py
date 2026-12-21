from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from archive.records import MachinePages
from archive.validation import safe

NATIVE = {
    "codex": [".codex/sessions", ".codex/archived_sessions"],
    "claude-code": [
        ".claude/projects",
        ".config/claude/projects",
        ".config/claude-code/projects",
    ],
    "cursor": ["Library/Application Support/Cursor/User/globalStorage/state.vscdb"],
    "cursor-cli": [".cursor/chats"],
    "opencode": [".local/share/opencode/opencode.db"],
    "antigravity": [
        ".gemini/" + kind + "/brain"
        for kind in ("antigravity", "antigravity-ide", "antigravity-cli")
    ],
    "dsh": [".dsh/sessions"],
    "gemini": [".gemini/tmp"],
    "grok": [".grok/sessions"],
    "workbuddy": [
        ".workbuddy-ai/projects",
        ".workbuddy/projects",
        ".workbuddy-ai/workbuddy.db",
    ],
    "second-mind": [".local/share/ai-session-export/second_mind_export.json"],
}
NATIVE["cursor"].append(".config/Cursor/User/globalStorage/state.vscdb")


def validate_agent(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if (
                k == "output_file"
                and v
                and (
                    not isinstance(v, str)
                    or Path(v).name != v
                    or not v.endswith(".md")
                    or v.startswith(".")
                    or "\\" in v
                )
            ):
                raise ValueError("采集进度包含无效的归档文件名")
            validate_agent(v)
    elif isinstance(value, list):
        for item in value:
            validate_agent(item)


@dataclass(frozen=True)
class ExportTarget:
    directory: Path
    checkpoint: Path


class AgentPages(MachinePages):
    def __init__(self, name):
        super().__init__("sessions/" + name, name + ".json", validate_agent)

    def writer(self, paths, changes, catalogs):
        root = safe(paths.local / "sessions")
        safe(paths.local / self.folder)
        changes.external_changes(root)
        return ExportTarget(root, safe(paths.state / self.checkpoint))


@dataclass(frozen=True)
class AgentSource:
    name: str
    home: Path
    export: Callable

    def available(self):
        return any((self.home / p).exists() for p in NATIVE[self.name])

    def collect(self, target: ExportTarget):
        options = []
        if self.name == "cursor":
            inputs = (self.home / p for p in NATIVE[self.name])
            match = next((db for db in inputs if db.is_file()), None)
            if match:
                options = ["--cursor-db", match]
        self.export(
            "--source", self.name,
            "--base-dir", target.directory,
            "--state-file", target.checkpoint,
            *options,
        )


def exporter(ctx):
    command = [
        ctx.paths.python, "-I", "-B",
        ctx.paths.root / "src/sources/export.py", ctx.paths.exporter,
    ]

    def run(*args):
        ctx.run([*command, *args], env=ctx.user_env)

    return run
