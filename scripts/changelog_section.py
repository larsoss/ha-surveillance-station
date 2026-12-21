"""Print the CHANGELOG.md section of one version (used for release notes).

Usage: python scripts/changelog_section.py 0.3.5
Exits with status 1 when CHANGELOG.md has no section for that version.
"""

import re
import sys
from pathlib import Path


def section(text: str, version: str) -> str | None:
    match = re.search(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|^\[[^\]]+\]: |\Z)",
        text,
        flags=re.M | re.S,
    )
    if not match:
        return None
    body = match.group(1).strip()
    return body or None


def main() -> int:
    version = sys.argv[1].lstrip("v")
    text = Path(__file__).resolve().parent.parent.joinpath("CHANGELOG.md").read_text(encoding="utf-8")
    body = section(text, version)
    if body is None:
        print(f"CHANGELOG.md has no entry for version {version}", file=sys.stderr)
        return 1
    print(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
