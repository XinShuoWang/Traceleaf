"""Opt-in contract test. Only writes under an explicit test prefix and random child."""

import os
import sys
import unittest
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from store_contract import StoreContract
from storage.s3 import S3Store
import boto3


@unittest.skipUnless(
    os.getenv("TL_TEST_BUCKET") and os.getenv("TL_TEST_PREFIX", "").strip("/"),
    "未配置隔离的 TL_TEST_BUCKET 和 TL_TEST_PREFIX，未执行真实 S3 测试",
)
class LiveContract(StoreContract, unittest.TestCase):
    def clients(self):
        prefix = os.environ["TL_TEST_PREFIX"].strip("/") + "/" + uuid4().hex
        return [
            S3Store(boto3.Session().client("s3"), os.environ["TL_TEST_BUCKET"], prefix)
            for _ in range(2)
        ]


if __name__ == "__main__":
    unittest.main(verbosity=2)
