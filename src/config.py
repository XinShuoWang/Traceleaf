"""Configuration is loaded only after handling watch control commands."""

import base64
import json
import re
import secrets
import socket
from dataclasses import dataclass, field

from storage.providers import Target, parse_storage
from utils.filesystem import write


@dataclass(frozen=True)
class Config:
    machine: str
    storage: Target | None = None
    key: str = field(default="", repr=False)
    auto_embed: bool = True
    max_results: int = 12

    @classmethod
    def load(cls, path):
        if path.is_symlink():
            raise ValueError("配置文件不可使用符号链接")
        if not path.is_file():
            if not path.exists():
                raise ValueError(
                    "缺少 config.json。首次安装请复制 config.example.json 为 config.json，"
                    "已有实例请恢复原配置和密钥。"
                )
            raise ValueError("config.json 必须是普通文件")
        path.chmod(0o600)
        conf = json.loads(path.read_text())
        if "sources" in conf:
            raise ValueError("请删除 sources，Traceleaf 自动识别全部来源")
        machine = (
            conf.get("machine")
            or re.sub("[^a-z0-9_-]", "-", socket.gethostname().lower()).strip("-_")[:48]
        )
        if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,47}", machine):
            raise ValueError("machine 应为唯一的小写机器名")
        if conf.get("repo"):
            raise ValueError("旧版 repo 配置不再支持，请使用 storage 与新的空目标")
        return cls(
            machine,
            parse_storage(conf.get("storage")),
            conf.get("key", ""),
            conf.get("auto_embed", True) is True,
            conf.get("max_results", 12),
        )


def keygen(path):
    current = json.loads(path.read_text())
    if current.get("key"):
        raise ValueError("key 已设置，不会覆盖。请将同一个值安全复制到其他机器。")
    current["key"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    write(path, (json.dumps(current, ensure_ascii=False, indent=2) + chr(10)).encode())
    print(
        "已写入本机 config.json，密钥不在终端显示。请离线备份，并把 key 安全复制到其他机器。"
    )
