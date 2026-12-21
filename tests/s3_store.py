"""Run identical byte-store tests with a deterministic S3 API and real SDK errors."""

import io
import sys
import unittest
from pathlib import Path
from uuid import uuid4
from threading import Lock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from store_contract import StoreContract, Missing, StoreError
from storage.base import OutcomeUnknown, Conflict, Rejected
from storage.s3 import S3Store
from botocore.exceptions import ClientError, ReadTimeoutError


def failure(code):
    raise ClientError(
        {"ResponseMetadata": {"HTTPStatusCode": code}, "Error": {"Code": str(code)}}, "test"
    )


class FakeS3:
    def __init__(self):
        self.db = {}
        self.lock = Lock()
        self.lists = 0

    def list_objects_v2(self, Bucket, Prefix, MaxKeys):
        self.lists += 1
        return {"KeyCount": int(any(k.startswith(Prefix) for k in self.db))}

    def get_object(self, Bucket, Key, IfNoneMatch=None):
        if Key not in self.db:
            failure(404)
        data, token = self.db[Key]
        if IfNoneMatch == token:
            failure(304)
        return {"Body": io.BytesIO(data), "ETag": token}

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None, IfMatch=None):
        assert (IfNoneMatch == "*") != bool(IfMatch)
        with self.lock:
            if (
                IfNoneMatch
                and Key in self.db
                or IfMatch
                and self.db.get(Key, (None, None))[1] != IfMatch
            ):
                failure(412)
            token = f'"{uuid4().hex}"'
            self.db[Key] = Body, token
        return {"ETag": token}


class S3Tests(StoreContract, unittest.TestCase):
    def clients(self):
        self.client = FakeS3()
        return [S3Store(self.client, "bucket", "test/private/") for _ in range(2)]

    def test_forbidden_and_lost_response(self):
        a, _ = self.clients()
        self.client.get_object = lambda **kw: failure(403)
        with self.assertRaises(StoreError):
            a.read("current")
        self.client.put_object = lambda **kw: failure(409)
        with self.assertRaises(Conflict):
            a.batch().replace_if("current", Missing(), b"a")

        def lost(**kw):
            raise ReadTimeoutError(endpoint_url="test")

        self.client.put_object = lost
        with self.assertRaises(OutcomeUnknown):
            a.batch().replace_if("current", Missing(), b"a")

    def test_definite_refusal(self):
        a, _ = self.clients()
        self.client.put_object = lambda **kw: failure(403)
        with self.assertRaises(Rejected):
            a.batch().replace_if("current", "token", b"body")

    def test_idle_no_list(self):
        a, b = self.clients()
        t = a.batch().replace_if("current", Missing(), b"ok")
        b.read("current", t)
        self.assertEqual(list(self.client.db), ["test/private/current"])
        self.assertEqual(self.client.lists, 0)


if __name__ == "__main__":
    unittest.main()
