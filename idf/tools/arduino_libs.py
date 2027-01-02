"""Find the Arduino libraries of an ESP8266 build and what to compile of them.

Follows the rules of PlatformIO for library.json and library.properties. Unlike PlatformIO it does not
search the sources for #include lines: every library which fits is built. The linker only takes what
is used, so this has no effect on the firmware.
"""

import glob
import json
import os
import re
from pathlib import Path

SOURCES = {".c", ".cc", ".cpp", ".cxx", ".c++", ".S", ".spp", ".SPP", ".sx", ".s", ".asm", ".ASM"}
NO_EXAMPLES = ["-<.git/>", "-<example/>", "-<examples/>", "-<test/>", "-<tests/>"]


def as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [v.strip() for v in str(value).split(",")]


def match_files(directory, filters):
    """Apply PlatformIO source filters such as "+<*> -<examples/>"."""
    result = set()
    for action, pattern in re.findall(r"([+-])<([^>]+)>", " ".join(filters)):
        found = set()
        for item in glob.glob(os.path.join(glob.escape(str(directory)), pattern), recursive=True):
            if os.path.isdir(item):
                found.update(os.path.join(root, f) for root, _, files in os.walk(item, followlinks=True) for f in files)
            else:
                found.add(item)
        found = {os.path.normpath(f) for f in found if os.path.splitext(f)[1] in SOURCES}
        result = result | found if action == "+" else result - found
    return sorted(result)


def read_properties(path):
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return dict(map(str.strip, line.split("=", 1)) for line in lines if "=" in line and not line.startswith("#"))


def read_library(path, root):
    """Return None if the library is not for ESP8266."""
    manifest_file = path / "library.json"
    properties_file = path / "library.properties"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.exists() else {}
    properties = read_properties(properties_file) if properties_file.exists() else {}
    if manifest:
        platforms = as_list(manifest.get("platforms")) or ["*"]
        fits = "*" in platforms or "espressif8266" in platforms
    else:
        architectures = as_list(properties.get("architectures")) or ["*"]
        fits = "*" in architectures or "esp8266" in architectures
    if not fits:
        return None

    build = manifest.get("build", {})
    has_src = (path / "src").is_dir()
    source_dir = path / build["srcDir"] if "srcDir" in build else path / "src" if has_src else path
    utility = path / "utility" if (path / "utility").is_dir() and not has_src else None
    if "srcFilter" in build:
        filters = as_list(build["srcFilter"])
    elif properties and not has_src:
        filters = [f"+<*{s}>" for s in SOURCES] + ([f"+<utility/*{s}>" for s in SOURCES] if utility else [])
    else:
        filters = ["+<*>", *NO_EXAMPLES]

    includes = []
    if "includeDir" in build:
        includes.append(path / build["includeDir"])
    elif (path / "include").is_dir() and (manifest or has_src):
        includes.append(path / "include")
    includes.append(source_dir)
    if utility and "build" not in manifest:
        includes.append(utility)
    flags = []
    for flag in as_list(build.get("flags")):
        flag = flag.replace("$PROJECT_DIR", root.as_posix())
        if flag.startswith("-I"):
            includes.append(Path(flag[2:]))
        else:
            flags.append(flag)
    return {
        "name": path.name,
        "sources": [Path(f) for f in match_files(source_dir, filters)],
        "includes": [Path(os.path.normpath(i)) for i in includes],
        "flags": flags,
    }


def find_libraries(directories, ignore, root):
    """Return the libraries below the directories, ignore has directory names."""
    libraries = {}
    for directory in directories:
        for path in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
            if not path.is_dir() or path.name.startswith(".") or path.name in ignore:
                continue
            library = read_library(path, root)
            if library is None:
                continue
            if path.name in libraries:
                raise ValueError(f"two libraries have the name {path.name}, add one of them to ignore_libraries")
            libraries[path.name] = library
    return list(libraries.values())
