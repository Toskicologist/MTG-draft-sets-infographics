"""Delete 17Lands exports that are byte-identical to the next newer export of
the same set. Run by update-sos.yml after the refreshes, before the commit.

Version 1.0.0 (2026-12-09).

Until 2026-12-09 every daily run saved a new dated CSV (and its card-images
JSON sidecar) even when 17Lands had nothing new, so the repo held ~980 export
files with ~200 distinct contents. fetch_17lands.py now reuses the newest file
when the bytes match, so this mostly cleans up the backlog; it stays in the
workflow as a cheap guard.

What it keeps, always:
  * the NEWEST export of every set (fetch_17lands compares against it, and the
    pages show its date);
  * of a run of identical files, the newest one, so a file a page last pointed
    at survives;
  * any export whose file name appears in another tracked text file (a page or
    config that loads it by name), whatever its content. Not counted: the refresh
    log in 17lands-quiz/data/, which names every day's source file (provenance
    only; the identical bytes survive under the newer name);
  * anything not named exactly "<SET> card-ratings-YYYY-MM-DD THHMM.csv"
    (hand-saved exports, older naming).
A deleted CSV takes its "card-images" sidecar with it; quiz_updater only ever
reads the sidecar next to the CSV it is applying.

Dry run by default; --apply deletes. Prints one summary line per set.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXPORTS = REPO / "mtg" / "shared-data" / "17lands exports"
NAME_RE = re.compile(r"^([A-Z0-9]+) card-ratings-(\d{4}-\d{2}-\d{2}) T(\d{4})\.csv$")
TEXT_SUFFIXES = {".html", ".js", ".json", ".py", ".yml", ".yaml", ".md", ".txt", ".csv", ".mjs"}


def referenced_names(exports_dir: Path) -> set[str]:
    """Export file names mentioned by any tracked text file outside the exports
    folder, in the repo that holds the folder (<repo>/mtg/shared-data/<folder>)."""
    repo = exports_dir.parents[2]
    try:
        out = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"],
                             capture_output=True, check=True).stdout
        files = [repo / p for p in out.decode("utf-8").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        files = [p for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts]
    blob = []
    for f in files:
        if f.suffix.lower() not in TEXT_SUFFIXES or exports_dir in f.parents or not f.is_file():
            continue
        if repo / "17lands-quiz" / "data" in f.parents:
            continue  # the quiz data's refresh log names each day's source file; the
                      # same bytes survive under the newer name, so it doesn't count
        try:
            blob.append(f.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
    text = "\n".join(blob)
    return {p.name for p in exports_dir.glob("*.csv")
            if p.name in text or p.name.replace(" ", "%20") in text}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="delete (default: dry run)")
    ap.add_argument("--dir", type=Path, default=EXPORTS, help="exports folder")
    args = ap.parse_args(argv)
    exports_dir = args.dir.resolve()
    if not exports_dir.is_dir():
        print(f"No exports folder at {exports_dir} - nothing to do.")
        return 0

    protected = referenced_names(exports_dir)
    by_set: dict[str, list[Path]] = {}
    for p in exports_dir.glob("*.csv"):
        m = NAME_RE.match(p.name)
        if m:
            by_set.setdefault(m.group(1), []).append(p)

    total_files = total_bytes = 0
    for code in sorted(by_set):
        files = sorted(by_set[code], key=lambda p: p.name)  # date + time sort by name
        doomed: list[Path] = []
        for older, newer in zip(files, files[1:]):
            if older.name in protected:
                continue
            if older.stat().st_size == newer.stat().st_size and older.read_bytes() == newer.read_bytes():
                doomed.append(older)
        nbytes = 0
        for csv in doomed:
            side = csv.with_name(csv.name.replace("card-ratings", "card-images", 1)[:-4] + ".json")
            for f in (csv, side):
                if f.exists():
                    nbytes += f.stat().st_size
                    total_files += 1
                    if args.apply:
                        f.unlink()
        total_bytes += nbytes
        print(f"  {code:5} {len(files):4} exports, {len(doomed):4} duplicates "
              f"{'deleted' if args.apply else 'would go'} ({nbytes / 1e6:.1f} MB with sidecars)")
    kept = sorted(n for n in protected if NAME_RE.match(n))
    if kept:
        print(f"  kept {len(kept)} export(s) other files name: {', '.join(kept[:6])}"
              + (" ..." if len(kept) > 6 else ""))
    print(f"{'Deleted' if args.apply else 'Dry run: would delete'} {total_files} files, "
          f"{total_bytes / 1e6:.1f} MB.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
