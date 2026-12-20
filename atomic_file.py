"""Replace a local file only after its full contents have been written."""

import os
import tempfile


def write_bytes(path: str, data: bytes) -> None:
    # A sibling temporary file keeps the rename on the same filesystem.
    temp = tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(path)), delete=False)
    try:
        with temp:
            temp.write(data)
        os.replace(temp.name, path)
    finally:
        if os.path.exists(temp.name):
            os.unlink(temp.name)
