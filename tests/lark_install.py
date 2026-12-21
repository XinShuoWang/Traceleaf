"""Exercise the optional Lark installer with local tarballs and a fake downloader."""

import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from bootstrap import install_lark, locked_asset
from config import Config
from context import Paths
from utils.filesystem import digest


class LarkInstall(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.paths = Paths(root, Config("test"))
        self.paths.prepare()
        self.paths.locks.mkdir()
        self.ctx = SimpleNamespace(
            paths=self.paths, platform="linux-x64", run=Mock(side_effect=self.download)
        )
        self.archive = root / "package.tar.gz"
        self.dst = self.paths.tools / "lark/lark-cli"

    def download(self, args):
        self.assertEqual(args[0], "curl")
        self.assertEqual(args[-3:-1], ["https://example.invalid/lark", "-o"])
        args[-1].write_bytes(self.archive.read_bytes())

    def package(self, *names, kind=tarfile.REGTYPE):
        with tarfile.open(self.archive, "w:gz") as package:
            for name in names:
                member = tarfile.TarInfo(name)
                member.type = kind
                if member.isfile():
                    member.size = 3
                    package.addfile(member, io.BytesIO(b"new"))
                else:
                    member.linkname = "other"
                    package.addfile(member)
        h = digest(self.archive)
        (self.paths.locks / "assets.txt").write_text(
            f"linux-x64 lark {h} https://example.invalid/lark\n"
        )
        return self.paths.cache / "downloads" / h

    def test_install_and_repair_from_verified_cache(self):
        cache = self.package("lark-cli", "README", "../other")
        self.assertEqual(install_lark(self.ctx), self.dst)
        self.assertEqual(cache.read_bytes(), self.archive.read_bytes())
        self.assertEqual(self.dst.read_bytes(), b"new")
        self.assertTrue(self.dst.stat().st_mode & 0o100)
        self.assertEqual(list(self.dst.parent.iterdir()), [self.dst])
        note = self.dst.with_name("other")
        note.write_text("keep")
        self.dst.write_bytes(b"old")
        install_lark(self.ctx)
        self.assertEqual(self.dst.read_bytes(), b"new")
        self.assertEqual(note.read_text(), "keep")
        self.ctx.run.assert_called_once()

    def test_corrupt_cache_and_download_leave_existing_install_intact(self):
        cache = self.package("lark-cli")
        cache.write_bytes(b"bad")
        self.archive.write_bytes(b"bad")
        self.dst.parent.mkdir()
        self.dst.write_bytes(b"old")
        with self.assertRaisesRegex(ValueError, "校验失败"):
            install_lark(self.ctx)
        self.ctx.run.assert_called_once()
        self.assertEqual(self.dst.read_bytes(), b"old")

    def test_failed_copy_leaves_no_partial_installation(self):
        self.package("lark-cli")
        self.dst.parent.mkdir()
        self.dst.write_bytes(b"old")
        with (
            patch("bootstrap.shutil.copyfileobj", side_effect=OSError("disk full")),
            self.assertRaisesRegex(OSError, "disk full"),
        ):
            install_lark(self.ctx)
        self.assertEqual(self.dst.read_bytes(), b"old")
        self.assertEqual(list(self.dst.parent.iterdir()), [self.dst])

    def test_reject_missing_duplicate_and_link_members(self):
        for names, kind in [
            (["../lark-cli"], tarfile.REGTYPE),
            (["lark-cli", "./lark-cli"], tarfile.REGTYPE),
            (["lark-cli"], tarfile.SYMTYPE),
            (["lark-cli"], tarfile.LNKTYPE),
        ]:
            with self.subTest(names=names, kind=kind):
                self.package(*names, kind=kind)
                with self.assertRaisesRegex(ValueError, "普通文件"):
                    install_lark(self.ctx)
                self.assertFalse(self.dst.exists())

    def test_reject_symlink_directory_before_download(self):
        self.package("lark-cli")
        self.dst.parent.symlink_to(self.paths.root)
        with self.assertRaisesRegex(ValueError, "符号链接"):
            install_lark(self.ctx)
        self.ctx.run.assert_not_called()

    def test_distribution_locks_each_supported_platform(self):
        self.paths.locks = ROOT / "locks"
        checksums = set()
        for platform in ("linux-x64", "linux-arm64", "darwin-x64", "darwin-arm64"):
            self.ctx.platform = platform
            h, url = locked_asset(self.ctx, "lark")
            checksums.add(h)
            target = platform.replace("-x64", "-amd64")
            self.assertEqual(
                url,
                "https://github.com/larksuite/cli/releases/download/v1.0.101/"
                f"lark-cli-1.0.101-{target}.tar.gz",
            )
        self.assertEqual(len(checksums), 4)
        self.ctx.platform = "unsupported"
        with self.assertRaises(ValueError):
            install_lark(self.ctx)
        self.ctx.run.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
