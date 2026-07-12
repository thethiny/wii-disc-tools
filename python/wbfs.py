"""WBFS format reader/writer using C backend."""
import ctypes
from ctypes import c_uint8
from .native import get_native

WII_DISC_SIZE = 4699979776


class WbfsReader:
    def __init__(self, path):
        self.path = path
        self._native = get_native()
        self._handle = self._native.wbfs_open(path)
        self._info = self._native.wbfs_get_info(self._handle)

    @property
    def disc_id(self):
        return self._info.disc_id.decode('ascii')

    @property
    def disc_name(self):
        raw = bytes(self._info.disc_header[0x20:0x60])
        return raw.split(b'\x00')[0].decode('ascii', errors='replace')

    @property
    def disc_header(self):
        return bytes(self._info.disc_header)

    @property
    def wbfs_sec_sz(self):
        return self._info.wbfs_sec_sz

    @property
    def n_sectors(self):
        return self._info.n_wbfs_sec

    @property
    def n_used(self):
        return self._info.n_used_sec

    @property
    def disc_size(self):
        return self._info.disc_size

    def sector_is_used(self, disc_idx):
        return self._info.wlba_table[disc_idx] != 0

    def read_sector(self, disc_idx):
        buf = (c_uint8 * self.wbfs_sec_sz)()
        ret = self._native.wbfs_read_sector(self._handle, disc_idx, buf)
        return bytes(buf), (ret == 0)

    def close(self):
        if self._handle:
            self._native.wbfs_close(self._handle)
            self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class WbfsWriter:
    def __init__(self, path, disc_header, disc_size=WII_DISC_SIZE, sec_shift=21):
        self._native = get_native()
        self._handle = self._native.wbfs_write_start(path, disc_header,
                                                     disc_size, sec_shift)
        self._sec_sz = 1 << sec_shift

    def write_sector(self, disc_idx, data):
        self._native.wbfs_write_sector(self._handle, disc_idx, data)

    def finish(self):
        if self._handle:
            self._native.wbfs_write_finish(self._handle)
            self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.finish()
