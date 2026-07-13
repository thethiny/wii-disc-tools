import struct
import hashlib
from Crypto.Cipher import AES

WII_COMMON_KEY = bytes.fromhex('ebe42a225e8593e448d9c5457381aaf7')

SECTOR_SIZE = 0x8000
HASH_SIZE = 0x400
DATA_PER_SECTOR = 0x7C00
BLOCKS_PER_GROUP = 64
DATA_PER_GROUP = BLOCKS_PER_GROUP * DATA_PER_SECTOR
RAW_GROUP_SIZE = BLOCKS_PER_GROUP * SECTOR_SIZE


def _sha1(data):
    return hashlib.sha1(data).digest()


def decrypt_title_key(encrypted_key, title_id, common_key_idx=0):
    iv = title_id + b'\x00' * 8
    cipher = AES.new(WII_COMMON_KEY, AES.MODE_CBC, iv)
    return cipher.decrypt(encrypted_key)


def encrypt_group(decrypted_data, title_key, exceptions=None):
    """Encrypt a full 64-block partition group following Dolphin's algorithm.

    decrypted_data: up to BLOCKS_PER_GROUP * DATA_PER_SECTOR bytes
    title_key: 16-byte AES key
    exceptions: list of (offset, hash_bytes) — offsets span all 64 blocks' hash areas
    """
    if len(decrypted_data) < DATA_PER_GROUP:
        decrypted_data = decrypted_data + b'\x00' * (DATA_PER_GROUP - len(decrypted_data))

    blocks = []
    for i in range(BLOCKS_PER_GROUP):
        blocks.append(decrypted_data[i * DATA_PER_SECTOR:(i + 1) * DATA_PER_SECTOR])

    # H0: 31 hashes per block, each over 0x400 bytes of data
    h0 = []
    for i in range(BLOCKS_PER_GROUP):
        block_h0 = []
        for j in range(31):
            block_h0.append(_sha1(blocks[i][j * 0x400:(j + 1) * 0x400]))
        h0.append(block_h0)

    # H1: 8 per subgroup, each = SHA1(h0 array of one block)
    # h0 array = 31 * 20 = 620 bytes
    h1 = [[None] * 8 for _ in range(8)]
    for sg in range(8):
        for sc in range(8):
            block_idx = sg * 8 + sc
            h0_data = b''.join(h0[block_idx])
            h1[sg][sc] = _sha1(h0_data)

    # H2: 8, each = SHA1(h1 array of one subgroup)
    # h1 array = 8 * 20 = 160 bytes
    h2 = []
    for sg in range(8):
        h1_data = b''.join(h1[sg])
        h2.append(_sha1(h1_data))

    # Build hash blocks (0x400 bytes each)
    hash_blocks = []
    for i in range(BLOCKS_PER_GROUP):
        sg = i // 8
        hb = bytearray(HASH_SIZE)

        # H0 at 0x000 (31 * 20 = 620 bytes)
        for j in range(31):
            hb[j * 20:(j + 1) * 20] = h0[i][j]
        # padding_0 at 0x26C (20 bytes) — already zero

        # H1 at 0x280 (8 * 20 = 160 bytes) — same for all blocks in subgroup
        for j in range(8):
            hb[0x280 + j * 20:0x280 + (j + 1) * 20] = h1[sg][j]
        # padding_1 at 0x320 (32 bytes) — already zero

        # H2 at 0x340 (8 * 20 = 160 bytes) — same for all blocks
        for j in range(8):
            hb[0x340 + j * 20:0x340 + (j + 1) * 20] = h2[j]
        # padding_2 at 0x3E0 (32 bytes) — already zero

        hash_blocks.append(hb)

    # Apply hash exceptions
    if exceptions:
        for exc_offset, exc_hash in exceptions:
            block_index = exc_offset // HASH_SIZE
            offset_in_block = exc_offset % HASH_SIZE
            if block_index < BLOCKS_PER_GROUP and offset_in_block + 20 <= HASH_SIZE:
                hash_blocks[block_index][offset_in_block:offset_in_block + 20] = exc_hash

    # AES encrypt each block
    output = bytearray(RAW_GROUP_SIZE)
    aes_key = title_key

    for i in range(BLOCKS_PER_GROUP):
        out_off = i * SECTOR_SIZE

        # Encrypt hash block with IV = zeros
        cipher_h = AES.new(aes_key, AES.MODE_CBC, b'\x00' * 16)
        enc_hash = cipher_h.encrypt(bytes(hash_blocks[i]))

        # IV for data = encrypted hash at 0x3D0 (16 bytes)
        iv = enc_hash[0x3D0:0x3E0]
        cipher_d = AES.new(aes_key, AES.MODE_CBC, iv)
        enc_data = cipher_d.encrypt(blocks[i])

        output[out_off:out_off + HASH_SIZE] = enc_hash
        output[out_off + HASH_SIZE:out_off + SECTOR_SIZE] = enc_data

    return bytes(output)


def parse_partition_info(disc_data_reader):
    partitions = []
    header = disc_data_reader(0x40000, 0x20)

    for t in range(4):
        n_parts = struct.unpack_from('>I', header, t * 8)[0]
        pt_off = struct.unpack_from('>I', header, t * 8 + 4)[0] << 2
        if n_parts == 0:
            continue

        for i in range(n_parts):
            entry = disc_data_reader(pt_off + i * 8, 8)
            p_off = struct.unpack_from('>I', entry, 0)[0] << 2

            ticket = disc_data_reader(p_off, 0x2A4)
            enc_key = ticket[0x1BF:0x1CF]
            title_id = ticket[0x1DC:0x1E4]
            title_key = decrypt_title_key(enc_key, title_id)

            data_info = disc_data_reader(p_off + 0x2B8, 8)
            data_off = struct.unpack_from('>I', data_info, 0)[0] << 2
            data_sz = struct.unpack_from('>I', data_info, 4)[0] << 2

            partitions.append({
                'partition_offset': p_off,
                'title_key': title_key,
                'data_offset': p_off + data_off,
                'data_size': data_sz,
            })

    return partitions
