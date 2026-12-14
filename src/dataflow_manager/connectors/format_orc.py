"""Bound ORC framing before dispatch to C++. Metadata is untrusted.

Read only varints and length-delimited fields in the small ORC PostScript,
then use the decoder's uncompressed FileTail to locate stripe streams.
Reject over-budget block counts before read_stripe allocates its output.
"""
from .sdk import ConnectorError

MIB = 1 << 20


def _limit(condition):
    if not condition:
        raise ConnectorError("resource_limit")


def _fields(data):
    result = {}
    i = 0

    def varint():
        nonlocal i
        value = 0
        for shift in range(0, 64, 7):
            byte = data[i]
            i += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
        raise ConnectorError("conversion_error")

    while i < len(data):
        key = varint()
        if key & 7 == 0:
            value = varint()
        elif key & 7 == 2:
            size = varint()
            value = data[i:i + size]
            i += size
            _limit(i <= len(data))
        else:
            raise ConnectorError("unsupported_operation")
        values = result.setdefault(key >> 3, [])
        _limit(len(values) < 4096)
        values.append(value)
    return result


def _one(fields, key, default=None):
    values = fields.get(key, [default])
    if len(values) != 1:
        raise ConnectorError("conversion_error")
    return values[0]


def _budget(source, start, length, block_size, limit):
    if not block_size:
        _limit(length <= limit)
        return length
    end = start + length
    total = 0
    while start < end:
        source.seek(start)
        header = source.read(3)
        if len(header) != 3:
            raise ConnectorError("conversion_error")
        packet = int.from_bytes(header, "little")
        size = packet >> 1
        _limit(0 < size <= block_size)
        total += size if packet & 1 else block_size
        start += 3 + size
        _limit(total <= limit and start <= end)
    return total


def preflight(source):
    source.seek(-1, 2)
    end = source.tell()
    length = source.read(1)[0]
    source.seek(end - length)
    postscript = _fields(source.read(length))
    codec = _one(postscript, 2, 0)
    if codec not in (0, 2, 5):
        raise ConnectorError("unsupported_operation")
    chunk = _one(postscript, 3, 256 << 10)
    _limit(1 <= chunk <= MIB)
    block = chunk if codec else 0
    tail = _one(postscript, 1) + _one(postscript, 5, 0)
    start = end - length - tail
    _limit(3 <= start and 0 < tail <= 4 * MIB)
    _budget(source, start, tail, block, 8 * MIB)
    source.seek(0)
    return start, block


def check_stripes(source, file, start, block):
    tail = _fields(file.reader.serialized_file_tail())
    footer = _fields(_one(tail, 2))
    stripes = footer.get(3, [])
    _limit(len(stripes) == file.nstripes and len(footer.get(4, [])) <= 512)
    total = 0
    previous = 3
    rows = 0
    for entry in stripes:
        stripe = _fields(entry)
        offset = _one(stripe, 1)
        length = sum(_one(stripe, i) for i in (2, 3, 4))
        n = _one(stripe, 5)
        _limit(previous <= offset and offset + length <= start)
        _limit(n * len(footer.get(4, [])) <= 2000000)
        rows += n
        total += _budget(source, offset, length, block, 32 * MIB)
        _limit(total <= 128 * MIB)
        previous = offset + length
    _limit(rows == file.nrows)
    # Bound declared element counts and variable-length dictionaries, even
    # when very short RLE sequences reference the same string many times.
    declared_bytes = 0
    for column in footer.get(7, []):
        stats = _fields(column)
        _limit(_one(stats, 1, 0) <= 2000000)
        for tag, size_tag in ((4, 3), (8, 1)):
            if tag in stats:
                encoded = _one(_fields(_one(stats, tag)), size_tag, 0)
                _limit(not encoded & 1)
                declared_bytes += encoded >> 1
    _limit(declared_bytes <= 32 * MIB)
    source.seek(0)
