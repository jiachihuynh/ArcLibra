"""Writes webview2_iids.h: GUIDs from WebView2.h, which MinGW cannot take from the MIDL attributes."""
import re
import sys

header = open(sys.argv[1], encoding="utf-8", errors="replace").read()
rows = dict((name, guid) for guid, name in
            re.findall(r'MIDL_INTERFACE\("([0-9a-fA-F-]{36})"\)\s*(ICoreWebView2\w*)\s*:', header))
with open(sys.argv[2], "w") as out:
    for name, g in rows.items():
        a, b, c, d, e = g.split("-")
        tail = ", ".join("0x" + (d + e)[i:i + 2] for i in range(0, 16, 2))
        out.write(f"static const IID ARC_IID_{name} = {{0x{a}, 0x{b}, 0x{c}, {{{tail}}}}};\n")
print(len(rows), "interfaces")
