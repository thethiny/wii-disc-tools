import struct

LFG_K = 521
LFG_J = 32
SEED_SIZE = 17


def _swap32(v):
    return ((v & 0xFF) << 24) | ((v & 0xFF00) << 8) | \
           ((v & 0xFF0000) >> 8) | ((v >> 24) & 0xFF)


class LaggedFibonacciGenerator:
    def __init__(self):
        self.buffer = [0] * LFG_K
        self.position_bytes = 0

    def set_seed(self, seed_bytes):
        self.position_bytes = 0
        for i in range(SEED_SIZE):
            self.buffer[i] = struct.unpack_from('>I', seed_bytes, i * 4)[0]
        self._initialize()

    def _initialize(self):
        for i in range(SEED_SIZE, LFG_K):
            self.buffer[i] = (
                ((self.buffer[i - 17] << 23) & 0xFFFFFFFF) ^
                (self.buffer[i - 16] >> 9) ^
                self.buffer[i - 1]
            ) & 0xFFFFFFFF

        for i in range(LFG_K):
            x = self.buffer[i]
            x = _swap32((x & 0xFF00FFFF) | ((x >> 2) & 0x00FF0000))
            self.buffer[i] = x

        for _ in range(4):
            self._forward_state()

    def _forward_state(self):
        for i in range(LFG_J):
            self.buffer[i] ^= self.buffer[i + LFG_K - LFG_J]
        for i in range(LFG_J, LFG_K):
            self.buffer[i] ^= self.buffer[i - LFG_J]

    def _buffer_bytes(self):
        out = bytearray(LFG_K * 4)
        for i in range(LFG_K):
            struct.pack_into('<I', out, i * 4, self.buffer[i])
        return out

    def forward(self, count):
        self.position_bytes += count
        buf_size = LFG_K * 4
        while self.position_bytes >= buf_size:
            self._forward_state()
            self.position_bytes -= buf_size

    def get_bytes(self, count):
        out = bytearray(count)
        pos = 0
        buf_size = LFG_K * 4
        while pos < count:
            buf = self._buffer_bytes()
            length = min(count - pos, buf_size - self.position_bytes)
            out[pos:pos + length] = buf[self.position_bytes:self.position_bytes + length]
            self.position_bytes += length
            pos += length
            if self.position_bytes >= buf_size:
                self._forward_state()
                self.position_bytes = 0
        return bytes(out)


def rvz_unpack(data, data_offset):
    out = bytearray()
    pos = 0
    running_offset = data_offset

    while pos < len(data):
        if pos + 4 > len(data):
            break
        size_raw = struct.unpack_from('>I', data, pos)[0]
        pos += 4

        is_junk = (size_raw & 0x80000000) != 0
        size = size_raw & 0x7FFFFFFF

        if is_junk:
            if pos + 68 > len(data):
                break
            seed = data[pos:pos + 68]
            pos += 68

            lfg = LaggedFibonacciGenerator()
            lfg.set_seed(seed)
            lfg.forward(running_offset % 0x8000)
            out.extend(lfg.get_bytes(size))
        else:
            if pos + size > len(data):
                out.extend(data[pos:])
                break
            out.extend(data[pos:pos + size])
            pos += size

        running_offset += size

    return bytes(out)
