"""Prepare a disposable KO_HOME for the sibling KOReader SDL emulator."""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


def prepare(home: Path) -> None:
    home.mkdir()  # Never install the test patch into an existing reader profile.
    archive = home / "xray.zip"
    subprocess.run([sys.executable, ".github/package_plugin.py", str(archive)], cwd=ROOT, check=True)
    with ZipFile(archive) as package:
        package.extractall(home / "plugins")
    (home / "patches").mkdir()
    shutil.copy(Path(__file__).with_name("2-xray.lua"), home / "patches")

    # Give CRE enough content to exercise both sides of a progress boundary.
    with ZipFile(home / "book.epub", "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", """<container version="1.0"
            xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
            <rootfile full-path="book.opf" media-type="application/oebps-package+xml"/>
            </rootfiles></container>""")
        book.writestr("book.opf", """<package version="3.0"
            xmlns="http://www.idpf.org/2007/opf" unique-identifier="id">
            <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
              <dc:title>Beacon</dc:title><dc:identifier id="id">xray-test</dc:identifier>
              <dc:language>en</dc:language><meta property="dcterms:modified">2026-01-01T00:00:00Z</meta>
            </metadata><manifest>
              <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
              <item id="text" href="book.xhtml" media-type="application/xhtml+xml"/>
            </manifest><spine><itemref idref="text"/></spine></package>""")
        book.writestr("nav.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml"
            xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Contents</title></head>
            <body><nav epub:type="toc"><ol><li><a href="book.xhtml">Dawn</a></li></ol></nav></body></html>""")
        body = "".join(
            f"<p>On day {day} the tide reached the harbor. The lamp flickered and the gulls turned toward the sea.</p>"
            for day in range(1, 129)
        )
        book.writestr("book.xhtml", f"""<html xmlns="http://www.w3.org/1999/xhtml">
            <head><title>Beacon</title></head><body><h1>Dawn</h1><p>Mira lit the beacon at dawn.</p>
            {body}<p>Noah crossed the bay at night.</p></body></html>""")

    analysis = home / "book.sdr" / "xray_analysis"
    analysis.mkdir(parents=True)
    data = {
        "analysis_progress": 100, "analysis_complete": True,
        "characters": [
            {"name": "Mira", "descriptions": [
                {"percent": 1, "text": "Beacon keeper."}, {"percent": 100, "text": "Ending."}
            ]},
            {"name": "Noah", "descriptions": [{"percent": 100, "text": "Traveller."}]},
        ],
        "locations": [], "timeline": [], "themes": [],
    }
    (analysis / "xray_data.json").write_text(json.dumps(data), encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve())
