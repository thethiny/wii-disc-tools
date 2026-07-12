"""ISO disc image reader/writer."""
import os

WII_DISC_SL = 4699979776
WII_DISC_DL = 8511160320


class IsoReader:
    def __init__(self, path):
        self.path = path
        self._f = open(path, 'rb')
        self._size = os.path.getsize(path)
        self._f.seek(0)
        self._header = self._f.read(0x100)

    @property
    def disc_id(self):
        return self._header[:6].decode('ascii')

    @property
    def disc_name(self):
        return self._header[0x20:0x60].split(b'\x00')[0].decode('ascii', errors='replace')

    @property
    def disc_header(self):
        return self._header

    @property
    def disc_size(self):
        return self._size

    def read_at(self, offset, length):
        self._f.seek(offset)
        return self._f.read(length)

    def close(self):
        if self._f:
            self._f.close()
            self._f = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class IsoWriter:
    def __init__(self, path, disc_size=WII_DISC_SL):
        self.path = path
        self.disc_size = disc_size
        self._f = open(path, 'wb')

    def write_at(self, offset, data):
        self._f.seek(offset)
        self._f.write(data)

    def finish(self):
        if self._f:
            self._f.seek(self.disc_size - 1)
            self._f.write(b'\x00')
            self._f.close()
            self._f = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.finish()
