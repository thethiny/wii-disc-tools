"""Disc metadata extraction from headers."""

REGION_MAP = {
    'A': 'ANY', 'D': 'DEU', 'E': 'USA', 'F': 'FRA', 'H': 'NLD',
    'I': 'ITA', 'J': 'JPN', 'K': 'KOR', 'L': 'JPN', 'M': 'USA',
    'N': 'JPN', 'P': 'EUR', 'Q': 'KOR', 'R': 'RUS', 'S': 'ESP',
    'T': 'TWN', 'U': 'AUS', 'W': 'TWN', 'X': 'EUR', 'Y': 'EUR',
    'Z': 'EUR',
}


def get_region(disc_id):
    if len(disc_id) >= 4:
        return REGION_MAP.get(disc_id[3], 'UNK')
    return 'UNK'


def get_game_name(disc_header_bytes):
    raw = disc_header_bytes[0x20:0x60]
    if isinstance(raw, (bytes, bytearray)):
        return raw.split(b'\x00')[0].decode('ascii', errors='replace').strip()
    return str(raw).strip()


def get_disc_id(disc_header_bytes):
    raw = disc_header_bytes[0:6]
    if isinstance(raw, (bytes, bytearray)):
        return raw.decode('ascii', errors='replace')
    return str(raw)


def is_dual_layer(disc_size):
    return disc_size > 4699979776


def format_template(template, disc_id, game_name, region, fmt):
    return (template
            .replace('{TITLEID}', disc_id)
            .replace('{GAMENAME}', _safe_filename(game_name))
            .replace('{REGION}', region)
            .replace('{FORMAT}', fmt.lower()))


def _safe_filename(name):
    bad = '<>:"/\\|?*!#$&\'@^`~{}[]'
    name = ''.join(c if c not in bad else '_' for c in name)
    name = name.strip('. ')
    reserved = {'CON', 'PRN', 'AUX', 'NUL',
                'COM1', 'COM2', 'COM3', 'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9',
                'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9'}
    if name.upper() in reserved:
        name = '_' + name
    return name or 'Unknown'
