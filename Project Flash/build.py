#!/usr/bin/env python3
"""Join src/app.py and src/page.html into pitwall.py, the one file that runs on the iPad or the Mac.

Everything is written as plain ASCII, so copying and pasting can't damage it.
Run it after every change:  python3 build.py
"""
import ast
import pathlib

HERE = pathlib.Path(__file__).resolve().parent


def ascii_js(text):
    return "".join(c if ord(c) < 128 else "\\u%04x" % ord(c) for c in text)


def ascii_html(text):
    return "".join(c if ord(c) < 128 else "&#%d;" % ord(c) for c in text)


def build():
    app = (HERE / "src/app.py").read_text(encoding="utf-8")
    page = (HERE / "src/page.html").read_text(encoding="utf-8").strip()
    start, end = page.index("<script>{"), page.index("}</script>")
    page = ascii_html(page[:start]) + ascii_js(page[start:end]) + ascii_html(page[end:])
    if '"""' in page:
        raise SystemExit('src/page.html must not contain """')
    out = app.replace("@@PAGE@@", page)
    out.encode("ascii")
    ast.parse(out, feature_version=(3, 9))
    return out


if __name__ == "__main__":
    text = build()
    (HERE / "pitwall.py").write_text(text, encoding="ascii")
    print("Wrote pitwall.py, %d characters" % len(text))
