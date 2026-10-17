"""Read spike dumps: 5,120 bytes a frame, regions $8000-$87FF, $8800-$8BFF, $9000-$93FF, $9800-$9BFF."""
import sys
REGIONS = [(0x8000, 0x800), (0x8800, 0x400), (0x9000, 0x400), (0x9800, 0x400)]
FRAME = sum(n for _, n in REGIONS)
def offset(addr):
    o = 0
    for base, n in REGIONS:
        if base <= addr < base + n:
            return o + addr - base
        o += n
    raise KeyError(hex(addr))
def load(path):
    data = open(path, "rb").read()
    return [data[i:i + FRAME] for i in range(0, len(data), FRAME)]
def rd(frame, addr):
    return frame[offset(addr)]
