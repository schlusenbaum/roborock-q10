"""Build manual and HACS archives from an explicit list of runtime files."""

import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

COMPONENT = Path("custom_components/roborock_q10")
FILES = (
    "__init__.py", "button.py", "catalog.py", "config_flow.py",
    "diagnostics.py", "image.py", "map_helpers.py", "profiles.py",
    "rooms.py", "runtime.py", "select.py", "sensor.py", "switch.py",
    "manifest.json", "services.yaml", "translations/de.json",
    "translations/en.json", "brand/icon.png", "brand/icon@2x.png",
)


def build():
    """Package the component only. Local references and unrelated files stay out."""
    files = {}
    for name in FILES:
        path = COMPONENT / name
        if path.resolve() != Path.cwd() / path:
            raise ValueError(f"Unexpected link: {path}")
        content = path.read_bytes()
        if path.suffix == ".py":
            compile(content, str(path), "exec")
        elif path.suffix == ".json":
            json.loads(content)
        files[name] = content

    dest = Path("dist")
    dest.mkdir(exist_ok=True)
    for filename, prefix in (
        ("roborock-q10-manual.zip", COMPONENT.as_posix() + "/"),
        ("roborock_q10.zip", ""),
    ):
        archive = dest / filename
        with ZipFile(archive, "w", ZIP_DEFLATED) as output:
            for name, content in files.items():
                output.writestr(prefix + name, content)
        with ZipFile(archive) as check:
            if check.testzip() or check.namelist() != [prefix + name for name in FILES]:
                raise ValueError(f"Invalid archive: {archive}")
        print(f"{archive} ({len(files)} files)")


if __name__ == "__main__":
    build()
