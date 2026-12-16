#!/usr/bin/env python3
"""Extract inline JavaScript from index.html for Node syntax validation."""
import re
import sys
from pathlib import Path

source = Path(sys.argv[1]).read_text(encoding="utf-8")
blocks = re.findall(r"<script\\b[^>]*>(.*?)</script>", source, flags=re.S | re.I)
if not blocks:
    raise SystemExit("No inline script blocks found")
Path(sys.argv[2]).write_text("\\n;\\n".join(blocks), encoding="utf-8")
print(f"Extracted {len(blocks)} inline script block(s) for syntax validation")
