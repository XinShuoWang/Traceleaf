"""Reuse the two-machine merge and recovery cases without running Git."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hourly_sync
import lark_sync
import extensions
from s3_store import FakeS3


class S3Hosts:
    def init_remote(self):
        session = self.enterContext(patch("boto3.Session"))
        session.return_value.client.return_value = FakeS3()

    def target(self):
        return dict(type="s3", bucket="test", prefix="notes", region="us-east-1")

    def prepare_client(self, ctx):
        self.assertFalse(ctx.paths.git.exists())


class Hourly(S3Hosts, hourly_sync.HourlySync):
    pass


class Lark(S3Hosts, lark_sync.LarkSync):
    pass


class Recovery(S3Hosts, extensions.Extensions):
    pass


if __name__ == "__main__":
    unittest.main()
