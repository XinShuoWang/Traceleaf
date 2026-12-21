import base64
import hmac
import re

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESSIV
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .compression import pack, unpack
from .paths import check_hour

DOMAIN = b"traceleaf/v1"


def parse_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}=", value):
        raise ValueError(
            "需要共享 key。仅第一台机器执行 ./traceleaf keygen，其他机器复制相同配置值。"
        )
    raw = base64.urlsafe_b64decode(value)
    if base64.urlsafe_b64encode(raw).decode() != value or len(set(raw)) < 8:
        raise ValueError("密钥格式无效，请使用 keygen 生成的随机值")
    return raw


class Vault:
    def __init__(self, value):
        key = parse_key(value)
        material = HKDF(algorithm=hashes.SHA256(), length=96, salt=None, info=DOMAIN).derive(key)
        self.aead = AESSIV(material[:64])
        self.names = material[64:]

    def name(self, path, hour):
        bucket = hour.encode("ascii")
        check_hour(bucket)
        prefix = bucket + b"/"
        path = path + b"\0" + bucket
        return prefix + hmac.digest(self.names, path, "sha256").hex().encode() + b".tl"

    def encrypt(self, path, body, hour):
        name = self.name(path, hour)
        return name, self.seal(name, pack(path + b"\0" + body))

    def seal(self, name, payload):
        return self.aead.encrypt(payload, [DOMAIN, name])

    def open_record(self, name, b):
        try:
            payload = self.aead.decrypt(b, [DOMAIN, name])
        except InvalidTag as error:
            raise ValueError("密文认证失败，已停止同步") from error
        return payload, unpack(payload)

    def decode(self, name, plain):
        p, sep, body = plain.partition(b"\0")
        hour = name.rpartition(b"/")[0].decode("ascii")
        if not sep or self.name(p, hour) != name:
            raise ValueError("记录名称校验失败")
        return p, body

    def seal_inventory(self, raw):
        return self.seal(b"traceleaf/current-v1", raw)

    def open_inventory(self, data):
        try:
            return self.aead.decrypt(data, [DOMAIN, b"traceleaf/current-v1"])
        except InvalidTag as exc:
            raise ValueError("快照认证失败，请检查密钥及远端清单") from exc
