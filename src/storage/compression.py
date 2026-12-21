import zlib

# Raw v1 payloads start with a nonempty path. A leading NUL reserves
# versioned envelopes without changing object names, keys, or associated data.
ZLIB_V1 = b"\0TLZ1"
HEADER = len(ZLIB_V1) + 4
MAX_EXPANDED = 512 * 1024 * 1024


def pack(raw):
    if len(raw) <= HEADER or len(raw) > MAX_EXPANDED:
        return raw
    stream = zlib.compress(raw, level=6)
    if len(stream) + HEADER >= len(raw):
        return raw
    return ZLIB_V1 + len(raw).to_bytes(4, "big") + stream


def unpack(payload):
    """Called only after AES-SIV authentication, never on raw remote input."""
    if not payload.startswith(b"\0"):
        return payload
    if not payload.startswith(ZLIB_V1) or len(payload) <= HEADER:
        raise ValueError("未知或不完整的压缩格式")
    length = int.from_bytes(payload[len(ZLIB_V1) : HEADER], "big")
    if not len(payload) < length <= MAX_EXPANDED:
        raise ValueError("压缩记录长度异常")
    stream = zlib.decompressobj()
    try:
        raw = stream.decompress(payload[HEADER:], length + 1)
    except zlib.error as exc:
        raise ValueError("压缩数据损坏") from exc
    if (
        len(raw) != length
        or not stream.eof
        or stream.unused_data
        or stream.unconsumed_tail
    ):
        raise ValueError("压缩数据不完整或长度不符")
    return raw
