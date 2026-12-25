"""Find references to addresses: aligned data pointers, and lis/addi pairs in .text."""
import struct
from collections import defaultdict

TEXT = (0x82060000, 0x8233c8ec)
DATA_RANGES = [(0x82000400, 0x82046d30), (0x82340000, 0x82364800)]

# D-form opcodes whose rD field is a GPR that gets written
WRITES_RD = {7, 8, 12, 13, 14, 15, 32, 33, 34, 35, 40, 41, 42, 43, 46, 58}


def scan_code(x, window=64):
    """{target: [(lis_va, addi_va, reg)]} for `addi rX, rY, lo` where rY came from `lis rY, hi`."""
    out = defaultdict(list)
    start, end = TEXT
    n = (end - start) // 4
    o = x.off(start)
    words = struct.unpack(f'>{n}I', x.data[o:o + n * 4])
    last_lis = {}  # reg -> (index, hi)
    for i, w in enumerate(words):
        op = w >> 26
        rd = (w >> 21) & 31
        ra = (w >> 16) & 31
        imm = w & 0xffff
        if op == 14 and ra != 0 and ra in last_lis:  # addi rd, ra, imm
            j, hi = last_lis[ra]
            if i - j <= window:
                lo = imm - 0x10000 if imm & 0x8000 else imm
                out[((hi << 16) + lo) & 0xffffffff].append((start + 4 * j, start + 4 * i, ra))
        if op == 15 and ra == 0:  # lis rd, imm
            last_lis[rd] = (i, imm)
        elif op in WRITES_RD:
            last_lis.pop(rd, None)
        elif op == 18:  # unconditional branch: end of block
            last_lis.clear()
    return out


def scan_data(x):
    out = defaultdict(list)
    for a, b in DATA_RANGES:
        o = x.off(a)
        n = (b - a) // 4
        for k, v in enumerate(struct.unpack(f'>{n}I', x.data[o:o + n * 4])):
            out[v].append(a + 4 * k)
    return out
