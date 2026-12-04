import codecs
import json
from pathlib import Path
import re


COPYRIGHT_SECTION = "[/Script/EngineSettings.GeneralProjectSettings]"
COPYRIGHT_KEY = "CopyrightNotice"


def decode_ini(content: bytes) -> tuple[str, str, bytes]:
    for bom, encoding in (
        (codecs.BOM_UTF8, "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if content.startswith(bom):
            return content[len(bom):].decode(encoding), encoding, bom
    return content.decode("utf-8"), "utf-8", b""


def copyright_location(lines: list[str]) -> tuple[int | None, int | None]:
    section = None
    entry = None
    in_section = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_section = stripped.casefold() == COPYRIGHT_SECTION.casefold()
            if in_section:
                section = index
        elif in_section:
            key, separator, _ = stripped.partition("=")
            if separator and key.rstrip().casefold() == COPYRIGHT_KEY.casefold():
                entry = index
    return section, entry


def read_copyright(project_root: Path) -> str:
    config = project_root / "Config/DefaultGame.ini"
    try:
        contents, _, _ = decode_ini(config.read_bytes())
    except FileNotFoundError:
        return ""
    lines = contents.splitlines(keepends=True)
    _, entry = copyright_location(lines)
    if entry is None:
        return ""
    value = lines[entry].partition("=")[2].strip()
    if value.startswith('"'):
        # Unreal also escapes apostrophes in quoted INI values.
        value = re.sub(r"\\.", lambda match: "'" if match[0] == r"\'" else match[0], value)
        value, _ = json.JSONDecoder().raw_decode(value)
    return value


def update_copyright(content: bytes, notice: str) -> bytes:
    contents, encoding, bom = decode_ini(content)
    newline = "\r\n" if "\r\n" in contents or not contents else "\n"
    lines = contents.splitlines(keepends=True)
    section, entry = copyright_location(lines)
    value = f"{COPYRIGHT_KEY}={json.dumps(notice, ensure_ascii=False)}"
    if entry is not None:
        original = lines[entry]
        ending = original[len(original.rstrip("\r\n")):]
        lines[entry] = value + ending
    elif section is not None:
        if not lines[section].endswith(("\r", "\n")):
            lines[section] += newline
        lines.insert(section + 1, value + newline)
    else:
        if contents:
            lines.append(newline if contents.endswith(("\r", "\n")) else newline * 2)
        lines.extend((COPYRIGHT_SECTION + newline, value + newline))
    return bom + "".join(lines).encode(encoding)


def copyright_header(notice: str, marker: str) -> str:
    # Existing project settings may contain multiline text.
    lines = notice.splitlines()
    return "".join(f"{marker} {line}\n" for line in lines) + "\n" if lines else ""
