"""Extract embedded JPEG images from a scanned PDF (no external libraries)."""

import re
import sys
import os


def extract(path, outdir):
    data = open(path, "rb").read()
    os.makedirs(outdir, exist_ok=True)
    # find JPEG streams: <</Filter /DCTDecode ... >> stream ... endstream
    n = 0
    for m in re.finditer(rb"/Subtype\s*/Image", data):
        start = max(0, m.start() - 2000)
        head = data[start:m.start() + 2000]
        if b"DCTDecode" not in head:
            continue
        s = data.find(b"stream", m.start())
        if s < 0:
            continue
        j = s + len(b"stream")
        while j < len(data) and data[j] in b"\r\n":
            j += 1
        e = data.find(b"endstream", j)
        if e < 0:
            continue
        blob = data[j:e]
        if not blob.startswith(b"\xff\xd8"):
            continue
        n += 1
        out = os.path.join(outdir, f"page{n:02d}.jpg")
        with open(out, "wb") as fh:
            fh.write(blob)
        print(out, len(blob))
    print("images:", n)


if __name__ == "__main__":
    extract(sys.argv[1], sys.argv[2])
