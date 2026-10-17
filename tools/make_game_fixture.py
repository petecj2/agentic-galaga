"""Cut a tracker fixture from a spike dump: one whole game, from the end of the
self-test to just past game over, every frame, compressed.

    uv run python tools/make_game_fixture.py spike/data/s2.bin 840 4260 tests/fixtures/s2_game.bin.xz
"""

import lzma
import sys

from agentic_galaga.game.memory_map import RAM_SIZE

src, first, last, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
data = open(src, "rb").read()[first * RAM_SIZE:last * RAM_SIZE]
with lzma.open(out, "wb", preset=9) as fh:
    fh.write(data)
print(f"{(last - first)} frames -> {out}")
