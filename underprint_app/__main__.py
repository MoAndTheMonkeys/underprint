"""`python -m underprint_app`, and the frozen app's entry (packaging/launcher.py)."""

import multiprocessing
import sys


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--selftest":
        from pathlib import Path

        from underprint_app.selftest import run as selftest

        return selftest(Path(sys.argv[2]))
    if unknown := [a for a in sys.argv[1:] if a.startswith("--")]:  # never open someone's jobs by a slip
        print(f"unknown option {unknown[0]}; the only one is --selftest FOLDER", file=sys.stderr)
        return 2
    from underprint_app.app import run

    return run()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
