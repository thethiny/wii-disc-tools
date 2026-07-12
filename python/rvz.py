"""RVZ format reader/writer.

Based on Dolphin's WIA/RVZ format. All multi-byte values are big-endian.
Tables (raw data entries, group entries) are zstd-compressed in RVZ files.
"""
import struct
import hashlib
import bz2
import lzma
import zstandard

COMP_NONE  = 0
COMP_PURGE = 1
COMP_BZIP2 = 2
COMP_LZMA  = 3
COMP_LZMA2 = 4
COMP_ZSTD  = 5

COMP_NAMES = {0: 'none', 1: 'purge', 2: 'bzip2', 3: 'lzma', 4: 'lzma2', 5: 'zstd'}

HEADER1_SIZE = 0x48
HEADER2_SIZE = 0xDC
RAW_DATA_ENTRY_SIZE = 24
RVZ_GROUP_ENTRY_SIZE = 12


class RvzHeader1:
    def __init__(self, data):
        self.magic = data[0:4]
        self.version = struct.unpack_from('>I', data, 4)[0]
        self.version_compat = struct.unpack_from('>I', data, 8)[0]
        self.header2_size = struct.unpack_from('>I', data, 12)[0]
        self.header2_hash = data[0x10:0x24]
        self.iso_file_size = struct.unpack_from('>Q', data, 0x24)[0]
        self.wia_file_size = struct.unpack_from('>Q', data, 0x2C)[0]
        self.header1_hash = data[0x34:0x48]


class RvzHeader2:
    def __init__(self, data):
        self.disc_type = struct.unpack_from('>I', data, 0x00)[0]
        self.compression_type = struct.unpack_from('>I', data, 0x04)[0]
        self.compression_level = struct.unpack_from('>i', data, 0x08)[0]
        self.chunk_size = struct.unpack_from('>I', data, 0x0C)[0]
        self.disc_header = data[0x10:0x90]

        self.n_partition_entries = struct.unpack_from('>I', data, 0x90)[0]
        self.partition_entry_size = struct.unpack_from('>I', data, 0x94)[0]
        self.partition_entries_offset = struct.unpack_from('>Q', data, 0x98)[0]
        self.partition_entries_hash = data[0xA0:0xB4]

        self.n_raw_data_entries = struct.unpack_from('>I', data, 0xB4)[0]
        self.raw_data_entries_offset = struct.unpack_from('>Q', data, 0xB8)[0]
        self.raw_data_entries_size = struct.unpack_from('>I', data, 0xC0)[0]

        self.n_group_entries = struct.unpack_from('>I', data, 0xC4)[0]
        self.group_entries_offset = struct.unpack_from('>Q', data, 0xC8)[0]
        self.group_entries_size = struct.unpack_from('>I', data, 0xD0)[0]

        self.compressor_data_size = data[0xD4]
        self.compressor_data = data[0xD5:0xDC]


class RawDataEntry:
    def __init__(self, data, offset=0):
        self.data_offset = struct.unpack_from('>Q', data, offset)[0]
        self.data_size = struct.unpack_from('>Q', data, offset + 8)[0]
        self.group_index = struct.unpack_from('>I', data, offset + 16)[0]
        self.n_groups = struct.unpack_from('>I', data, offset + 20)[0]


class GroupEntry:
    def __init__(self, data, offset=0):
        self.data_offset = struct.unpack_from('>I', data, offset)[0]
        raw_size = struct.unpack_from('>I', data, offset + 4)[0]
        self.is_encrypted = (raw_size & 0x80000000) != 0
        self.data_size = raw_size & 0x7FFFFFFF
        self.rvz_packed_size = struct.unpack_from('>I', data, offset + 8)[0]


class PartitionDataEntry:
    def __init__(self, data, offset=0):
        self.first_sector = struct.unpack_from('>I', data, offset)[0]
        self.n_sectors = struct.unpack_from('>I', data, offset + 4)[0]
        self.group_index = struct.unpack_from('>I', data, offset + 8)[0]
        self.n_groups = struct.unpack_from('>I', data, offset + 12)[0]


class PartitionEntry:
    def __init__(self, data, offset=0):
        self.partition_key = data[offset:offset+16]
        self.data_entries = [
            PartitionDataEntry(data, offset + 16),
            PartitionDataEntry(data, offset + 32),
        ]


def _decompress_table(f, offset, compressed_size):
    f.seek(offset)
    compressed = f.read(compressed_size)
    dctx = zstandard.ZstdDecompressor()
    return dctx.decompress(compressed, max_output_size=16 * 1024 * 1024)


def _rvz_unpack(data, packed_size, chunk_size):
    """Unpack RVZ partition data.

    In RVZ, partition groups store only the 0x7C00 bytes of data per sector
    (hash headers removed). The packed_size tells us how many bytes of the
    decompressed data are actual packed content. The data is organized as
    groups of 64 sectors, each with 0x7C00 bytes of data content.

    For partition data, we just return the data as-is since we handle
    re-encryption in the converter. The packed format simply means the
    hash blocks (0x400 bytes per sector) have been stripped.
    """
    return data


ZSTD_MAGIC = b'\x28\xb5\x2f\xfd'

def _decompress_group_data(data, comp_type, chunk_size):
    if comp_type == COMP_NONE:
        return data
    elif comp_type == COMP_BZIP2:
        if data[:3] != b'BZh':
            return data
        return bz2.decompress(data)
    elif comp_type == COMP_LZMA or comp_type == COMP_LZMA2:
        return lzma.decompress(data)
    elif comp_type == COMP_ZSTD:
        if len(data) < 4 or data[:4] != ZSTD_MAGIC:
            return data
        dctx = zstandard.ZstdDecompressor()
        try:
            return dctx.decompress(data, max_output_size=4 * 1024 * 1024)
        except zstandard.ZstdError:
            return dctx.stream_reader(data).read()
    else:
        raise ValueError(f"Unsupported compression type: {comp_type}")


def _compress_data(data, comp_type, comp_level):
    if comp_type == COMP_NONE:
        return data
    elif comp_type == COMP_BZIP2:
        return bz2.compress(data, compresslevel=min(comp_level, 9))
    elif comp_type == COMP_LZMA:
        return lzma.compress(data, preset=min(comp_level, 9))
    elif comp_type == COMP_ZSTD:
        cctx = zstandard.ZstdCompressor(level=comp_level)
        return cctx.compress(data)
    else:
        raise ValueError(f"Unsupported compression type: {comp_type}")


class RvzReader:
    def __init__(self, path):
        self.path = path
        self._f = open(path, 'rb')
        self._read_headers()
        self._read_tables()

    def _read_headers(self):
        self._f.seek(0)
        h1_data = self._f.read(HEADER1_SIZE)
        self.header1 = RvzHeader1(h1_data)

        h2_data = self._f.read(self.header1.header2_size)
        self.header2 = RvzHeader2(h2_data)

    def _read_tables(self):
        h2 = self.header2

        # Partition entries (not compressed — stored directly)
        self.partition_entries = []
        self._f.seek(h2.partition_entries_offset)
        for i in range(h2.n_partition_entries):
            pdata = self._f.read(h2.partition_entry_size)
            self.partition_entries.append(PartitionEntry(pdata))

        # Raw data entries (zstd-compressed in RVZ)
        raw_decompressed = _decompress_table(
            self._f, h2.raw_data_entries_offset, h2.raw_data_entries_size)
        self.raw_data_entries = []
        for i in range(h2.n_raw_data_entries):
            self.raw_data_entries.append(
                RawDataEntry(raw_decompressed, i * RAW_DATA_ENTRY_SIZE))

        # Group entries (zstd-compressed in RVZ)
        grp_decompressed = _decompress_table(
            self._f, h2.group_entries_offset, h2.group_entries_size)
        self.group_entries = []
        for i in range(h2.n_group_entries):
            self.group_entries.append(
                GroupEntry(grp_decompressed, i * RVZ_GROUP_ENTRY_SIZE))

    @property
    def disc_id(self):
        return self.header2.disc_header[:6].decode('ascii')

    @property
    def disc_name(self):
        return self.header2.disc_header[0x20:0x60].split(b'\x00')[0].decode('ascii', errors='replace')

    @property
    def disc_size(self):
        return self.header1.iso_file_size

    @property
    def disc_header(self):
        return self.header2.disc_header

    @property
    def compression_type(self):
        return self.header2.compression_type

    @property
    def chunk_size(self):
        return self.header2.chunk_size

    def read_group(self, group_idx):
        ge = self.group_entries[group_idx]
        if ge.data_size == 0:
            return None

        file_offset = ge.data_offset << 2
        self._f.seek(file_offset)
        compressed = self._f.read(ge.data_size)

        decompressed = _decompress_group_data(
            compressed, self.header2.compression_type, self.header2.chunk_size)

        if ge.rvz_packed_size > 0:
            decompressed = _rvz_unpack(decompressed, ge.rvz_packed_size,
                                       self.header2.chunk_size)

        return decompressed

    def iter_disc_data(self, progress_cb=None):
        """Yield (disc_offset, data_or_none) for each group across all raw data entries.

        data_or_none is None for empty groups (junk/unused regions).
        """
        total_groups = self.header2.n_group_entries
        done = 0

        for rde in self.raw_data_entries:
            chunk = self.header2.chunk_size
            # Groups are chunk-aligned; the first group may start before data_offset
            disc_off = (rde.data_offset // chunk) * chunk
            for gi in range(rde.n_groups):
                group_idx = rde.group_index + gi
                data = self.read_group(group_idx)
                yield disc_off, data

                disc_off += len(data) if data else chunk

                done += 1
                if progress_cb:
                    progress_cb(done, total_groups)

    def close(self):
        if self._f:
            self._f.close()
            self._f = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class RvzWriter:
    """Writes an RVZ file.

    Usage:
        with RvzWriter(path, disc_header, disc_size) as w:
            w.begin_raw_data(disc_offset, total_size)
            w.write_group(data)  # or w.write_empty_group()
            ...
            w.end_raw_data()
            w.finalize()
    """
    def __init__(self, path, disc_header_0x80, disc_size,
                 comp_type=COMP_ZSTD, comp_level=5, chunk_size=131072):
        self.path = path
        self._disc_header = disc_header_0x80[:0x80]
        self._disc_size = disc_size
        self._comp_type = comp_type
        self._comp_level = comp_level
        self._chunk_size = chunk_size

        self._f = open(path, 'wb')
        self._raw_data_entries = []
        self._group_entries = []
        self._partition_entries_data = b''

        self._cur_raw_offset = 0
        self._cur_raw_size = 0
        self._cur_raw_group_start = 0
        self._cur_raw_n_groups = 0
        self._in_raw = False

        # Reserve space for headers — will rewrite at finalize
        self._f.write(b'\x00' * (HEADER1_SIZE + HEADER2_SIZE))

    def set_partition_entries(self, data):
        self._partition_entries_data = data

    def begin_raw_data(self, disc_offset, total_size):
        self._cur_raw_offset = disc_offset
        self._cur_raw_size = total_size
        self._cur_raw_group_start = len(self._group_entries)
        self._cur_raw_n_groups = 0
        self._in_raw = True

    def _align4(self):
        pos = self._f.tell()
        pad = (4 - (pos % 4)) % 4
        if pad:
            self._f.write(b'\x00' * pad)

    def write_group(self, data):
        if not data:
            self.write_empty_group()
            return

        self._align4()
        file_offset = self._f.tell()
        compressed = _compress_data(data, self._comp_type, self._comp_level)

        if len(compressed) >= len(data):
            self._f.write(data)
            self._group_entries.append({
                'data_offset': file_offset >> 2,
                'data_size': len(data) | 0x80000000,
                'rvz_packed_size': 0,
            })
        else:
            self._f.write(compressed)
            self._group_entries.append({
                'data_offset': file_offset >> 2,
                'data_size': len(compressed),
                'rvz_packed_size': 0,
            })

        self._cur_raw_n_groups += 1

    def write_empty_group(self):
        pos = self._f.tell()
        self._group_entries.append({
            'data_offset': pos >> 2,
            'data_size': 0,
            'rvz_packed_size': 0,
        })
        self._cur_raw_n_groups += 1

    def end_raw_data(self):
        self._raw_data_entries.append({
            'data_offset': self._cur_raw_offset,
            'data_size': self._cur_raw_size,
            'group_index': self._cur_raw_group_start,
            'n_groups': self._cur_raw_n_groups,
        })
        self._in_raw = False

    def finalize(self):
        # Write partition entries
        part_offset = self._f.tell()
        part_data = self._partition_entries_data
        self._f.write(part_data)
        part_hash = hashlib.sha1(part_data).digest() if part_data else b'\x00' * 20

        # Serialize and compress raw data entries
        raw_data = b''
        for rde in self._raw_data_entries:
            raw_data += struct.pack('>QQII',
                                    rde['data_offset'], rde['data_size'],
                                    rde['group_index'], rde['n_groups'])
        cctx = zstandard.ZstdCompressor(level=self._comp_level)
        raw_compressed = cctx.compress(raw_data)
        raw_offset = self._f.tell()
        self._f.write(raw_compressed)

        # Serialize and compress group entries
        grp_data = b''
        for ge in self._group_entries:
            grp_data += struct.pack('>III',
                                    ge['data_offset'], ge['data_size'],
                                    ge['rvz_packed_size'])
        grp_compressed = cctx.compress(grp_data)
        grp_offset = self._f.tell()
        self._f.write(grp_compressed)

        file_size = self._f.tell()

        # Build Header2
        h2 = bytearray(HEADER2_SIZE)
        struct.pack_into('>I', h2, 0x00, 2)  # disc_type = Wii
        struct.pack_into('>I', h2, 0x04, self._comp_type)
        struct.pack_into('>i', h2, 0x08, self._comp_level)
        struct.pack_into('>I', h2, 0x0C, self._chunk_size)
        h2[0x10:0x90] = self._disc_header.ljust(0x80, b'\x00')

        struct.pack_into('>I', h2, 0x90, 0 if not part_data else 1)
        struct.pack_into('>I', h2, 0x94, len(part_data))
        struct.pack_into('>Q', h2, 0x98, part_offset)
        h2[0xA0:0xB4] = part_hash

        struct.pack_into('>I', h2, 0xB4, len(self._raw_data_entries))
        struct.pack_into('>Q', h2, 0xB8, raw_offset)
        struct.pack_into('>I', h2, 0xC0, len(raw_compressed))

        struct.pack_into('>I', h2, 0xC4, len(self._group_entries))
        struct.pack_into('>Q', h2, 0xC8, grp_offset)
        struct.pack_into('>I', h2, 0xD0, len(grp_compressed))

        h2[0xD4] = 0  # compressor_data_size
        h2_bytes = bytes(h2)
        h2_hash = hashlib.sha1(h2_bytes).digest()

        # Compute ISO hash placeholder (would need full ISO for real hash)
        iso_hash = b'\x00' * 20

        # Build Header1
        h1 = bytearray(HEADER1_SIZE)
        h1[0:4] = b'RVZ\x01'
        struct.pack_into('>I', h1, 0x04, 0x01000000)  # version
        struct.pack_into('>I', h1, 0x08, 0x00030000)  # version_compat
        struct.pack_into('>I', h1, 0x0C, HEADER2_SIZE)
        h1[0x10:0x24] = h2_hash
        struct.pack_into('>Q', h1, 0x24, self._disc_size)
        struct.pack_into('>Q', h1, 0x2C, file_size)
        # header1_hash: hash of h1[0:0x34]
        h1_for_hash = bytes(h1[:0x34]) + b'\x00' * 20
        h1[0x34:0x48] = hashlib.sha1(bytes(h1[:0x34])).digest()

        # Write headers at file start
        self._f.seek(0)
        self._f.write(bytes(h1))
        self._f.write(h2_bytes)

        self._f.close()
        self._f = None

    def close(self):
        if self._f:
            self._f.close()
            self._f = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
