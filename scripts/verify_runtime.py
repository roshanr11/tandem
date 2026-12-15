"""Refuse to launch a packaged Python runtime from a different checkout."""

from importlib.util import find_spec
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "aftertouch"


def files(root: Path):
    # Include all Python modules and data, never interpreter caches.
    return {
        path.relative_to(root)
        for path in root.rglob("*")
        if path.suffix in {".py", ".json"} and path.is_file()
    }


def verify(source: Path, installed: Path) -> int:
    if source.resolve() == installed.resolve():
        raise ValueError("This check needs an installed, non-editable copy of Tandem.")
    wanted = files(source)
    found = files(installed)
    if not wanted:
        raise ValueError("Run the check from a complete Tandem checkout.")
    changed = sum(
        (source / path).read_bytes() != (installed / path).read_bytes() for path in wanted & found
    )
    if wanted != found or changed:
        raise ValueError(
            f"Tandem runtime mismatch. {len(wanted - found)} missing, "
            f"{len(found - wanted)} extra, {changed} changed. Rebuild from this checkout."
        )
    return len(wanted)


def main():
    spec = find_spec("aftertouch")
    if not spec or not spec.origin:
        raise SystemExit("Install the Tandem runtime first.")
    try:
        count = verify(SOURCE, Path(spec.origin).parent)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except OSError:
        raise SystemExit("Could not read both copies of the Tandem runtime.") from None
    print(f"Tandem runtime matches the checkout ({count} files).")


if __name__ == "__main__":
    main()
