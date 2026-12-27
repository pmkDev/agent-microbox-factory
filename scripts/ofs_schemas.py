"""The Open Factory Spec's JSON schemas in this repository, held to one pinned commit.

    uv run --locked python scripts/ofs_schemas.py check    # CI: the copy is the pinned commit's
    uv run --locked python scripts/ofs_schemas.py update   # after raising the pin

The copy is never edited by hand. What the factory adds or leaves out is in its own schema and code
(docs/factory-format.md).
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

REPOSITORY = "https://github.com/warpdotdev/open-factory-spec"
# renovate: datasource=git-refs depName=https://github.com/warpdotdev/open-factory-spec branch=main
COMMIT = "131a6e04ef01c287967a0470a55a9cf48b05b907"

COPY = Path(__file__).parents[1] / "packages/factory/src/factory/schemas/open-factory-spec"


def published() -> dict[str, bytes]:
    """The license and every schema of the pinned commit, by file name."""
    with tempfile.TemporaryDirectory() as checkout:

        def git(*arguments: str) -> None:
            subprocess.run(["git", "-C", checkout, *arguments], check=True)

        git("init", "--quiet")
        git("fetch", "--quiet", "--depth", "1", REPOSITORY, COMMIT)
        git("checkout", "--quiet", "FETCH_HEAD")
        root = Path(checkout)
        files = [root / "LICENSE", *root.glob("schemas/*.json")]
        if links := [file.name for file in files if file.is_symlink()]:
            sys.exit(f"symbolic links at {COMMIT}: {', '.join(links)}")
        return {file.name: file.read_bytes() for file in files}


def main() -> int:
    parser = argparse.ArgumentParser(description="The copy of the Open Factory Spec's schemas.")
    parser.add_argument("action", choices=["check", "update"])
    action = parser.parse_args().action

    wanted = published()
    copied = {file.name: file.read_bytes() for file in COPY.iterdir()} if COPY.exists() else {}
    different = sorted(
        name for name in wanted.keys() | copied.keys() if wanted.get(name) != copied.get(name)
    )
    if action == "update":
        COPY.mkdir(parents=True, exist_ok=True)
        for name in different:
            if name in wanted:
                (COPY / name).write_bytes(wanted[name])
            else:
                (COPY / name).unlink()
        print(f"{len(different)} of {len(wanted)} files changed to {COMMIT}")
        return 0
    if different:
        print(f"not as published at {COMMIT}: {', '.join(different)}", file=sys.stderr)
        return 1
    print(f"{len(wanted)} files as published at {COMMIT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
