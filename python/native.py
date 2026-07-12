"""ctypes bindings to wiitools.dll"""
import ctypes
import os
from ctypes import (c_char_p, c_uint8, c_uint16, c_uint32, c_uint64,
                    c_int, c_void_p, POINTER, Structure, byref)

class WbfsInodeInfo(Structure):
    _fields_ = [
        ("magic", c_uint8 * 4),
        ("n_hd_sec", c_uint32),
        ("hd_sec_sz_s", c_uint8),
        ("wbfs_sec_sz_s", c_uint8),
        ("wbfs_version", c_uint8),
        ("head_padding", c_uint8),
        ("info_version", c_uint32),
        ("itime", c_uint64),
        ("mtime", c_uint64),
        ("ctime", c_uint64),
        ("atime", c_uint64),
        ("dtime", c_uint64),
    ]

class WbfsInfo(Structure):
    _fields_ = [
        ("hd_sec_sz", c_uint32),
        ("wbfs_sec_sz", c_uint32),
        ("n_wbfs_sec", c_uint32),
        ("n_used_sec", c_uint32),
        ("disc_size", c_uint64),
        ("disc_header", c_uint8 * 0x100),
        ("disc_id", ctypes.c_char * 7),
        ("has_inode_info", c_int),
        ("inode_info", WbfsInodeInfo),
        ("wlba_table", c_uint16 * 8192),
        ("fbt", c_uint8 * 1024),
        ("fbt_bytes", c_uint32),
        ("n_wbfs_sec_total", c_uint32),
    ]

class NativeLib:
    def __init__(self):
        dll_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "build")
        dll_path = os.path.join(dll_dir, "wiitools.dll")
        if not os.path.exists(dll_path):
            raise FileNotFoundError(f"wiitools.dll not found at {dll_path}. Run build.py first.")
        self._lib = ctypes.CDLL(dll_path)
        self._setup()

    def _setup(self):
        L = self._lib

        L.wbfs_open.argtypes = [c_char_p, POINTER(c_void_p)]
        L.wbfs_open.restype = c_int

        L.wbfs_close.argtypes = [c_void_p]
        L.wbfs_close.restype = None

        L.wbfs_get_info.argtypes = [c_void_p, POINTER(WbfsInfo)]
        L.wbfs_get_info.restype = c_int

        L.wbfs_read_sector.argtypes = [c_void_p, c_uint32, POINTER(c_uint8)]
        L.wbfs_read_sector.restype = c_int

        L.wbfs_write_start.argtypes = [c_char_p, POINTER(c_uint8), c_uint64,
                                       c_uint8, POINTER(c_void_p)]
        L.wbfs_write_start.restype = c_int

        L.wbfs_write_sector.argtypes = [c_void_p, c_uint32, POINTER(c_uint8)]
        L.wbfs_write_sector.restype = c_int

        L.wbfs_write_finish.argtypes = [c_void_p]
        L.wbfs_write_finish.restype = c_int

        L.junk_fill.argtypes = [POINTER(c_uint8), c_uint64, POINTER(c_uint8), c_uint32]
        L.junk_fill.restype = None

        L.junk_compare.argtypes = [POINTER(c_uint8), c_uint64, POINTER(c_uint8), c_uint32]
        L.junk_compare.restype = c_int

        L.buf_is_zero.argtypes = [POINTER(c_uint8), c_uint32]
        L.buf_is_zero.restype = c_int

        L.sha1_calc.argtypes = [POINTER(c_uint8), c_uint32, c_uint8 * 20]
        L.sha1_calc.restype = None

    def wbfs_open(self, path):
        handle = c_void_p()
        ret = self._lib.wbfs_open(path.encode('utf-8'), byref(handle))
        if ret != 0:
            raise RuntimeError(f"wbfs_open failed: {ret}")
        return handle

    def wbfs_close(self, handle):
        self._lib.wbfs_close(handle)

    def wbfs_get_info(self, handle):
        info = WbfsInfo()
        ret = self._lib.wbfs_get_info(handle, byref(info))
        if ret != 0:
            raise RuntimeError(f"wbfs_get_info failed: {ret}")
        return info

    def wbfs_read_sector(self, handle, disc_idx, buf):
        return self._lib.wbfs_read_sector(handle, disc_idx, buf)

    def wbfs_write_start(self, path, disc_header, disc_size, sec_shift):
        handle = c_void_p()
        hdr = (c_uint8 * 0x100)(*disc_header[:0x100])
        ret = self._lib.wbfs_write_start(path.encode('utf-8'), hdr,
                                         disc_size, sec_shift, byref(handle))
        if ret != 0:
            raise RuntimeError(f"wbfs_write_start failed: {ret}")
        return handle

    def wbfs_write_sector(self, handle, disc_idx, data):
        buf = (c_uint8 * len(data)).from_buffer_copy(data)
        ret = self._lib.wbfs_write_sector(handle, disc_idx, buf)
        if ret != 0:
            raise RuntimeError(f"wbfs_write_sector failed: {ret}")

    def wbfs_write_finish(self, handle):
        ret = self._lib.wbfs_write_finish(handle)
        if ret != 0:
            raise RuntimeError(f"wbfs_write_finish failed: {ret}")

    def junk_fill(self, disc_id_bytes, disc_offset, length):
        disc_id = (c_uint8 * 6)(*disc_id_bytes[:6])
        buf = (c_uint8 * length)()
        self._lib.junk_fill(disc_id, disc_offset, buf, length)
        return bytes(buf)

    def junk_compare(self, disc_id_bytes, disc_offset, data):
        disc_id = (c_uint8 * 6)(*disc_id_bytes[:6])
        buf = (c_uint8 * len(data)).from_buffer_copy(data)
        return self._lib.junk_compare(disc_id, disc_offset, buf, len(data))

    def is_zero(self, data):
        buf = (c_uint8 * len(data)).from_buffer_copy(data)
        return self._lib.buf_is_zero(buf, len(data))

    def convert_iso_to_wbfs(self, iso_path, wbfs_path, disc_size=0, sec_shift=21, progress_cb=None):
        PROGRESS_FN = ctypes.CFUNCTYPE(None, c_uint32, c_uint32, c_void_p)
        cb = PROGRESS_FN(lambda d, t, u: progress_cb(d, t)) if progress_cb else PROGRESS_FN(0)
        self._lib.convert_iso_to_wbfs.argtypes = [c_char_p, c_char_p, c_uint64, c_uint8, PROGRESS_FN, c_void_p]
        self._lib.convert_iso_to_wbfs.restype = c_int
        ret = self._lib.convert_iso_to_wbfs(
            iso_path.encode('utf-8'), wbfs_path.encode('utf-8'),
            disc_size, sec_shift, cb, None)
        if ret != 0:
            raise RuntimeError(f"convert_iso_to_wbfs failed: {ret}")

    def convert_wbfs_to_iso(self, wbfs_path, iso_path, regen_junk=False, progress_cb=None):
        PROGRESS_FN = ctypes.CFUNCTYPE(None, c_uint32, c_uint32, c_void_p)
        cb = PROGRESS_FN(lambda d, t, u: progress_cb(d, t)) if progress_cb else PROGRESS_FN(0)
        self._lib.convert_wbfs_to_iso.argtypes = [c_char_p, c_char_p, c_int, PROGRESS_FN, c_void_p]
        self._lib.convert_wbfs_to_iso.restype = c_int
        ret = self._lib.convert_wbfs_to_iso(
            wbfs_path.encode('utf-8'), iso_path.encode('utf-8'),
            1 if regen_junk else 0, cb, None)
        if ret != 0:
            raise RuntimeError(f"convert_wbfs_to_iso failed: {ret}")


_lib = None

def get_native():
    global _lib
    if _lib is None:
        _lib = NativeLib()
    return _lib
