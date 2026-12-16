#!/usr/bin/env python3
"""Extract inline JavaScript from index.html for Node syntax validation."""
import sys
from html.parser import HTMLParser
from pathlib import Path

class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.blocks = []
        self.current = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            self.active = True
            self.current = []

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self.active:
            self.blocks.append("".join(self.current))
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.current.append(data)

parser = Scripts()
parser.feed(Path(sys.argv[1]).read_text(encoding="utf-8"))
if not parser.blocks:
    raise SystemExit("No inline script blocks found")
Path(sys.argv[2]).write_text("\n;\n".join(parser.blocks), encoding="utf-8")
print(f"Extracted {len(parser.blocks)} inline script block(s) for syntax validation")
