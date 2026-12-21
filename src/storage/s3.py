"""S3 adapter. The only publication point is a conditional single-object PUT."""

from contextlib import closing

from botocore.exceptions import BotoCoreError, ClientError

from .base import Batch, Conflict, Missing, OutcomeUnknown, Rejected, StoreError, Unchanged, Value


def status(error):
    return error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")


class S3Store:
    def __init__(self, client, bucket, prefix):
        self.client, self.bucket = client, bucket
        self.prefix = prefix.rstrip("/") + "/" if prefix else ""

    def is_empty(self):
        try:
            page = self.client.list_objects_v2(Bucket=self.bucket, Prefix=self.prefix, MaxKeys=1)
            return page["KeyCount"] == 0
        except (BotoCoreError, ClientError, KeyError) as exc:
            raise StoreError("无法确认 S3 前缀为空，请检查列举权限") from exc

    def read(self, key, if_changed_since=None):
        condition = {"IfNoneMatch": if_changed_since} if if_changed_since else {}
        try:
            result = self.client.get_object(
                Bucket=self.bucket, Key=self.prefix + key, **condition
            )
            with closing(result["Body"]) as body:
                return Value(body.read(), result["ETag"])
        except ClientError as exc:
            if status(exc) == 304 and if_changed_since:
                return Unchanged()
            if status(exc) == 404 and exc.response["Error"]["Code"] in (
                "NoSuchKey",
                "404",
                "NotFound",
            ):
                return Missing()
            raise StoreError(f"S3 读取失败（HTTP {status(exc)}）") from exc
        except (BotoCoreError, OSError, KeyError) as exc:
            raise StoreError("无法读取完整的 S3 对象") from exc

    def read_many(self, keys):
        for key in keys:
            value = self.read(key)
            if not isinstance(value, Value):
                raise StoreError("快照引用的 S3 对象不存在")
            yield key, value.data

    def batch(self):
        return S3Batch(self)


class S3Batch(Batch):
    def put(self, key, data):
        try:
            self.swap(key, Missing(), data)
        except Conflict:
            previous = self.store.read(key)
            if not isinstance(previous, Value) or previous.data != data:
                raise StoreError("无法确认 S3 不可变对象的一致性") from None

    def swap(self, key, expected, data):
        condition = (
            {"IfNoneMatch": "*"} if isinstance(expected, Missing) else {"IfMatch": expected}
        )
        try:
            result = self.store.client.put_object(
                Bucket=self.store.bucket, Key=self.store.prefix + key, Body=data, **condition
            )
            return result["ETag"]
        except ClientError as exc:
            code = status(exc)
            if code in (409, 412):
                raise Conflict("S3 对象已发生变化") from exc
            if code in (401, 403) and not exc.response["ResponseMetadata"].get("RetryAttempts"):
                raise Rejected("S3 拒绝写入，请检查凭证及桶权限") from exc
            if code and code >= 500:
                raise OutcomeUnknown("S3 写入结果待确认") from exc
            raise StoreError(f"S3 写入失败（HTTP {code}）") from exc
        except (BotoCoreError, OSError, KeyError) as exc:
            raise OutcomeUnknown("S3 写入结果待确认") from exc
