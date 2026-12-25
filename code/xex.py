"""Minimal XEX2 reader for a decrypted, basic-compressed (or uncompressed) xex.

Maps virtual addresses to file offsets so strings, pointers and code can be
patched in place without re-encrypting.
"""
import struct

BASE = 0x82000000


class Xex:
    def __init__(self, path):
        self.path = path
        self.data = bytearray(open(path, 'rb').read())
        d = self.data
        if d[:4] != b'XEX2':
            raise ValueError('not a XEX2 file')
        self.pe_off = struct.unpack('>I', d[8:12])[0]
        n = struct.unpack('>I', d[0x14:0x18])[0]
        self.headers = {}
        for i in range(n):
            k, v = struct.unpack('>II', d[0x18 + 8 * i:0x20 + 8 * i])
            self.headers[k] = v
        ffi = self.headers[0x3FF]
        size, enc, comp = struct.unpack('>IHH', d[ffi:ffi + 8])
        if enc != 0:
            raise ValueError('xex is encrypted; decrypt it first (xextool -e u)')
        # list of (va, file_off, length) for the data blocks
        self.blocks = []
        va, off = BASE, self.pe_off
        if comp == 1:
            for p in range(ffi + 8, ffi + size, 8):
                dsz, zsz = struct.unpack('>II', d[p:p + 8])
                self.blocks.append((va, off, dsz))
                va += dsz + zsz
                off += dsz
        elif comp == 0:
            self.blocks.append((va, off, len(d) - off))
        else:
            raise ValueError('xex is normal-compressed; use xextool -c b')
        self.image_end = va

    def off(self, va):
        for bva, boff, ln in self.blocks:
            if bva <= va < bva + ln:
                return boff + va - bva
        raise ValueError(f'{va:08x} is not backed by file data')

    def read(self, va, n):
        o = self.off(va)
        if self.off(va + n - 1) != o + n - 1:
            raise ValueError('read crosses a block boundary')
        return bytes(self.data[o:o + n])

    def write(self, va, b):
        o = self.off(va)
        if n := len(b):
            if self.off(va + n - 1) != o + n - 1:
                raise ValueError('write crosses a block boundary')
        self.data[o:o + len(b)] = b

    def u32(self, va):
        return struct.unpack('>I', self.read(va, 4))[0]

    def w32(self, va, v):
        self.write(va, struct.pack('>I', v))

    def cstr(self, va):
        o = self.off(va)
        return bytes(self.data[o:self.data.index(0, o)])

    def save(self, path):
        open(path, 'wb').write(self.data)
