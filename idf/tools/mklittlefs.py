#!/usr/bin/env python3
"""Create the LittleFS image of a factory firmware: mklittlefs.py OUTPUT SIZE FILE..."""

import sys
from pathlib import Path

from littlefs import LittleFS

BLOCK_SIZE = 4096


def main():
    output, size, *files = sys.argv[1:]
    # Same parameters as the Tasmota platform for PlatformIO. format() and mount() are separate
    # because some chips do not accept an image which was made with the automatic format.
    fs = LittleFS(block_size=BLOCK_SIZE, block_count=int(size) // BLOCK_SIZE, read_size=1, prog_size=1,
                  cache_size=BLOCK_SIZE, lookahead_size=32, block_cycles=500, name_max=64,
                  disk_version=0x00020000, mount=False)
    fs.format()
    fs.mount()
    for name in files:
        with fs.open(Path(name).name, "wb") as f:
            f.write(Path(name).read_bytes())
    Path(output).write_bytes(fs.context.buffer)


if __name__ == "__main__":
    main()
