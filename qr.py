"""Γεννήτορας QR code σε καθαρή Python (χωρίς εξωτερικές βιβλιοθήκες).

Υποστηρίζει byte mode, διόρθωση σφαλμάτων επιπέδου M και εκδόσεις 1–10 (έως ~210 bytes),
αρκετά για συνδέσμους εγγραφής. Επιστρέφει SVG.
"""

# (συνολικά codewords, ec ανά block, [(πλήθος blocks, data codewords ανά block), ...]) – επίπεδο M
EC_M = {
    1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]), 5: (24, [(2, 43)]),
    6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]), 9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
         9: [6, 26, 46], 10: [6, 28, 50]}

# ---------------------------------------------------------------- GF(256) / Reed-Solomon
EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = _x
    LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _gmul(a, b):
    return 0 if a == 0 or b == 0 else EXP[LOG[a] + LOG[b]]


def _rs_generator(n):
    g = [1]
    for i in range(n):
        g = [a ^ _gmul(b, EXP[i]) for a, b in zip(g + [0], [0] + g)]
    return g


def _rs_ec(data, n):
    gen = _rs_generator(n)
    res = list(data) + [0] * n
    for i in range(len(data)):
        coef = res[i]
        if coef:
            for j in range(1, len(gen)):
                res[i + j] ^= _gmul(gen[j], coef)
    return res[len(data):]


# ---------------------------------------------------------------- κωδικοποίηση
def _data_codewords(data, version):
    ec, groups = EC_M[version]
    capacity = sum(n * k for n, k in groups)
    bits = [0, 1, 0, 0]                                     # byte mode
    count_len = 8 if version < 10 else 16
    bits += [(len(data) >> i) & 1 for i in reversed(range(count_len))]
    for b in data:
        bits += [(b >> i) & 1 for i in reversed(range(8))]
    bits += [0] * min(4, capacity * 8 - len(bits))          # terminator
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    while len(words) < capacity:
        words.append(pad[(len(words) - len(bits) // 8) % 2])
    # blocks και διαπλοκή
    blocks, pos = [], 0
    for n, k in groups:
        for _ in range(n):
            blocks.append(words[pos:pos + k])
            pos += k
    ecs = [_rs_ec(b, ec) for b in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        out += [b[i] for b in blocks if i < len(b)]
    for i in range(ec):
        out += [e[i] for e in ecs]
    return out


def _bch(value, poly, bits):
    v = value << (poly.bit_length() - 1)
    while v.bit_length() >= poly.bit_length():
        v ^= poly << (v.bit_length() - poly.bit_length())
    return (value << (poly.bit_length() - 1)) | v


MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
]


def _base_matrix(version):
    size = 17 + 4 * version
    m = [[None] * size for _ in range(size)]

    def finder(r0, c0):
        for r in range(-1, 8):
            for c in range(-1, 8):
                rr, cc = r0 + r, c0 + c
                if 0 <= rr < size and 0 <= cc < size:
                    inside = 0 <= r <= 6 and 0 <= c <= 6
                    dark = inside and (r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4))
                    m[rr][cc] = dark
    finder(0, 0)
    finder(0, size - 7)
    finder(size - 7, 0)
    for i in range(8, size - 8):                              # timing
        m[6][i] = m[i][6] = i % 2 == 0
    pos = ALIGN[version]
    for r in pos:
        for c in pos:
            # όχι πάνω στους τρεις ανιχνευτές (στις γραμμές timing τοποθετούνται κανονικά)
            if (r, c) in ((pos[0], pos[0]), (pos[0], pos[-1]), (pos[-1], pos[0])):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    m[r + dr][c + dc] = max(abs(dr), abs(dc)) != 1
    m[size - 8][8] = True                                     # dark module
    # δέσμευση περιοχών format/version
    for i in range(9):
        if m[8][i] is None:
            m[8][i] = False
        if m[i][8] is None:
            m[i][8] = False
    for i in range(8):
        if m[8][size - 1 - i] is None:
            m[8][size - 1 - i] = False
        if m[size - 1 - i][8] is None:
            m[size - 1 - i][8] = False
    if version >= 7:
        for i in range(6):
            for j in range(3):
                m[i][size - 11 + j] = False
                m[size - 11 + j][i] = False
    return m


def _place(m, codewords, reserved):
    size = len(m)
    bits = []
    for w in codewords:
        bits += [(w >> i) & 1 for i in reversed(range(8))]
    idx, col, up = 0, size - 1, True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not reserved[r][c]:
                    m[r][c] = bool(bits[idx]) if idx < len(bits) else False
                    idx += 1
        up = not up
        col -= 2


def _format(m, mask, version):
    size = len(m)
    fmt = _bch((0b00 << 3) | mask, 0b10100110111, 15) ^ 0b101010000010010   # επίπεδο M = 00
    b = [(fmt >> i) & 1 for i in range(15)]                   # b[0] = LSB
    # γύρω από τον πάνω-αριστερά ανιχνευτή
    coords = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8),
              (2, 8), (1, 8), (0, 8)]
    for i, (r, c) in enumerate(coords):
        m[r][c] = bool(b[14 - i])
    # δεύτερο αντίγραφο
    for i in range(7):
        m[size - 1 - i][8] = bool(b[14 - i])
    for i in range(8):
        m[8][size - 8 + i] = bool(b[14 - 7 - i])
    m[size - 8][8] = True
    if version >= 7:
        v = _bch(version, 0b1111100100101, 18)
        for i in range(18):
            bit = bool((v >> i) & 1)
            r, c = i // 3, i % 3
            m[r][size - 11 + c] = bit
            m[size - 11 + c][r] = bit


def _penalty(m):
    size, score = len(m), 0
    for grid in (m, list(map(list, zip(*m)))):
        for row in grid:
            run, prev = 0, None
            for v in row:
                if v == prev:
                    run += 1
                else:
                    if run >= 5:
                        score += run - 2
                    run, prev = 1, v
            if run >= 5:
                score += run - 2
            s = "".join("1" if v else "0" for v in row)
            score += 40 * (s.count("10111010000") + s.count("00001011101"))
    for r in range(size - 1):
        for c in range(size - 1):
            if m[r][c] == m[r + 1][c] == m[r][c + 1] == m[r + 1][c + 1]:
                score += 3
    dark = sum(v for row in m for v in row)
    score += abs(dark * 100 // (size * size) - 50) // 5 * 10
    return score


def make(text):
    """Επιστρέφει τον πίνακα QR (λίστα γραμμών με True = μαύρο)."""
    data = text.encode("utf-8")
    for version in range(1, 11):
        ec, groups = EC_M[version]
        cap = sum(n * k for n, k in groups) * 8 - 4 - (8 if version < 10 else 16)
        if len(data) * 8 <= cap:
            break
    else:
        raise ValueError("Το κείμενο είναι πολύ μεγάλο για QR έως έκδοση 10.")
    codewords = _data_codewords(data, version)
    base = _base_matrix(version)
    reserved = [[v is not None for v in row] for row in base]
    best, best_score = None, None
    for mask in range(8):
        m = [row[:] for row in base]
        _place(m, codewords, reserved)
        f = MASKS[mask]
        for r in range(len(m)):
            for c in range(len(m)):
                if not reserved[r][c] and f(r, c):
                    m[r][c] = not m[r][c]
        _format(m, mask, version)
        s = _penalty(m)
        if best_score is None or s < best_score:
            best, best_score = m, s
    return best


def svg(text, size=280, border=4, color="#111"):
    m = make(text)
    n = len(m) + 2 * border
    path = "".join(f"M{c + border},{r + border}h1v1h-1z" for r, row in enumerate(m) for c, v in enumerate(row) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" width="{size}" height="{size}" '
            f'shape-rendering="crispEdges" role="img" aria-label="QR code"><rect width="{n}" height="{n}" fill="#fff"/>'
            f'<path d="{path}" fill="{color}"/></svg>')
