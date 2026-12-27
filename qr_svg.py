"""Pure-Python QR Code SVG generator (Versions 1-6, Byte mode, ECC Level M)."""

from __future__ import annotations

import html

# Galois Field GF(256) with primitive polynomial 0x11d (x^8 + x^4 + x^3 + x^2 + 1)
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        factor = [1, _EXP[i]]
        nxt = [0] * (len(poly) + 1)
        for j, p in enumerate(poly):
            nxt[j] ^= _gf_mul(p, factor[0])
            nxt[j + 1] ^= _gf_mul(p, factor[1])
        poly = nxt
    return poly


def _rs_encode(data: list[int], ecc_len: int) -> list[int]:
    gen = _rs_generator(ecc_len)
    res = list(data) + [0] * ecc_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


# Version specs for Error Correction Level M:
# (version, size, data_codewords, ecc_per_block, blocks, alignment_centers)
_VERSION_SPECS = [
    (1, 21, 16, 10, 1, []),
    (2, 25, 28, 16, 1, [6, 18]),
    (3, 29, 44, 26, 1, [6, 22]),
    (4, 33, 64, 18, 2, [6, 26]),
    (5, 37, 86, 24, 2, [6, 30]),
    (6, 41, 108, 16, 4, [6, 34]),
]


def _select_version(byte_len: int) -> tuple[int, int, int, int, int, list[int]]:
    for spec in _VERSION_SPECS:
        # 4-bit mode + 8-bit char count + 8*byte_len + 4-bit terminator <= data_codewords * 8
        capacity_bytes = spec[2] - 2
        if byte_len <= capacity_bytes:
            return spec
    raise ValueError(f"Text too long for QR Versions 1-6 ({byte_len} bytes)")


def _encode_data_bits(payload: bytes, data_codewords: int) -> list[int]:
    bits: list[int] = []

    def push_bits(val: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            bits.append((val >> shift) & 1)

    # Mode: Byte (0100)
    push_bits(0b0100, 4)
    # Character count (8 bits for versions 1-9)
    push_bits(len(payload), 8)
    for b in payload:
        push_bits(b, 8)

    # Terminator up to 4 zero bits
    max_bits = data_codewords * 8
    term = min(4, max_bits - len(bits))
    push_bits(0, term)

    # Pad to byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)

    # Pad codewords 0xEC, 0x11
    pad_bytes = [0xEC, 0x11]
    idx = 0
    while len(bits) < max_bits:
        push_bits(pad_bytes[idx % 2], 8)
        idx += 1

    codewords = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i : i + 8]:
            val = (val << 1) | b
        codewords.append(val)
    return codewords


def _interleave_blocks(codewords: list[int], ecc_per_block: int, num_blocks: int) -> list[int]:
    block_size = len(codewords) // num_blocks
    remainder = len(codewords) % num_blocks
    data_blocks: list[list[int]] = []
    ecc_blocks: list[list[int]] = []
    pos = 0
    for b in range(num_blocks):
        size = block_size + (1 if b >= num_blocks - remainder else 0)
        blk = codewords[pos : pos + size]
        pos += size
        data_blocks.append(blk)
        ecc_blocks.append(_rs_encode(blk, ecc_per_block))

    result: list[int] = []
    max_data = max(len(b) for b in data_blocks)
    for i in range(max_data):
        for blk in data_blocks:
            if i < len(blk):
                result.append(blk[i])
    for i in range(ecc_per_block):
        for blk in ecc_blocks:
            result.append(blk[i])
    return result


def _place_finder(grid: list[list[int | None]], reserved: list[list[bool]], row: int, col: int) -> None:
    size = len(grid)
    for r in range(-1, 8):
        for c in range(-1, 8):
            rr, cc = row + r, col + c
            if 0 <= rr < size and 0 <= cc < size:
                if r in (-1, 7) or c in (-1, 7):
                    val = 0
                elif r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4):
                    val = 1
                else:
                    val = 0
                grid[rr][cc] = val
                reserved[rr][cc] = True


def _place_alignment(grid: list[list[int | None]], reserved: list[list[bool]], row: int, col: int) -> None:
    for r in range(-2, 3):
        for c in range(-2, 3):
            val = 1 if (abs(r) == 2 or abs(c) == 2 or (r == 0 and c == 0)) else 0
            grid[row + r][col + c] = val
            reserved[row + r][col + c] = True


def _format_bits(mask_id: int) -> int:
    # ECC Level M = 00
    data = (0b00 << 3) | mask_id
    rem = data << 10
    gen = 0b10100110111
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= gen << (i - 10)
    raw = ((data << 10) | rem) ^ 0b101010000010010
    return raw


def _apply_format(grid: list[list[int | None]], mask_id: int) -> None:
    size = len(grid)
    fmt = _format_bits(mask_id)
    for i in range(15):
        bit = (fmt >> i) & 1
        # Top-left vertical / bottom-left vertical
        if i < 6:
            grid[i][8] = bit
        elif i < 8:
            grid[i + 1][8] = bit
        else:
            grid[size - 15 + i][8] = bit

        # Top-right horizontal / top-left horizontal
        if i < 8:
            grid[8][size - 1 - i] = bit
        elif i < 9:
            grid[8][15 - i] = bit
        else:
            grid[8][14 - i] = bit


def _mask_fn(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2 + (r * c) % 3) % 2) == 0
    return (((r + c) % 2 + (r * c) % 3) % 2) == 0


def _penalty(grid: list[list[int]]) -> int:
    size = len(grid)
    score = 0
    # Rule 1: 5+ consecutive same-color modules
    for r in range(size):
        run = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    # Rule 3: Finder-like patterns (1:1:3:1:1 with 4 light modules)
    p1 = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    p2 = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for r in range(size):
        for c in range(size - 10):
            seg = grid[r][c : c + 11]
            if seg == p1 or seg == p2:
                score += 40
    for c in range(size):
        for r in range(size - 10):
            seg = [grid[r + k][c] for k in range(11)]
            if seg == p1 or seg == p2:
                score += 40
    # Rule 4: Dark/light balance
    dark = sum(sum(row) for row in grid)
    pct = (dark * 100) / (size * size)
    score += int(abs(pct - 50) // 5) * 10
    return score


def generate_qr_matrix(text: str) -> list[list[int]]:
    payload = text.encode("utf-8")
    version, size, data_cw, ecc_per_blk, num_blocks, align = _select_version(len(payload))
    codewords = _encode_data_bits(payload, data_cw)
    stream = _interleave_blocks(codewords, ecc_per_blk, num_blocks)

    bits: list[int] = []
    for cw in stream:
        for shift in range(7, -1, -1):
            bits.append((cw >> shift) & 1)

    grid: list[list[int | None]] = [[None] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    _place_finder(grid, reserved, 0, 0)
    _place_finder(grid, reserved, 0, size - 7)
    _place_finder(grid, reserved, size - 7, 0)

    # Alignment patterns
    for r in align:
        for c in align:
            if reserved[r][c]:
                continue
            _place_alignment(grid, reserved, r, c)

    # Timing patterns
    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        if not reserved[6][i]:
            grid[6][i] = val
            reserved[6][i] = True
        if not reserved[i][6]:
            grid[i][6] = val
            reserved[i][6] = True

    # Dark module
    grid[4 * version + 9][8] = 1
    reserved[4 * version + 9][8] = True

    # Reserve format info areas
    for i in range(9):
        reserved[8][i] = True
        reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Place data bits in zig-zag
    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                cc = col + dc
                if not reserved[r][cc]:
                    grid[r][cc] = bits[bit_idx] if bit_idx < len(bits) else 0
                    bit_idx += 1
        upward = not upward
        col -= 2

    best_grid: list[list[int]] | None = None
    best_score = float("inf")
    for mask_id in range(8):
        candidate = [[0] * size for _ in range(size)]
        for r in range(size):
            for c in range(size):
                val = grid[r][c] or 0
                if not reserved[r][c] and _mask_fn(mask_id, r, c):
                    val ^= 1
                candidate[r][c] = val
        _apply_format(candidate, mask_id)
        sc = _penalty(candidate)
        if sc < best_score:
            best_score = sc
            best_grid = candidate

    assert best_grid is not None
    return best_grid


def generate_qr_svg(text: str, box_size: int = 10, border: int = 4) -> str:
    matrix = generate_qr_matrix(text)
    n = len(matrix)
    dim = (n + 2 * border) * box_size
    paths: list[str] = []
    for r, row in enumerate(matrix):
        for c, val in enumerate(row):
            if val:
                x = (c + border) * box_size
                y = (r + border) * box_size
                paths.append(f"M{x},{y}h{box_size}v{box_size}h-{box_size}z")
    d = "".join(paths)
    escaped = html.escape(text, quote=True)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'role="img" aria-label="QR Code for {escaped}">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        f'<path d="{d}" fill="#000000" shape-rendering="crispEdges"/>'
        f"</svg>"
    )


def generate_qr_png_bytes(text: str, box_size: int = 16, border: int = 4) -> bytes:
    import io
    from PIL import Image

    matrix = generate_qr_matrix(text)
    n = len(matrix)
    total = n + 2 * border
    img = Image.new("RGB", (total, total), (255, 255, 255))
    pixels = img.load()
    for r, row in enumerate(matrix):
        for c, val in enumerate(row):
            if val:
                pixels[c + border, r + border] = (0, 0, 0)
    scaled = img.resize((total * box_size, total * box_size), Image.Resampling.NEAREST)
    buf = io.BytesIO()
    scaled.save(buf, format="PNG")
    return buf.getvalue()
