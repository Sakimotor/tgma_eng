#!/usr/bin/env python3
"""Build the English default.xex for Tetris The Grand Master Ace (1.0.3).

    python3 build.py <japanese 1.0.3 decrypted xex> <output xex>

The input must be the decrypted, basic-compressed (or uncompressed) xex
(xextool -e u -c b). strings.json lists {addr, jp, en} for every string to
translate. For each string the script finds every reference itself:
  - aligned 32-bit pointers in .rdata/.data
  - lis/addi pairs in .text (only the addi immediate is changed, so a shared
    lis is never touched)
The original slots of all relocatable strings form a free pool, and the
English text is allocated inside that pool only, so nothing outside a known
string slot is ever overwritten. Strings with no patchable reference are
written in place, and must fit their original slot.
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from collections import defaultdict

from xex import Xex
from refs import scan_code, scan_data

HERE = os.path.dirname(os.path.abspath(__file__))
RDATA = (0x82000400, 0x82046d30)
# unused tail of .rdata, before .pdata (still inside the same file block)
EXTRA_SPACE = [(0x82046d30, 0x82046e00)]

# code patches: (source, load address, size in bytes, symbols for the linker)
CODE_PATCHES = [
    ('patches/promote.S', 0x820860d8, 32, {'sprintf': 0x82310d90}),
    ('patches/force_unlock.S', 0x8208cf98, 8, {}),
]


def align4(v):
    return (v + 3) & ~3


def slot_end(x, addr, length):
    """End of the string slot: terminator plus zero padding up to 4-byte alignment."""
    end = addr + length + 1
    while end & 3 and x.read(end, 1) == b'\0':
        end += 1
    return end


def assemble(src, addr, syms):
    with tempfile.TemporaryDirectory() as tmp:
        obj, elf, binf = (os.path.join(tmp, n) for n in ('p.o', 'p.elf', 'p.bin'))
        subprocess.run(['xenon-as', '-mregnames', '-o', obj, os.path.join(HERE, src)], check=True)
        cmd = ['xenon-ld', f'-Ttext=0x{addr:08x}', '-o', elf, obj]
        cmd += [f'--defsym={k}=0x{v:08x}' for k, v in syms.items()]
        subprocess.run(cmd, check=True)
        subprocess.run(['xenon-objcopy', '-O', 'binary', '-j', '.text', elf, binf], check=True)
        return open(binf, 'rb').read()


class Pool:
    def __init__(self):
        self.free = []  # list of [start, end)

    def add(self, a, b):
        if b > a:
            self.free.append([a, b])

    def merge(self):
        self.free.sort()
        out = []
        for a, b in self.free:
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        self.free = out

    def alloc(self, size, lo=0, hi=0xffffffff):
        """Best fit of a 4-aligned block of `size` bytes whose start lies in [lo, hi]."""
        best = None
        for blk in self.free:
            start = max(align4(blk[0]), align4(lo))
            if start > hi or start + size > blk[1]:
                continue
            waste = blk[1] - blk[0] - size
            if best is None or waste < best[0]:
                best = (waste, blk, start)
        if best is None:
            return None
        _, blk, start = best
        tail = [start + size, blk[1]]
        blk[1] = start
        if tail[1] > tail[0]:
            self.free.append(tail)
        self.free = [b for b in self.free if b[1] > b[0]]
        return start

    def total(self):
        return sum(b - a for a, b in self.free)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1:]
    x = Xex(src)
    entries = json.load(open(os.path.join(HERE, 'strings.json'), encoding='utf-8'))

    code = scan_code(x)
    data = scan_data(x)
    # every referenced address, to detect references into the middle of a slot
    all_targets = set(code) | set(data)

    errors = []
    items = []
    for e in entries:
        addr = int(e['addr'], 16)
        jp = e['jp'].encode('shift-jis')
        en = e['en'].encode('shift-jis')
        cur = x.cstr(addr)
        if cur != jp:
            errors.append(f"{addr:08x}: expected {e['jp']!r}, found {cur.decode('sjis', 'replace')!r}")
            continue
        end = slot_end(x, addr, len(jp))
        inner = [t for t in all_targets if addr < t < end]
        drefs = data.get(addr, [])
        crefs = code.get(addr, [])
        items.append(dict(addr=addr, jp=jp, en=en, end=end, drefs=drefs, crefs=crefs,
                          movable=bool(drefs or crefs) and not inner, inner=inner, text=e['en']))
    if errors:
        sys.exit('strings.json does not match the input xex:\n  ' + '\n  '.join(errors))

    # slots must not overlap each other
    items.sort(key=lambda i: i['addr'])
    for a, b in zip(items, items[1:]):
        if b['addr'] < a['end']:
            sys.exit(f"overlapping entries {a['addr']:08x} and {b['addr']:08x}")

    pool = Pool()
    for it in items:
        if it['movable']:
            pool.add(it['addr'], it['end'])
    for a, b in EXTRA_SPACE:
        if x.read(a, b - a) == bytes(b - a):
            pool.add(a, b)
    pool.merge()

    # blank every slot first, then write
    for it in items:
        x.write(it['addr'], bytes(it['end'] - it['addr']))

    fixed = [i for i in items if not i['movable']]
    for it in fixed:
        room = it['end'] - it['addr'] - 1
        if len(it['en']) > room:
            errors.append(f"{it['addr']:08x} {it['text']!r}: no patchable reference, "
                          f"must fit in {room} bytes (is {len(it['en'])})")
        x.write(it['addr'], it['en'][:room] + b'\0')

    movable = [i for i in items if i['movable']]
    # code-referenced strings are range-constrained: place them first, longest first
    movable.sort(key=lambda i: (not i['crefs'], -len(i['en'])))
    for it in movable:
        size = len(it['en']) + 1
        lo, hi = 0, 0xffffffff
        for lis, addi, _ in it['crefs']:
            base = (x.u32(lis) & 0xffff) << 16
            lo, hi = max(lo, base - 0x8000), min(hi, base + 0x7fff)
        new = pool.alloc(size, lo, hi)
        if new is None:
            errors.append(f"{it['addr']:08x} {it['text']!r}: no free space ({size} bytes)")
            continue
        x.write(new, it['en'] + b'\0')
        for ref in it['drefs']:
            x.w32(ref, new)
        for lis, addi, _ in it['crefs']:
            base = (x.u32(lis) & 0xffff) << 16
            w = x.u32(addi)
            x.w32(addi, (w & 0xffff0000) | ((new - base) & 0xffff))
        it['new'] = new

    for srcf, addr, size, syms in CODE_PATCHES:
        blob = assemble(srcf, addr, syms)
        if len(blob) != size:
            errors.append(f'{srcf}: assembled to {len(blob)} bytes, expected {size}')
            continue
        x.write(addr, blob)

    if errors:
        sys.exit('build failed:\n  ' + '\n  '.join(errors))

    x.save(dst)
    print(f'{len(items)} strings ({len(movable)} relocated, {len(fixed)} in place), '
          f'{pool.total()} bytes left in the pool -> {dst}')


if __name__ == '__main__':
    main()
