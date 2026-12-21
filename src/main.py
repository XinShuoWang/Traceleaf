"""Entry point for the isolated Python runtime."""

import sys
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "src"), str(root / "tools/pylib")]
    from cli import main

    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as e:  # noqa: BLE001 — separate upstream failures at the CLI boundary
        sys.exit("Traceleaf: " + str(e))
