#!/usr/bin/env python3
"""Merge the Tasmota .ino files into one C++ file: ino2cpp.py [--arduino] SOURCE_DIR OUTPUT

Replaces the .ino handling of PlatformIO (pio-tools/pre_source_dir.py and pioino.py):
- tasmota.ino first, then all files in tasmota_*/ ordered by name
- a prototype for every function which is not declared already, in front of the first function

Two things differ from PlatformIO. Arduino.h is only included with --arduino (for ESP8266), and the
merged file is not run through the preprocessor. Comments stay in place and "#line" makes the compiler report the .ino file.
"""

import re
import sys
from pathlib import Path

MAIN = "tasmota.ino"

# Same rules as PlatformIO, as the sources are written for them: a function has one or two words as
# return type and plain arguments, so no default values and no function pointers.
PROTOTYPE = re.compile(
    r"^((?:template<.*>\s*)?(?:[a-z_\d&]+\*?\s+){1,2}([a-z_\d]+\s*)\([a-z_,.*&\[\]\s\d]*\))\s*(\{|;)", re.M | re.I)
KEYWORDS = {"if", "else", "while", "for", "switch", "return"}
COMMENT_OR_STRING = re.compile(r'//[^\n]*|/\*.*?\*/|R"([^()\\ ]{0,16})\(.*?\)\1"|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)


def source_files(source_dir):
    others = sorted(source_dir.glob("tasmota_*/*.ino"), key=lambda p: p.relative_to(source_dir).as_posix())
    return [source_dir / MAIN, *others]


def blank_comments(text):
    """Replace comments with spaces, so that all positions stay the same."""
    def blank(match):
        s = match.group(0)
        return re.sub(r"[^\n]", " ", s) if s.startswith("/") else s
    return COMMENT_OR_STRING.sub(blank, text)


def find_functions(code):
    """Return [(signature, position)] of the functions which need a prototype."""
    declared = set()
    defined = []
    for m in PROTOTYPE.finditer(code):
        signature, name, end = m.group(1).strip(), m.group(2).strip(), m.group(3)
        if name in KEYWORDS or signature.split()[0] in KEYWORDS:
            continue
        if end == ";":
            declared.add(signature)
        else:
            defined.append((signature, m.start()))
    return [(s, pos) for s, pos in defined if s not in declared]


def convert(source_dir):
    parts = []
    for path in source_files(source_dir):
        parts.append(f'#line 1 "{path.as_posix()}"\n{path.read_text(encoding="utf-8")}\n')
    text = "".join(parts)
    code = blank_comments(text)
    functions = find_functions(code)
    if not functions:
        return text

    # Prototypes go in front of the first function, or of the first use of a function as a pointer
    split = functions[0][1]
    names = "|".join({re.search(r"(\w+)\s*\(", s).group(1) for s, _ in functions})
    if pointer := re.search(rf"\([^&(]*&({names})[^)]*\)", code[:split]):
        split = code.rfind("\n", 0, pointer.start()) + 1
    marker = text.rfind('#line 1 "', 0, split)
    line = text.count("\n", marker, split)
    current = text[marker:text.index("\n", marker)].split('"')[1]
    prototypes = "".join(s + ";\n" for s, _ in functions)
    return f'{text[:split]}{prototypes}#line {line} "{current}"\n{text[split:]}'


def main():
    args = sys.argv[1:]
    arduino = "--arduino" in args
    if arduino:
        args.remove("--arduino")
    if len(args) != 2:
        sys.exit(__doc__)
    text = convert(Path(args[0]).resolve())
    if arduino:
        text = "#include <Arduino.h>\n" + text
    output = Path(args[1])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
