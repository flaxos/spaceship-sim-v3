"""Zero-dependency pure-Python ISO/IEC 18004 Byte-mode QR Code SVG generator (Versions 2-6, ECC Level L)."""
from __future__ import annotations

# GF(256) with primitive polynomial 0x11d (x^8 + x^4 + x^3 + x^2 + 1)
_EXP = [0] * 512
_LOG = [0] * 256
_v = 1
for _i in range(255):
    _EXP[_i] = _v
    _LOG[_v] = _i
    _v <<= 1
    if _v & 0x100:
        _v ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        root = _EXP[i]
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ecc_len: int) -> list[int]:
    gen = _rs_generator(ecc_len)
    rem = list(data) + [0] * ecc_len
    for i in range(len(data)):
        factor = rem[i]
        if factor != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data):]


# (version, size, total_data_codewords, ecc_per_block, num_blocks, alignment_centers)
_VERSIONS_L = (
    (2, 25, 34, 10, 1, (6, 18)),
    (3, 29, 55, 15, 1, (6, 22)),
    (4, 33, 80, 20, 1, (6, 26)),
    (5, 37, 108, 26, 1, (6, 30)),
    (6, 41, 136, 18, 2, (6, 34)),
)


def _format_bits(mask_id: int) -> int:
    # ECC level L = 01 (binary) -> 5-bit data = (0b01 << 3) | mask_id
    data = (0b01 << 3) | (mask_id & 7)
    rem = data << 10
    gen = 0b10100110111
    for bit in range(14, 9, -1):
        if rem & (1 << bit):
            rem ^= gen << (bit - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _encode_codewords(payload: bytes) -> tuple[int, int, tuple[int, ...], list[int]]:
    for ver, size, data_cap, ecc_len, num_blocks, aligns in _VERSIONS_L:
        # 4-bit mode (0100) + 8-bit length + payload bytes + 4-bit terminator
        if len(payload) + 2 <= data_cap:
            bits: list[int] = []

            def push(val: int, nbits: int) -> None:
                for s in range(nbits - 1, -1, -1):
                    bits.append((val >> s) & 1)

            push(0b0100, 4)
            push(len(payload), 8)
            for b in payload:
                push(b, 8)
            term = min(4, data_cap * 8 - len(bits))
            push(0, term)
            while len(bits) % 8 != 0:
                bits.append(0)
            data_cw = [0] * (len(bits) // 8)
            for i in range(len(data_cw)):
                v = 0
                for j in range(8):
                    v = (v << 1) | bits[i * 8 + j]
                data_cw[i] = v
            pad_cycle = (0xEC, 0x11)
            pi = 0
            while len(data_cw) < data_cap:
                data_cw.append(pad_cycle[pi & 1])
                pi += 1

            # Split across blocks (all equal size for L versions 2..6)
            blk_sz = data_cap // num_blocks
            data_blocks = [data_cw[i * blk_sz:(i + 1) * blk_sz] for i in range(num_blocks)]
            ecc_blocks = [_rs_remainder(blk, ecc_len) for blk in data_blocks]
            interleaved: list[int] = []
            for idx in range(blk_sz):
                for blk in data_blocks:
                    interleaved.append(blk[idx])
            for idx in range(ecc_len):
                for eblk in ecc_blocks:
                    interleaved.append(eblk[idx])
            return ver, size, aligns, interleaved
    raise ValueError("QR payload too long for Version 2-6 encoder (max 134 bytes)")


def _make_matrix(payload: bytes) -> list[list[bool]]:
    _ver, size, aligns, codewords = _encode_codewords(payload)
    grid: list[list[bool]] = [[False] * size for _ in range(size)]
    func: list[list[bool]] = [[False] * size for _ in range(size)]

    def set_fn(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            func[r][c] = True

    # Finder patterns + separators
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = fr + dr, fc + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    dark = in_outer and (
                        dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                    )
                    set_fn(r, c, dark)

    # Timing patterns
    for i in range(8, size - 8):
        set_fn(6, i, (i % 2) == 0)
        set_fn(i, 6, (i % 2) == 0)

    # Alignment patterns
    for ar in aligns:
        for ac in aligns:
            if func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) != 1
                    set_fn(ar + dr, ac + dc, dark)

    # Reserve format info strips + dark module
    for i in range(9):
        if not func[8][i]:
            set_fn(8, i, False)
        if not func[i][8]:
            set_fn(i, 8, False)
    for i in range(8):
        set_fn(8, size - 1 - i, False)
        set_fn(size - 1 - i, 8, False)
    set_fn(size - 8, 8, True)

    # Place data bits in upward/downward 2-column zigzag
    bit_stream: list[bool] = []
    for cw in codewords:
        for s in range(7, -1, -1):
            bit_stream.append(bool((cw >> s) & 1))
    bi = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[row][c]:
                    bit = bit_stream[bi] if bi < len(bit_stream) else False
                    bi += 1
                    # Apply Mask 0: (row + col) % 2 == 0
                    grid[row][c] = bit ^ (((row + c) % 2) == 0)
        upward = not upward
        col -= 2

    # Write format information for ECC-L + Mask 0
    fmt = _format_bits(0)
    coords_a = (
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    )
    coords_b = (
        (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
        (size - 5, 8), (size - 6, 8), (size - 7, 8),
        (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
        (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
    )
    for i in range(15):
        bit = bool((fmt >> i) & 1)
        r1, c1 = coords_a[14 - i]
        r2, c2 = coords_b[14 - i]
        grid[r1][c1] = bit
        grid[r2][c2] = bit

    return grid


def render_qr_svg(text: str, *, fg: str = "#7ce8ff", bg: str = "#070c17", quiet: int = 3) -> str:
    """Render a crisp, scannable ISO/IEC 18004 QR code as standalone SVG markup."""
    payload = text.encode("utf-8")
    if len(payload) > 134:
        payload = payload[:134]
    matrix = _make_matrix(payload)
    n = len(matrix)
    vb = n + quiet * 2
    rects = []
    for r, row in enumerate(matrix):
        c = 0
        while c < n:
            if row[c]:
                start = c
                while c < n and row[c]:
                    c += 1
                rects.append(f'<rect x="{start + quiet}" y="{r + quiet}" width="{c - start}" height="1"/>')
            else:
                c += 1
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb} {vb}" '
        f'shape-rendering="crispEdges" role="img" aria-label="Pairing QR code">'
        f'<rect width="{vb}" height="{vb}" fill="{bg}"/>'
        f'<g fill="{fg}">{"".join(rects)}</g>'
        f"</svg>"
    )
