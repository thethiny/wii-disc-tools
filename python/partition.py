"""Wii partition encryption/decryption handling.

Wii disc partitions store data encrypted with AES-128-CBC.
Each group of 64 sectors (0x200000 bytes) has:
  - 64 sectors of 0x8000 bytes each
  - Each sector: 0x400 bytes hash header + 0x7C00 bytes data
  - Hash header contains H0 (SHA-1 per 0x400 data block),
    H1 (SHA-1 per 8 H0 clusters), H2 (SHA-1 per 8 H1 clusters)
  - Everything is encrypted with the partition's title key

In WIA/RVZ format, partition data is stored:
  - Decrypted
  - Without hash headers (they're recomputed on conversion)
  - In pure data form: 64 sectors * 0x7C00 bytes = 0x1F0000 bytes per group
"""
import struct
import hashlib
from Crypto.Cipher import AES

WII_COMMON_KEY = bytes.fromhex('ebe42a225e8593e448d9c5457381aaf7')

SECTOR_SIZE = 0x8000
HASH_SIZE = 0x400
DATA_PER_SECTOR = 0x7C00
SECTORS_PER_GROUP = 64
DATA_PER_GROUP = SECTORS_PER_GROUP * DATA_PER_SECTOR  # 0x1F0000
RAW_GROUP_SIZE = SECTORS_PER_GROUP * SECTOR_SIZE       # 0x200000


def decrypt_title_key(encrypted_key, title_id, common_key_idx=0):
    common_key = WII_COMMON_KEY
    iv = title_id + b'\x00' * 8
    cipher = AES.new(common_key, AES.MODE_CBC, iv)
    return cipher.decrypt(encrypted_key)


def _sha1(data):
    return hashlib.sha1(data).digest()


def build_hash_block(sector_data):
    """Build the 0x400-byte hash block for one sector's 0x7C00 bytes of data.

    Returns just the H0 hashes for this sector (the H1/H2 hashes need
    cross-sector computation).
    """
    h0_hashes = bytearray(0x26C)  # 31 * 20 bytes = 620, padded to 0x26C
    for i in range(31):
        start = i * 0x400
        end = start + 0x400
        chunk = sector_data[start:end]
        if len(chunk) < 0x400:
            chunk = chunk + b'\x00' * (0x400 - len(chunk))
        h0_hashes[i*20:(i+1)*20] = _sha1(chunk)
    return bytes(h0_hashes)


def encrypt_partition_sectors(decrypted_data, title_key, n_sectors,
                             exceptions=None):
    """Re-encrypt partition sectors.

    Args:
        decrypted_data: n_sectors * 0x7C00 bytes of pure decrypted data
        title_key: 16-byte AES key
        n_sectors: number of sectors
        exceptions: list of (offset, hash_bytes) from RVZ hash exceptions.
                    offset is relative to the concatenated hash blocks of all sectors.

    Returns:
        n_sectors * 0x8000 bytes of encrypted data ready for ISO
    """
    expected = n_sectors * DATA_PER_SECTOR
    if len(decrypted_data) < expected:
        decrypted_data = decrypted_data + b'\x00' * (expected - len(decrypted_data))

    output = bytearray(n_sectors * SECTOR_SIZE)

    # Compute H0 hashes for each sector
    h0_per_sector = []
    for s in range(n_sectors):
        sector_data = decrypted_data[s * DATA_PER_SECTOR:(s + 1) * DATA_PER_SECTOR]
        h0s = []
        for i in range(31):
            chunk = sector_data[i * 0x400:(i + 1) * 0x400]
            h0s.append(_sha1(chunk))
        h0_per_sector.append(h0s)

    # Pad to 64 sectors for H1/H2 computation (Wii uses groups of 64)
    while len(h0_per_sector) < 64:
        h0_per_sector.append([b'\x00' * 20] * 31)

    # Compute H1 hashes (each H1 hashes 8 sectors' H0 tables)
    h1_per_subgroup = []
    for sg in range(8):
        h1s = []
        for cluster in range(8):
            sec_idx = sg * 8 + cluster
            h0_block = b''.join(h0_per_sector[sec_idx])
            h0_block_padded = h0_block + b'\x00' * (0x26C - len(h0_block))
            h1s.append(_sha1(h0_block_padded))
        h1_per_subgroup.append(h1s)

    # Compute H2 hashes
    h2_hashes = []
    for sg in range(8):
        h1_block = b''.join(h1_per_subgroup[sg])
        h1_block_padded = h1_block + b'\x00' * (0xA0 - len(h1_block))
        h2_hashes.append(_sha1(h1_block_padded))

    # Build all hash blocks, then apply exceptions
    hash_blocks = []
    for s in range(n_sectors):
        sg = s // 8
        hb = bytearray(HASH_SIZE)
        for i in range(31):
            hb[i*20:(i+1)*20] = h0_per_sector[s][i]
        for i in range(8):
            hb[0x280 + i*20:0x280 + (i+1)*20] = h1_per_subgroup[sg][i]
        for i in range(8):
            hb[0x340 + i*20:0x340 + (i+1)*20] = h2_hashes[i]
        hash_blocks.append(hb)

    if exceptions:
        for exc_offset, exc_hash in exceptions:
            sec_idx = exc_offset // HASH_SIZE
            local_off = exc_offset % HASH_SIZE
            if sec_idx < len(hash_blocks):
                hash_blocks[sec_idx][local_off:local_off+20] = exc_hash

    # Encrypt each sector
    for s in range(n_sectors):
        hash_block = hash_blocks[s]

        cipher_h = AES.new(title_key, AES.MODE_CBC, b'\x00' * 16)
        enc_hash = cipher_h.encrypt(bytes(hash_block))

        iv = enc_hash[0x3D0:0x3E0]
        sector_data = decrypted_data[s * DATA_PER_SECTOR:(s + 1) * DATA_PER_SECTOR]
        cipher_d = AES.new(title_key, AES.MODE_CBC, iv)
        enc_data = cipher_d.encrypt(sector_data)

        out_off = s * SECTOR_SIZE
        output[out_off:out_off + HASH_SIZE] = enc_hash
        output[out_off + HASH_SIZE:out_off + SECTOR_SIZE] = enc_data

    return bytes(output)


def decrypt_partition_group(encrypted_data, title_key):
    """Decrypt a group of partition data from ISO format.

    Args:
        encrypted_data: 0x200000 bytes (64 sectors * 0x8000)
        title_key: 16-byte AES key

    Returns:
        0x1F0000 bytes of decrypted pure data
    """
    output = bytearray(DATA_PER_GROUP)

    for s in range(SECTORS_PER_GROUP):
        sec_off = s * SECTOR_SIZE
        enc_hash = encrypted_data[sec_off:sec_off + HASH_SIZE]
        enc_data = encrypted_data[sec_off + HASH_SIZE:sec_off + SECTOR_SIZE]

        # Decrypt hash block
        cipher_h = AES.new(title_key, AES.MODE_CBC, b'\x00' * 16)
        cipher_h.decrypt(enc_hash)

        # Decrypt data using IV from encrypted hash block
        iv = enc_hash[0x3D0:0x3E0]
        cipher_d = AES.new(title_key, AES.MODE_CBC, iv)
        dec_data = cipher_d.decrypt(enc_data)

        out_off = s * DATA_PER_SECTOR
        output[out_off:out_off + DATA_PER_SECTOR] = dec_data

    return bytes(output)


def parse_partition_info(disc_data_reader):
    """Parse partition info from an ISO or WBFS reader.

    Returns list of dicts with partition offset, title_key, data_offset, data_size.
    """
    partitions = []

    # Read partition table header at 0x40000
    header = disc_data_reader(0x40000, 16)
    n_tables = struct.unpack_from('>I', header, 0)[0]

    for t in range(min(n_tables, 4)):
        table_off = struct.unpack_from('>I', header, t * 8 + 4)[0] << 2
        n_parts_data = disc_data_reader(table_off - 8, 8) if t > 0 else header[t*8:t*8+8]
        # Actually, re-read the partition count for each table
        pt_header = disc_data_reader(0x40000 + t * 8, 8)
        n_parts = struct.unpack_from('>I', pt_header, 0)[0]
        pt_off = struct.unpack_from('>I', pt_header, 4)[0] << 2

        for i in range(n_parts):
            entry = disc_data_reader(pt_off + i * 8, 8)
            p_off = struct.unpack_from('>I', entry, 0)[0] << 2
            p_type = struct.unpack_from('>I', entry, 4)[0]

            # Read ticket for title key
            ticket = disc_data_reader(p_off, 0x2A4)
            enc_title_key = ticket[0x1BF:0x1CF]
            title_id = ticket[0x1DC:0x1E4]
            common_key_idx = ticket[0x1F1]

            title_key = decrypt_title_key(enc_title_key, title_id, common_key_idx)

            # Read data offset and size
            data_info = disc_data_reader(p_off + 0x2B8, 8)
            data_off = struct.unpack_from('>I', data_info, 0)[0] << 2
            data_sz = struct.unpack_from('>I', data_info, 4)[0] << 2

            partitions.append({
                'offset': p_off,
                'type': p_type,
                'title_key': title_key,
                'data_offset': p_off + data_off,
                'data_size': data_sz,
                'enc_title_key': enc_title_key,
                'title_id': title_id,
            })

    return partitions
