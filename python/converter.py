from .wbfs import WbfsReader, WbfsWriter, WII_DISC_SIZE
from .iso import IsoReader, IsoWriter
from .rvz import (RvzReader, RvzWriter, COMP_ZSTD, COMP_NAMES,
                  _compress_data, _decompress_group_data)
from .native import get_native
from .partition import (encrypt_group, decrypt_title_key,
                        SECTOR_SIZE, DATA_PER_SECTOR, HASH_SIZE as HASH_SZ,
                        BLOCKS_PER_GROUP)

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


def detect_format_by_header(path):
    try:
        with open(path, 'rb') as f:
            magic = f.read(4)
    except (OSError, IOError):
        return None
    if magic == b'WBFS':
        return 'WBFS'
    if magic[:3] == b'RVZ':
        return 'RVZ'
    if len(magic) >= 4:
        return 'ISO'
    return None


def get_disc_info(path, fmt=None):
    if fmt is None:
        fmt = detect_format_by_header(path) or detect_format(path)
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


def _fill_encrypted_zeros(writer, title_key, part_start_sec, gap_start, gap_end):
    sec = gap_start
    while sec < gap_end:
        rel = sec
        pic = rel % BLOCKS_PER_GROUP
        n = min(BLOCKS_PER_GROUP - pic, gap_end - sec)
        cluster_data = b'\x00' * (BLOCKS_PER_GROUP * DATA_PER_SECTOR)
        encrypted = encrypt_group(cluster_data, title_key, [])
        out_off = pic * SECTOR_SIZE
        out_len = n * SECTOR_SIZE
        abs_sec = part_start_sec + sec
        writer.write_at(abs_sec * SECTOR_SIZE, encrypted[out_off:out_off + out_len])
        sec += n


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
            # Must align to 64-sector disc cluster boundaries
            import struct as _st
            for pe_idx, pe in enumerate(reader.partition_entries):
                title_key = None
                if pe_idx < len(partitions):
                    title_key = partitions[pe_idx]['title_key']
                if title_key is None:
                    continue

                for de in pe.data_entries:
                    if de.n_groups == 0:
                        continue

                    secs_per_group = de.n_sectors // de.n_groups

                    # Read ALL sector data and exceptions for this data entry
                    all_data = bytearray()
                    all_exceptions = []

                    for gi in range(de.n_groups):
                        if cancel and cancel():
                            return

                        grp_idx = de.group_index + gi
                        grp_data_off = gi * secs_per_group * DATA_PER_SECTOR
                        exc_list, sector_data = reader.read_group(
                            grp_idx, disc_offset=grp_data_off, parse_exceptions=True)

                        grp_offset_in_de = gi * secs_per_group

                        if sector_data is not None:
                            for exc_off, exc_hash in exc_list:
                                block_in_grp = exc_off // HASH_SZ
                                off_in_block = exc_off % HASH_SZ
                                abs_block = grp_offset_in_de + block_in_grp
                                all_exceptions.append((abs_block * HASH_SZ + off_in_block, exc_hash))
                            all_data.extend(sector_data)
                        else:
                            all_data.extend(b'\x00' * (secs_per_group * DATA_PER_SECTOR))

                        done += 1
                        if done % 200 == 0:
                            yield done, total_groups, f"Reading partition {done}/{total_groups}"

                    # Encrypt in 64-sector clusters relative to partition data start
                    first_sec = de.first_sector
                    total_secs = de.n_sectors

                    sec = 0
                    while sec < total_secs:
                        pos_in_cluster = sec % BLOCKS_PER_GROUP
                        secs_in_cluster = min(BLOCKS_PER_GROUP - pos_in_cluster, total_secs - sec)
                        abs_sec = first_sec + sec

                        # Build 64-sector buffer with our data at the right position
                        cluster_data = bytearray(BLOCKS_PER_GROUP * DATA_PER_SECTOR)
                        src_off = sec * DATA_PER_SECTOR
                        dst_off = pos_in_cluster * DATA_PER_SECTOR
                        cluster_data[dst_off:dst_off + secs_in_cluster * DATA_PER_SECTOR] = \
                            all_data[src_off:src_off + secs_in_cluster * DATA_PER_SECTOR]

                        # Collect exceptions for this disc cluster, adjusting offsets
                        cluster_exc = []
                        for exc_abs_off, exc_hash in all_exceptions:
                            exc_block = exc_abs_off // HASH_SZ
                            exc_local = exc_abs_off % HASH_SZ
                            if sec <= exc_block < sec + secs_in_cluster:
                                new_block = (exc_block - sec) + pos_in_cluster
                                cluster_exc.append((new_block * HASH_SZ + exc_local, exc_hash))

                        encrypted = encrypt_group(bytes(cluster_data), title_key, cluster_exc)

                        # Write only our sectors from the encrypted output
                        out_off = pos_in_cluster * SECTOR_SIZE
                        out_len = secs_in_cluster * SECTOR_SIZE
                        disc_off = abs_sec * SECTOR_SIZE
                        writer.write_at(disc_off, encrypted[out_off:out_off + out_len])

                        sec += secs_in_cluster

                    yield done, total_groups, f"Partition done"

            # Step 4: Fill gaps in partition data with encrypted zeros
            if partitions:
                for pi in partitions:
                    part_start_sec = pi['data_offset'] // SECTOR_SIZE
                    part_total_secs = pi['data_size'] // SECTOR_SIZE
                    if part_total_secs == 0:
                        continue
                    part_end_sec = part_start_sec + part_total_secs

                    # Covered ranges within THIS partition only
                    covered_ranges = []
                    for pentry in reader.partition_entries:
                        for de in pentry.data_entries:
                            de_start = de.first_sector
                            de_end = de_start + de.n_sectors
                            if de_start >= part_start_sec and de_end <= part_end_sec:
                                covered_ranges.append((de_start, de_end))
                    covered_ranges.sort()

                    cursor = part_start_sec
                    for rng_start, rng_end in covered_ranges:
                        if rng_start > cursor:
                            _fill_encrypted_zeros(
                                writer, pi['title_key'],
                                part_start_sec, cursor - part_start_sec,
                                rng_start - part_start_sec)
                        cursor = max(cursor, rng_end)

                    if cursor < part_end_sec:
                        _fill_encrypted_zeros(
                            writer, pi['title_key'],
                            part_start_sec, cursor - part_start_sec,
                            part_total_secs)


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


# ---- Path 6: RVZ -> WBFS (via ISO intermediary) ----

def rvz_to_wbfs(rvz_path, wbfs_path, opts=None, cancel=None):
    if opts is None:
        opts = ConversionOptions()
    import tempfile, os
    native = get_native()

    tmp_iso = wbfs_path + '.tmp.iso'
    try:
        total = 2
        for done, t, msg in rvz_to_iso(rvz_path, tmp_iso, opts, cancel):
            yield done, t * 2, f"RVZ->ISO: {msg}"

        native.convert_iso_to_wbfs(tmp_iso, wbfs_path, opts.disc_size,
                                   opts.sec_shift, None)
        yield total, total, "Done"
    finally:
        if os.path.exists(tmp_iso):
            os.remove(tmp_iso)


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
