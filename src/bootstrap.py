"""Install locked dependencies in this distribution only."""

import base64
import concurrent.futures
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from utils.filesystem import digest


def fetch(ctx, url, h, alg="sha256"):
    dst = ctx.paths.cache / "downloads" / h
    if dst.exists() and digest(dst, alg) == h:
        return dst
    with tempfile.TemporaryDirectory(dir=ctx.paths.cache / "tmp") as temp:
        p = Path(temp) / "archive"
        ctx.run(
            [
                "curl",
                "-fsSL",
                "--connect-timeout",
                "25",
                "--retry",
                "3",
                "--max-time",
                "600",
                url,
                "-o",
                p,
            ]
        )
        if digest(p, alg) != h:
            raise ValueError("校验失败 " + url)
        p.replace(dst)
    return dst


def stage(ctx, dst, key, make):
    flag = dst / ".traceleaf-lock"
    if flag.exists() and flag.read_text() == key:
        return
    print("准备", dst.relative_to(ctx.paths.root), flush=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as d:
        tmp = Path(d) / "stage"
        tmp.mkdir()
        make(tmp)
        (tmp / ".traceleaf-lock").write_text(key)
        if dst.exists():
            shutil.rmtree(dst)
        tmp.replace(dst)


def extract(ctx, p, d, strip=1):
    ctx.run(["tar", "-xzf", p, "-C", d, "--strip-components=" + str(strip)])


def locked_asset(ctx, name):
    for line in (ctx.paths.locks / "assets.txt").read_text().splitlines():
        plat, item, h, url = line.split()
        if plat in (ctx.platform, "all") and item == name:
            if not re.fullmatch("[0-9a-f]{64}", h):
                raise ValueError(f"{name} 的 SHA-256 配置无效")
            return h, url
    raise ValueError(f"没有适用于 {ctx.platform} 的 {name} 安装包")


def asset(ctx, name, dest):
    h, url = locked_asset(ctx, name)
    stage(
        ctx,
        dest,
        h,
        lambda d: extract(ctx, fetch(ctx, url, h), d, 0 if name == "git" else 1),
    )


def install_lark(ctx):
    """Install the optional CLI without replacing the enclosing directory."""
    h, url = locked_asset(ctx, "lark")
    dst = ctx.paths.tools / "lark" / "lark-cli"
    if any(p.is_symlink() for p in (ctx.paths.tools, dst.parent, dst)):
        raise ValueError("Lark 安装路径不可使用符号链接")
    archive = fetch(ctx, url, h)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as temp:
        staged = Path(temp) / dst.name
        with tarfile.open(archive, "r:gz") as package:
            matches = [m for m in package if m.name in ("lark-cli", "./lark-cli")]
            if len(matches) != 1 or not matches[0].isfile() or matches[0].size <= 0:
                raise ValueError("Lark 安装包应包含唯一的普通文件 lark-cli")
            with package.extractfile(matches[0]) as src, staged.open("xb") as out:
                shutil.copyfileobj(src, out)
        staged.chmod(0o755)
        staged.replace(dst)
    return dst


def install_node(ctx):
    asset(ctx, "node", ctx.paths.runtime / "node")

    def install(d):
        for name in ["package.json", "package-lock.json"]:
            shutil.copyfile(ctx.paths.locks / name, d / name)
        ctx.run(
            [
                ctx.paths.node,
                ctx.paths.runtime / "node/lib/node_modules/npm/bin/npm-cli.js",
                "ci",
                "--omit=optional",
                "--no-fund",
                "--no-audit",
                "--ignore-scripts",
                "--fetch-retries=3",
                "--fetch-retry-mintimeout=1500",
            ],
            cwd=d,
        )
        # Install only the pinned platform modules. Do not pull all optional CUDA/Vulkan backends.
        native = {"darwin-x64": "mac-x64", "darwin-arm64": "mac-arm64-metal"}.get(
            ctx.platform, ctx.platform
        )
        deps = json.loads((d / "package-lock.json").read_text())["packages"]
        for name in [
            "@node-llama-cpp/" + native,
            "sqlite-vec-" + ctx.platform,
            "@wecom/cli-" + ctx.platform,
        ]:
            path = "node_modules/" + name
            meta = deps[path]
            algo, b64 = meta["integrity"].split("-", 1)
            dst = d / path
            dst.mkdir(parents=True, exist_ok=True)
            extract(
                ctx,
                fetch(ctx, meta["resolved"], base64.b64decode(b64).hex(), algo),
                dst,
            )
        (d / "node_modules" / ("@wecom/cli-" + ctx.platform) / "bin/wecom-cli").chmod(
            0o755
        )

    stage(
        ctx,
        ctx.paths.tools / "node",
        digest(ctx.paths.locks / "package-lock.json") + ctx.platform,
        install,
    )


def install_python(ctx):
    req = ctx.paths.locks / (
        "intel.txt" if ctx.platform == "darwin-x64" else "requirements.txt"
    )
    stage(
        ctx,
        ctx.paths.lib,
        digest(req),
        lambda d: ctx.run(
            [
                ctx.paths.python,
                "-I",
                "-B",
                "-m",
                "pip",
                "install",
                "--no-input",
                "--disable-pip-version-check",
                "--require-hashes",
                "--only-binary=:all:",
                "--no-compile",
                "--no-deps",
                "--target",
                d,
                "-q",
                "-r",
                req,
            ]
        ),
    )


def init(ctx):
    ctx.paths.ready.unlink(missing_ok=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        tasks = [
            pool.submit(f)
            for f in [
                lambda: install_node(ctx),
                lambda: install_python(ctx),
                lambda: asset(ctx, "exporter", ctx.paths.tools / "exporter"),
                *([lambda: ctx.config.storage.install(ctx)]
                  if ctx.config.storage and ctx.config.storage.install else []),
            ]
        ]
        for f in tasks:
            f.result()
    ctx.run(
        [ctx.paths.python, "-I", "-B", ctx.paths.exporter, "--help"],
        stdout=subprocess.DEVNULL,
    )
    ctx.run([ctx.paths.node, ctx.paths.qmd, "--version"])
    ctx.run([ctx.paths.node, ctx.paths.wecom, "--version"])
    ctx.run(
        [
            ctx.paths.python,
            "-I",
            "-B",
            "-c",
            "import sys;sys.path.insert(0,sys.argv[1]);from cryptography.hazmat.primitives.ciphers.aead import AESSIV",
            ctx.paths.lib,
        ]
    )
    ctx.run(
        [
            ctx.paths.python,
            "-I",
            "-B",
            "-m",
            "pip",
            "--disable-pip-version-check",
            "--version",
        ],
        stdout=subprocess.DEVNULL,
    )
    from archive.validation import safe
    safe(ctx.paths.documents).mkdir(parents=True, exist_ok=True)
    ctx.paths.ready.write_text(ctx.platform)
    print("Traceleaf 已就绪，未读取会话或同步归档。")
