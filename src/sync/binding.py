"""Pin one installation to a single authenticated archive, independent of its cache."""

import hashlib
import hmac
import json
from uuid import uuid4

from archive.validation import safe
from utils.filesystem import encode, write


class Binding:
    def __init__(self, progress, identity, vault):
        self.path = safe(progress / "binding.v1")
        self.key = vault.names
        self.identity = hashlib.sha256(encode(identity)).hexdigest()
        self.archive = None
        self.writer = uuid4().hex
        if self.path.exists():
            data = self.path.read_bytes()
            if not hmac.compare_digest(data[:32], self._sign(data[32:])):
                raise ValueError("本机密钥或存储绑定已改变")
            binding = json.loads(data[32:])
            if binding["identity"] != self.identity:
                raise ValueError("已绑定其他存储目标，请使用独立目录")
            self.archive = binding["archive"]
            self.writer = binding["writer"]

    def _sign(self, raw):
        return hmac.digest(self.key, b"traceleaf/binding-v1\0" + raw, "sha256")

    def check(self, archive):
        if self.archive is None:
            body = encode(dict(archive=archive, writer=self.writer, identity=self.identity))
            write(self.path, self._sign(body) + body)
            self.archive = archive
        elif self.archive != archive:
            raise ValueError("远端归档已替换，拒绝混用")
