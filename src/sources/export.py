"""Preserve the original turn instants in the pinned exporter's Markdown."""

import sys
from datetime import UTC, datetime
from pathlib import Path


def instant(ms):
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat(timespec="milliseconds")


if __name__ == "__main__":
    # Only the exporter subprocess sees the adapter. Leave installed files intact.
    sys.path.insert(0, str(Path(sys.argv.pop(1)).parent / "src"))
    from ai_session_export import markdown
    from ai_session_export.cli import main

    markdown.ms_to_hhmm = instant
    main()
