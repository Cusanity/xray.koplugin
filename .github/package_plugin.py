"""Build the device-only archive from tracked Lua modules and translations."""
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def build(output: str) -> None:
    # Use the Git index as the inventory so new runtime modules ship automatically.
    paths = subprocess.check_output(
        ["git", "ls-files", "--", ":(top,glob)*.lua", "languages/*.po", "LICENSE"],
        text=True,
    ).splitlines()
    with ZipFile(output, "w") as archive:
        for name in paths:
            entry = ZipInfo("xray.koplugin/" + name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            data = Path(name).read_bytes().replace(b"\r\n", b"\n")
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    build(sys.argv[1])
