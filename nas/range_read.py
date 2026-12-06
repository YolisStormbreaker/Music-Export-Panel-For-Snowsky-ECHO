"""Write one byte range of a file to stdout, for the panel's audio stream.

    python3 range_read.py <path> <start> <length>

The panel spawns it over SSH so seeking needs no mounted share: the read is a
plain seek, not a byte-by-byte scan.
"""
import os
import sys


def main():
    path, start, length = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    with open(path, "rb") as handle:
        handle.seek(start)
        remaining = length
        out = sys.stdout.buffer
        while remaining > 0:
            chunk = handle.read(min(262144, remaining))
            if not chunk:
                break
            out.write(chunk)
            remaining -= len(chunk)
    return 0


if __name__ == "__main__":
    sys.exit(main())
