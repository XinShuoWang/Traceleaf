"""One explicit runtime per CLI invocation. Imports have no filesystem effects."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from config import Config
from utils import process


class Paths:
    def __init__(self, root: Path, config: Config):
        self.root = root
        self.runtime = self.root / "runtime"
        self.tools = self.root / "tools"
        self.locks = self.root / "locks"
        self.cache = self.root / "cache"
        self.data = self.root / "data"
        self.config = self.root / "config.json"
        self.python = self.runtime / "python/bin/python3"
        self.node = self.runtime / "node/bin/node"
        self.git = self.runtime / "git/bin/git"
        self.exporter = self.tools / "exporter/export_sessions.py"
        self.modules = self.tools / "node/node_modules"
        self.qmd = self.modules / "@tobilu/qmd/bin/qmd"
        self.wecom = self.modules / "@wecom/cli/bin/wecom.js"
        self.lib = self.tools / "pylib"
        self.work = self.data / "encrypted.git"
        self.shared = self.data / "shared"
        self.ready = self.runtime / "ready"
        self.private = self.data / "home"
        self.local = self.data / "local" / config.machine
        self.documents = self.local / "documents"
        self.state = self.data / "state" / config.machine
        self.book = (
            self.data
            / "state"
            / ("contacts.json" if config.storage else "contacts-local.json")
        )

    def prepare(self):
        for p in (
            self.tools,
            self.private,
            self.cache / "downloads",
            self.cache / "tmp",
            self.data / "state",
        ):
            p.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class Context:
    config: Config
    paths: Paths
    platform: str
    home: Path
    env: dict = field(repr=False)
    git_env: dict = field(repr=False)
    user_env: dict = field(repr=False)

    def run(self, args, **kwargs):
        return process.run(args, kwargs.pop("env", self.env), **kwargs)

    def lock(self):
        return process.lock(self.paths.data)

    @classmethod
    def create(cls, root, platform):
        root = root.resolve()
        config = Config.load(root / "config.json")
        p = Paths(root, config)
        p.prepare()
        user_env = dict(os.environ)
        user_env.update(
            PATH=os.pathsep.join(
                [
                    str(p.node.parent),
                    str(p.git.parent),
                    str(p.python.parent),
                    str(p.root / "src/bin"),
                    os.environ["PATH"],
                ]
            ),
            XDG_CACHE_HOME=str(p.cache),
            XDG_CONFIG_HOME=str(p.data / "config"),
            XDG_DATA_HOME=str(p.data / "share"),
            XDG_STATE_HOME=str(p.data / "state"),
            TMPDIR=str(p.cache / "tmp"),
            QMD_CONFIG_DIR=str(p.data / "config/qmd"),
            npm_config_cache=str(p.cache / "npm"),
            npm_config_userconfig=str(p.tools / "npmrc"),
            PIP_CACHE_DIR=str(p.cache / "pip"),
            PIP_DISABLE_PIP_VERSION_CHECK="1",
            PIP_CONFIG_FILE=os.devnull,
            HF_HOME=str(p.cache / "hf"),
            NODE_COMPILE_CACHE=str(p.cache / "node-cache"),
            PYTHONDONTWRITEBYTECODE="1",
        )
        env = dict(user_env, HOME=str(p.private))
        git_env = dict(
            user_env,
            GIT_EXEC_PATH=str(p.runtime / "git/libexec/git-core"),
            GIT_TEMPLATE_DIR=str(p.runtime / "git/share/git-core/templates"),
            GIT_TERMINAL_PROMPT="0",
            GIT_CONFIG_SYSTEM=str(p.runtime / "git/etc/gitconfig"),
        )
        if (
            user_env.get("GIT_SSL_CAINFO") is None
            and not Path("/etc/ssl/certs/ca-certificates.crt").exists()
            and (p.runtime / "git/ssl/cacert.pem").exists()
        ):
            git_env["GIT_SSL_CAINFO"] = str(p.runtime / "git/ssl/cacert.pem")
        git_env.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes -oConnectTimeout=15")
        for k in ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"]:
            git_env.pop(k, None)
        env.pop("INDEX_PATH", None)
        env["QMD_TRUST_LOCAL_CONFIG"] = "0"

        return cls(config, p, platform, Path.home(), env, git_env, user_env)
