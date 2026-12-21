"""Register one lightweight configuration parser per backend. Defer all I/O."""

from dataclasses import dataclass, field
from typing import Callable

from .base import ObjectStore, StoreError


@dataclass(frozen=True)
class Target:
    kind: str
    identity: object  # stable JSON-compatible destination, without credentials
    connect: Callable[..., ObjectStore] = field(repr=False)
    install: Callable | None = field(default=None, repr=False)


def _fields(settings, required, optional=()):
    if set(settings) - set(required) - set(optional) - {"type"}:
        raise ValueError("storage 含不支持的字段，不能混配多个后端")
    for key in set(required) | (set(optional) & settings.keys()):
        value = settings.get(key)
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise ValueError(f"请填写有效的 storage.{key}")


def _install_git(ctx):
    from bootstrap import asset

    asset(ctx, "git", ctx.paths.runtime / "git")
    ctx.run([ctx.paths.git, "--version"])


def git_target(settings):
    _fields(settings, ("url",))
    url = settings["url"].strip()
    if url.startswith("-") or "::" in url.split("://", 1)[0]:
        raise ValueError("无效 Git 地址")

    def connect(ctx):
        from .git import GitStore

        if not ctx.paths.git.is_file():
            _install_git(ctx)
        return GitStore(ctx.paths.git, ctx.git_env, ctx.paths.work, url)

    return Target("git", url, connect, _install_git)


def s3_target(settings):
    _fields(settings, ("bucket", "prefix", "region"), ("profile",))
    bucket, region = settings["bucket"], settings["region"]
    prefix = settings["prefix"].strip("/")
    if "/" in bucket or any(part in ("", ".", "..") for part in prefix.split("/")):
        raise ValueError("S3 需要独立的桶名与非空目录前缀")

    def connect(ctx):
        import boto3
        from botocore.config import Config
        from botocore.exceptions import BotoCoreError
        from .s3 import S3Store

        try:
            client = boto3.Session(profile_name=settings.get("profile")).client(
                "s3", region_name=region, config=Config(ignore_configured_endpoint_urls=True)
            )
        except (BotoCoreError, ValueError) as exc:
            raise StoreError("无法初始化 S3，请检查区域与凭证配置") from exc
        return S3Store(client, bucket, prefix)

    return Target("s3", [bucket, prefix, region], connect)


PROVIDERS: dict[str, Callable[[dict], Target]] = {"git": git_target, "s3": s3_target}


def parse_storage(settings):
    if settings is None:
        return None
    kind = settings.get("type") if isinstance(settings, dict) else None
    if not isinstance(kind, str) or kind not in PROVIDERS:
        raise ValueError("storage.type 应为 " + " / ".join(sorted(PROVIDERS)))
    target = PROVIDERS[kind](settings)
    if target.kind != kind:
        raise ValueError("存储后端注册名与目标不匹配")
    return target
