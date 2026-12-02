"""Package public Django source and pinned browser-compatible wheels for GitHub Pages."""

import subprocess
import sys
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ("accounts", "catalog", "kutuphane", "operations", "static", "templates")
PINNED = {"asgiref", "django", "sqlparse", "xlsxwriter"}


def build():
    for asset in ("favicon.png", "library.css", "theme.js"):
        copyfile(ROOT / "static" / asset, ROOT / "docs" / asset)
    wheels = [
        line for line in (ROOT / "requirements.txt").read_text().splitlines()
        if line.split("==")[0].lower() in PINNED
    ]
    wheels.append("tzdata==2026.6")
    with TemporaryDirectory() as temporary:
        subprocess.run(
            [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
             "--dest", temporary, *wheels], check=True,
        )
        with ZipFile(ROOT / "docs/browser-app.zip", "w", ZIP_DEFLATED) as bundle:
            bundle.write(ROOT / "browser_demo/bridge.py", "bridge.py")
            tracked = subprocess.check_output(
                ["git", "ls-files", "-z", "--", *SOURCE], cwd=ROOT,
            ).decode().split("\0")
            for name in filter(None, tracked):
                bundle.write(ROOT / name, name)
            for wheel in sorted(Path(temporary).glob("*.whl")):
                with ZipFile(wheel) as dependency:
                    for file in dependency.infolist():
                        if not file.is_dir():
                            bundle.writestr("deps/" + file.filename, dependency.read(file))


if __name__ == "__main__":
    build()
