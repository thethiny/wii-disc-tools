"""Conversion orchestrator for all 6 format paths.

Each conversion method is a generator yielding (bytes_done, bytes_total, message).
"""
from .wbfs import WbfsReader, WbfsWriter, WII_DISC_SIZE
from .iso import IsoReader, IsoWriter
from .rvz import (RvzReader, RvzWriter, COMP_ZSTD, COMP_NAMES,
                  _compress_data, _decompress_group_data)
from .native import get_native
from .partition import (encrypt_partition_sectors, decrypt_title_key,
                        SECTOR_SIZE, DATA_PER_SECTOR, HASH_SIZE as HASH_SZ)

DEFAULT_CHUNK = 131072  # 128 KB
DEFAULT_SEC_SHIFT = 21  # 2 MB


class ConversionOptions:
    def __init__(self):
        self.comp_type = COMP_ZSTD
        self.comp_level = 5
        self.chunk_size = DEFAULT_CHUNK
        self.sec_shift = DEFAULT_SEC_SHIFT
        self.regen_junk = False
        self.disc_size = WII_DISC_SIZE


def detect_format(path):
    p = path.lower()
    if p.endswith('.iso'):
        return 'ISO'
    elif p.endswith('.wbfs'):
        return 'WBFS'
    elif p.endswith('.rvz'):
        return 'RVZ'
    return None


def get_disc_info(path):
    fmt = detect_format(path)
    if fmt == 'WBFS':
        with WbfsReader(path) as r:
            info = {
                'format': fmt,
                'disc_id': r.disc_id,
                'disc_name': r.disc_name,
                'n_used': r.n_used,
                'n_total': r.n_sectors,
                'sec_sz': r.wbfs_sec_sz,
                'disc_size': r.disc_size,
                'dual_layer': r.disc_size > 4699979776,
            }
            return info
    elif fmt == 'ISO':
        with IsoReader(path) as r:
            return {
                'format': fmt,
                'disc_id': r.disc_id,
                'disc_name': r.disc_name,
                'size': r.disc_size,
            }
    elif fmt == 'RVZ':
        with RvzReader(path) as r:
            return {
                'format': fmt,
                'disc_id': r.disc_id,
                'disc_name': r.disc_name,
                'compression': COMP_NAMES.get(r.compression_type, '?'),
                'chunk_size': r.chunk_size,
            }
    return None


# ---- Path 1: ISO -> WBFS ----

def iso_to_wbfs(iso_path, wbfs_path, opts=None, cancel=None):
    if opts is None:
        opts = ConversionOptions()
    native = get_native()
    n_sec = opts.disc_size // (1 << opts.sec_shift)
    progress = [0, n_sec]

    def on_progress(done, total):
        progress[0] = done
        progress[1] = total

    import threading
    err = [None]
    def run():
        try:
            native.convert_iso_to_wbfs(iso_path, wbfs_path, opts.disc_size, opts.sec_shift, on_progress)
        except Exception as e:
            err[0] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    while t.is_alive():
        t.join(timeout=0.1)
        d, tot = progress
        yield d, tot, f"Sector {d}/{tot}"
    if err[0]:
        raise err[0]


# ---- Path 2: WBFS -> ISO ----

def wbfs_to_iso(wbfs_path, iso_path, opts=None, cancel=None):
    if opts is None:
        opts = ConversionOptions()
    native = get_native()
    progress = [0, 1]

    def on_progress(done, total):
        progress[0] = done
        progress[1] = total

    import threading
    err = [None]
    def run():
        try:
            native.convert_wbfs_to_iso(wbfs_path, iso_path, opts.regen_junk, on_progress)
        except Exception as e:
            err[0] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    while t.is_alive():
        t.join(timeout=0.1)
        d, tot = progress
        yield d, tot, f"Sector {d}/{tot}"
    if err[0]:
        raise err[0]


# ---- Path 3: ISO -> RVZ ----

def iso_to_rvz(iso_path, rvz_path, opts=None, cancel=None):
    if opts is None:
        opts = ConversionOptions()

    with IsoReader(iso_path) as reader:
        disc_hdr_80 = reader.disc_header[:0x80]
        chunk = opts.chunk_size
        total = reader.disc_size
        n_chunks = (total + chunk - 1) // chunk

        with RvzWriter(rvz_path, disc_hdr_80, total,
                       opts.comp_type, opts.comp_level, chunk) as writer:
            writer.begin_raw_data(0, total)

            for i in range(n_chunks):
                if cancel and cancel():
                    return

                offset = i * chunk
                remaining = min(chunk, total - offset)
                data = reader.read_at(offset, remaining)
                writer.write_group(data)

                yield offset + remaining, total, f"Chunk {i+1}/{n_chunks}"

            writer.end_raw_data()
            writer.finalize()


# ---- Path 4: RVZ -> ISO ----

def _read_disc_region_from_rvz(reader, offset, length):
    """Read arbitrary disc region from RVZ raw data entries."""
    result = bytearray(length)
    chunk = reader.chunk_size

    for rde in reader.raw_data_entries:
        rde_end = rde.data_offset + rde.data_size
        if rde.data_offset >= offset + length or rde_end <= offset:
            continue

        disc_off = (rde.data_offset // chunk) * chunk
        for gi in range(rde.n_groups):
            grp_idx = rde.group_index + gi
            data = reader.read_group(grp_idx)
            grp_size = len(data) if data else chunk
            grp_end = disc_off + grp_size

            if data and disc_off < offset + length and grp_end > offset:
                copy_start = max(disc_off, offset)
                copy_end = min(grp_end, offset + length)
                src_off = copy_start - disc_off
                dst_off = copy_start - offset
                result[dst_off:dst_off + (copy_end - copy_start)] = \
                    data[src_off:src_off + (copy_end - copy_start)]

            disc_off += grp_size
            if disc_off >= offset + length:
                break

    return bytes(result)


def _get_partition_keys(reader):
    """Extract partition title keys from RVZ raw data."""
    import struct

    # Read partition table at disc offset 0x40000
    pt_header = _read_disc_region_from_rvz(reader, 0x40000, 0x20)
    partitions = []

    for t in range(4):
        n_parts = struct.unpack_from('>I', pt_header, t * 8)[0]
        pt_off = struct.unpack_from('>I', pt_header, t * 8 + 4)[0] << 2
        if n_parts == 0:
            continue

        for i in range(n_parts):
            entry = _read_disc_region_from_rvz(reader, pt_off + i * 8, 8)
            p_off = struct.unpack_from('>I', entry, 0)[0] << 2

            ticket = _read_disc_region_from_rvz(reader, p_off, 0x2C0)
            enc_key = ticket[0x1BF:0x1CF]
            title_id = ticket[0x1DC:0x1E4]
            title_key = decrypt_title_key(enc_key, title_id)

            data_info = _read_disc_region_from_rvz(reader, p_off + 0x2B8, 8)
            data_off = struct.unpack_from('>I', data_info, 0)[0] << 2
            data_sz = struct.unpack_from('>I', data_info, 4)[0] << 2

            partitions.append({
                'partition_offset': p_off,
                'title_key': title_key,
                'data_offset': p_off + data_off,
                'data_size': data_sz,
            })

    return partitions


def rvz_to_iso(rvz_path, iso_path, opts=None, cancel=None):
    if opts is None:
        opts = ConversionOptions()
    native = get_native()

    with RvzReader(rvz_path) as reader:
        disc_size = reader.disc_size
        disc_id = reader.disc_header[:6]
        chunk = reader.chunk_size
        total_groups = reader.header2.n_group_entries
        done = 0

        with IsoWriter(iso_path, disc_size) as writer:
            # Write the first 0x80 bytes from header2's disc_header
            writer.write_at(0, reader.disc_header[:0x80])

            # Step 1: Write raw data entries (non-partition disc regions)
            for disc_off, data in reader.iter_disc_data():
                if cancel and cancel():
                    return
                if data is not None:
                    writer.write_at(disc_off, data)
                elif opts.regen_junk:
                    junk = native.junk_fill(disc_id, disc_off, chunk)
                    writer.write_at(disc_off, junk)
                done += 1
                if done % 100 == 0 or done == total_groups:
                    yield done, total_groups, f"Group {done}/{total_groups}"

            # Step 2: Get partition title keys
            partitions = _get_partition_keys(reader)

            # Step 3: Write partition data (re-encrypted)
            # Batch 4-sector RVZ groups into 64-sector disc clusters
            import struct as _st
            for pe in reader.partition_entries:
                for de in pe.data_entries:
                    if de.n_groups == 0:
                        continue

                    title_key = partitions[0]['title_key'] if partitions else None
                    part_data_off = partitions[0]['data_offset'] if partitions else 0
                    if title_key is None:
                        continue

                    secs_per_group = de.n_sectors // de.n_groups
                    groups_per_cluster = 64 // secs_per_group

                    cluster_buf = bytearray()
                    cluster_exceptions = []
                    groups_in_cluster = 0

                    for gi in range(de.n_groups):
                        if cancel and cancel():
                            return

                        grp_idx = de.group_index + gi
                        data = reader.read_group(grp_idx)

                        if data is not None:
                            n_exc = _st.unpack_from('>H', data, 0)[0]
                            exc_size = 2 + n_exc * 22
                            for ei in range(n_exc):
                                eo = 2 + ei * 22
                                exc_off = _st.unpack_from('>H', data, eo)[0]
                                exc_hash = bytes(data[eo+2:eo+22])
                                adj_off = exc_off + groups_in_cluster * secs_per_group * HASH_SZ
                                cluster_exceptions.append((adj_off, exc_hash))
                            cluster_buf.extend(data[exc_size:])
                        else:
                            cluster_buf.extend(b'\x00' * (secs_per_group * DATA_PER_SECTOR))

                        groups_in_cluster += 1

                        if groups_in_cluster >= groups_per_cluster or gi == de.n_groups - 1:
                            n_secs = groups_in_cluster * secs_per_group
                            encrypted = encrypt_partition_sectors(
                                bytes(cluster_buf), title_key, n_secs,
                                cluster_exceptions)
                            sec_idx = de.first_sector + (gi + 1 - groups_in_cluster) * secs_per_group
                            disc_off = sec_idx * SECTOR_SIZE
                            writer.write_at(disc_off, encrypted)

                            cluster_buf = bytearray()
                            cluster_exceptions = []
                            groups_in_cluster = 0

                        done += 1
                        if done % 100 == 0 or done == total_groups:
                            yield done, total_groups, f"Group {done}/{total_groups}"


# ---- Path 5: WBFS -> RVZ (DIRECT) ----

def wbfs_to_rvz(wbfs_path, rvz_path, opts=None, cancel=None):
    if opts is None:
        opts = ConversionOptions()

    with WbfsReader(wbfs_path) as reader:
        sec_sz = reader.wbfs_sec_sz
        n_sec = reader.n_sectors
        disc_hdr = reader.disc_header[:0x80]
        chunk = opts.chunk_size

        total_chunks = (opts.disc_size + chunk - 1) // chunk

        with RvzWriter(rvz_path, disc_hdr, opts.disc_size,
                       opts.comp_type, opts.comp_level, chunk) as writer:
            writer.begin_raw_data(0, opts.disc_size)

            for ci in range(total_chunks):
                if cancel and cancel():
                    return

                disc_off = ci * chunk
                remaining = min(chunk, opts.disc_size - disc_off)

                # Determine which WBFS sector(s) this chunk spans
                sec_start = disc_off // sec_sz
                sec_end = (disc_off + remaining - 1) // sec_sz

                has_data = False
                for s in range(sec_start, min(sec_end + 1, n_sec)):
                    if reader.sector_is_used(s):
                        has_data = True
                        break

                if has_data:
                    # Assemble the chunk from WBFS sector data
                    buf = bytearray(remaining)
                    pos = 0
                    off = disc_off

                    while pos < remaining:
                        s_idx = off // sec_sz
                        s_off = off % sec_sz
                        copy_len = min(remaining - pos, sec_sz - s_off)

                        if s_idx < n_sec and reader.sector_is_used(s_idx):
                            sector_data, _ = reader.read_sector(s_idx)
                            buf[pos:pos+copy_len] = sector_data[s_off:s_off+copy_len]

                        off += copy_len
                        pos += copy_len

                    writer.write_group(bytes(buf))
                else:
                    writer.write_empty_group()

                yield ci + 1, total_chunks, f"Chunk {ci+1}/{total_chunks}"

            writer.end_raw_data()
            writer.finalize()


# ---- Path 6: RVZ -> WBFS (DIRECT) ----

def rvz_to_wbfs(rvz_path, wbfs_path, opts=None, cancel=None):
    if opts is None:
        opts = ConversionOptions()

    with RvzReader(rvz_path) as reader:
        disc_size = reader.disc_size
        disc_hdr_100 = reader.disc_header[:0x80].ljust(0x100, b'\x00')
        chunk = reader.chunk_size
        sec_sz = 1 << opts.sec_shift
        n_sec = disc_size // sec_sz

        # Build map: for each WBFS sector, which groups does it span?
        # And read group data to reconstruct sectors
        total = n_sec
        sector_buf = bytearray(sec_sz)

        with WbfsWriter(wbfs_path, disc_hdr_100, disc_size, opts.sec_shift) as writer:
            for sec_idx in range(n_sec):
                if cancel and cancel():
                    return

                sec_off = sec_idx * sec_sz
                sec_end = sec_off + sec_sz

                # Find which raw_data entries and groups cover this sector
                has_data = False
                memoryview(sector_buf)[:] = b'\x00' * sec_sz

                for rde in reader.raw_data_entries:
                    rde_end = rde.data_offset + rde.data_size
                    if rde.data_offset >= sec_end or rde_end <= sec_off:
                        continue

                    # Walk groups in this raw_data entry
                    grp_disc_off = rde.data_offset
                    for gi in range(rde.n_groups):
                        grp_idx = rde.group_index + gi
                        ge = reader.group_entries[grp_idx]

                        if ge.data_size == 0:
                            grp_disc_off += chunk
                            continue

                        grp_end = grp_disc_off + chunk

                        if grp_disc_off >= sec_end or grp_end <= sec_off:
                            data = reader.read_group(grp_idx)
                            if data:
                                grp_disc_off += len(data)
                            else:
                                grp_disc_off += chunk
                            continue

                        data = reader.read_group(grp_idx)
                        if data:
                            # Copy overlapping region into sector_buf
                            copy_start = max(grp_disc_off, sec_off)
                            copy_end = min(grp_disc_off + len(data), sec_end)
                            src_off = copy_start - grp_disc_off
                            dst_off = copy_start - sec_off
                            length = copy_end - copy_start
                            sector_buf[dst_off:dst_off+length] = data[src_off:src_off+length]
                            has_data = True
                            grp_disc_off += len(data)
                        else:
                            grp_disc_off += chunk

                if has_data:
                    writer.write_sector(sec_idx, bytes(sector_buf))

                yield sec_idx + 1, total, f"Sector {sec_idx+1}/{total}"


# Dispatch table
CONVERTERS = {
    ('ISO', 'WBFS'): iso_to_wbfs,
    ('WBFS', 'ISO'): wbfs_to_iso,
    ('ISO', 'RVZ'): iso_to_rvz,
    ('RVZ', 'ISO'): rvz_to_iso,
    ('WBFS', 'RVZ'): wbfs_to_rvz,
    ('RVZ', 'WBFS'): rvz_to_wbfs,
}


def convert_direct(src_path, dst_path, dst_format, opts=None, progress_cb=None):
    """Non-generator conversion — calls C directly. Use from background threads."""
    if opts is None:
        opts = ConversionOptions()
    src_format = detect_format(src_path)
    if not src_format:
        raise ValueError(f"Cannot detect format: {src_path}")

    native = get_native()
    key = (src_format, dst_format)

    if key == ('ISO', 'WBFS'):
        native.convert_iso_to_wbfs(src_path, dst_path, opts.disc_size,
                                   opts.sec_shift, progress_cb)
    elif key == ('WBFS', 'ISO'):
        native.convert_wbfs_to_iso(src_path, dst_path, opts.regen_junk,
                                   progress_cb)
    else:
        for done, total, msg in CONVERTERS[key](src_path, dst_path, opts):
            if progress_cb:
                progress_cb(done, total)


def convert(src_path, dst_path, dst_format, opts=None, cancel=None):
    src_format = detect_format(src_path)
    if not src_format:
        raise ValueError(f"Cannot detect format: {src_path}")
    if src_format == dst_format:
        raise ValueError("Source and destination formats are the same")

    key = (src_format, dst_format)
    converter = CONVERTERS.get(key)
    if not converter:
        raise ValueError(f"No converter for {src_format} -> {dst_format}")

    yield from converter(src_path, dst_path, opts, cancel)
