"""Bounded type-only parser for test TLS proxy; never expose frame payloads."""
import struct


class FrontendFrames:
    def __init__(self, record):
        self._record = record
        self._buffer = bytearray()
        self._startup = True
        self._recorded = False

    def feed(self, data):
        self._buffer.extend(data)
        while True:
            if not self._startup and self._buffer and not self._recorded:
                self._record(bytes(self._buffer[:1]).decode("ascii", "strict"))
                self._recorded = True
            header = 4 if self._startup else 5
            if len(self._buffer) < header:
                break
            size = struct.unpack("!I", self._buffer[0:4] if self._startup else self._buffer[1:5])[0]
            if not (8 if self._startup else 4) <= size <= 65536:
                raise ValueError("FRAME_SIZE")
            total = size if self._startup else size + 1
            if len(self._buffer) < total:
                break
            if self._startup:
                self._startup = False
            else:
                self._recorded = False
            del self._buffer[:total]

    def finish(self):
        if self._buffer or self._startup:
            raise ValueError("PROTOCOL_TRUNCATED")
