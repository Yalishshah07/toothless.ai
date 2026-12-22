"""Read-only local file and folder navigator for Windows (stdlib only).

Nothing here writes, moves, deletes or executes files. The only side effect is
opening an existing directory in Explorer.
"""
from __future__ import annotations

import datetime
import fnmatch
import os
import pathlib
import re
from typing import Any

Path = pathlib.Path

BLOCKED_NAMES = (
    ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*",
    "id_ed25519*", "credentials*", "*secret*", ".ssh", ".aws", ".gnupg",
)
BLOCKED_DIR_PARTS = (
    ("windows", "system32"),
    ("appdata", "local", "google", "chrome"),
    ("$recycle.bin",),
)
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv"}
ALIASES = {
    "home": "", "~": "", "desktop": "Desktop", "documents": "Documents",
    "downloads": "Downloads", "pictures": "Pictures", "music": "Music",
    "videos": "Videos",
}
BINARY_SUFFIXES = {
    ".exe", ".dll", ".msi", ".zip", ".7z", ".rar", ".gz", ".pdf", ".docx",
    ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp3",
    ".mp4", ".mkv", ".avi", ".iso", ".bin", ".db", ".sqlite", ".pyc",
}
MAX_SCANNED = 100_000


def _is_remote(path: str) -> bool:
    """UNC and device paths (\\\\server\\share, \\\\?\\C:\\...)."""
    return path.replace("/", "\\").startswith("\\\\")


def _clean_part(part: str) -> str:
    # Windows opens ".env.", ".env " and ".env::$DATA" as ".env".
    if not part.endswith(("\\", "/")):
        part = part.split(":", 1)[0]
    return part.rstrip(" .").lower()


def _matches_blocklist(path: Path) -> bool:
    parts = [_clean_part(p) for p in path.parts]
    if any(fnmatch.fnmatchcase(p, pat) for p in parts for pat in BLOCKED_NAMES):
        return True
    return any(
        tuple(parts[i:i + len(seq)]) == seq
        for seq in BLOCKED_DIR_PARTS
        for i in range(len(parts) - len(seq) + 1)
    )


def _is_blocked(path: Path) -> bool:
    """Check the path as given and after following links and 8.3 short names."""
    if _is_remote(str(path)) or _matches_blocklist(path):
        return True
    try:
        real = path.resolve()
    except (OSError, RuntimeError, ValueError):
        return True
    return _is_remote(str(real)) or _matches_blocklist(real)


def resolve_user_path(raw: str) -> Path:
    """Turn an alias ("desktop", "downloads/x", "~") or path into a Path."""
    text = os.path.expandvars((raw or "").strip().strip("\"'").strip()) or "~"
    head, *rest = re.split(r"[\\/]+", text, maxsplit=1)
    key = head.lower()
    if key in ALIASES:
        home = Path.home()
        base = home
        folder = ALIASES[key]
        if folder:
            base = home / folder
            # A redirected folder can leave a stale copy under home.
            redirected = home / "OneDrive" / folder
            if os.name == "nt" and redirected.is_dir():
                base = redirected
        return base / rest[0] if rest and rest[0] else base
    path = Path(text).expanduser()
    return path if path.is_absolute() else Path.home() / path


def _checked(raw: str) -> tuple[Path, str | None]:
    """Resolve a user path and return (path, error)."""
    try:
        path = resolve_user_path(raw)
        if _is_blocked(path):
            return path, "Access denied: blocked or network path."
        if not path.exists():
            return path, "Path not found."
        return path.resolve(), None
    except (OSError, RuntimeError, ValueError) as exc:
        return Path(), f"Invalid path: {exc}"


def _fail(path: Path | str, error: str) -> dict[str, Any]:
    return {"ok": False, "path": str(path), "error": error}


def _describe(entry: os.DirEntry) -> dict[str, Any]:
    info: dict[str, Any] = {"name": entry.name, "path": entry.path,
                            "type": "dir" if entry.is_dir() else "file"}
    try:
        stat = entry.stat()
        info["size"] = stat.st_size if info["type"] == "file" else None
        info["modified"] = datetime.datetime.fromtimestamp(
            stat.st_mtime).isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        info["size"] = info["modified"] = None
    return info


def _is_link(path: str) -> bool:
    """True for symlinks and junctions, False for OneDrive placeholders."""
    try:
        os.readlink(path)
        return True
    except (OSError, ValueError):
        return False


def _safe_entries(directory: Path | str) -> list[os.DirEntry]:
    with os.scandir(directory) as it:
        entries = [
            e for e in it
            if not _matches_blocklist(Path(e.path))
            and not (_is_link(e.path) and _is_blocked(Path(e.path)))
        ]
    return sorted(entries, key=lambda e: (not e.is_dir(), e.name.lower()))


def list_directory(path: str = "~", max_entries: int = 80) -> dict[str, Any]:
    target, error = _checked(path)
    if error:
        return _fail(target, error)
    if not target.is_dir():
        return _fail(target, "Not a directory.")
    try:
        entries = _safe_entries(target)
        limit = max(0, max_entries)
        return {"ok": True, "path": str(target), "total": len(entries),
                "entries": [_describe(e) for e in entries[:limit]],
                "truncated": len(entries) > limit}
    except OSError as exc:
        return _fail(target, f"Cannot list directory: {exc}")


def search_files(query: str, root: str = "~", max_results: int = 30,
                 max_depth: int = 4) -> dict[str, Any]:
    """Match names by substring, or by glob if the query has * or ?."""
    base, error = _checked(root)
    if error:
        return _fail(base, error)
    if not base.is_dir():
        return _fail(base, "Not a directory.")
    needle = (query or "").strip().lower()
    if not needle:
        return _fail(base, "Empty search query.")
    pattern = needle if any(c in needle for c in "*?") else None

    results: list[dict[str, Any]] = []
    queue: list[tuple[str, int]] = [(str(base), 0)]
    scanned = index = 0
    truncated = False
    while index < len(queue) and not truncated:  # breadth first
        current, depth = queue[index]
        index += 1
        try:
            entries = _safe_entries(current)
        except OSError:
            continue
        for entry in entries:
            scanned += 1
            name = entry.name.lower()
            is_dir = entry.is_dir()
            if is_dir and name in SKIP_DIRS:
                continue
            hit = (fnmatch.fnmatchcase(name, pattern) if pattern
                   else needle in name)
            if hit:
                if len(results) >= max_results:
                    truncated = True
                    break
                results.append(_describe(entry))
            if is_dir and depth < max_depth and not _is_link(entry.path):
                queue.append((entry.path, depth + 1))
        if scanned >= MAX_SCANNED:
            truncated = True
    return {"ok": True, "query": query, "root": str(base),
            "results": results, "truncated": truncated}


def read_text_file(path: str, max_chars: int = 12000) -> dict[str, Any]:
    target, error = _checked(path)
    if error:
        return _fail(target, error)
    if not target.is_file():
        return _fail(target, "Not a regular file.")
    if target.suffix.lower() in BINARY_SUFFIXES:
        return _fail(target, "Refusing to read binary file.")
    limit = max(0, max_chars)
    try:
        size = target.stat().st_size
        with open(target, "rb") as handle:
            data = handle.read(limit * 4 + 4)
    except OSError as exc:
        return _fail(target, f"Cannot read file: {exc}")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
    elif b"\x00" in data:
        return _fail(target, "Refusing to read binary file.")
    else:
        text = data.decode("utf-8-sig", errors="replace")
    return {"ok": True, "path": str(target), "size": size,
            "content": text[:limit],
            "truncated": len(text) > limit or size > len(data)}


def open_in_explorer(path: str) -> dict[str, Any]:
    """Open a directory (or a file's parent directory). Never runs a file."""
    target, error = _checked(path)
    if error:
        return _fail(target, error)
    target_dir = target if target.is_dir() else target.parent
    if not target_dir.is_dir() or _is_blocked(target_dir):
        return _fail(target_dir, "Not an openable directory.")
    if not hasattr(os, "startfile"):
        return _fail(target_dir, "Opening folders is only supported on Windows.")
    try:
        # The trailing separator stops the shell from launching a sibling
        # "<name>.exe" or "<name>.bat" instead of the folder.
        os.startfile(os.path.join(str(target_dir), ""))
    except OSError as exc:
        return _fail(target_dir, f"Cannot open folder: {exc}")
    return {"ok": True, "path": str(target_dir)}


_PREFIX = re.compile(
    r"^(?:(?:hey|hi|ok|okay)[\s,]+)?(?:toothless[\s,:]+)?"
    r"(?:(?:can|could|would) you\s+)?(?:please\s+)?", re.I)
_LIST = re.compile(
    r"^(?:list|show(?: me)?|what(?:'s| is| files are))\s+"
    r"(?:(?:all |the )*(?:files|folders|contents)\s+)?"
    r"(?:(?:in|on|of|inside)\s+)?(?P<loc>.+)$", re.I)
_SEARCH = re.compile(
    r"^(?:find|search for|look for|locate)\s+(?P<query>.+?)\s+"
    r"(?:in|on|inside|under)\s+(?P<loc>.+)$", re.I)
_READ = re.compile(
    r"^(?:read|cat|show(?: me)? the contents of)\s+(?:the )?(?:file )?"
    r"(?P<file>.+?)(?:\s+(?:in|on|from)\s+(?P<loc>(?:my |the )?\w+"
    r"(?: folder| directory)?))?$", re.I)
_OPEN = re.compile(r"^open\s+(?P<loc>.+)$", re.I)


def _location(text: str) -> str | None:
    """Return a path or alias only if the text clearly names one."""
    loc = text.strip().strip("\"'").strip()
    loc = re.sub(r"^(?:my|the)\s+", "", loc, flags=re.I)
    loc = re.sub(r"\s+(?:folder|directory|dir)$", "", loc, flags=re.I)
    if loc.lower() in ALIASES or re.match(r"(?:[a-z]:[\\/]|~|\\\\)", loc, re.I):
        return loc
    head = re.split(r"[\\/]", loc, maxsplit=1)[0].lower()
    return loc if head in ALIASES else None


def _listing(items: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"{'[dir] ' if i['type'] == 'dir' else ''}{i['name']}" for i in items)


def _reply(action: str, data: dict[str, Any], summary: str) -> dict[str, Any]:
    if not data["ok"]:
        summary = f"{data['error']} ({data['path']})"
    return {"action": action, "summary": summary, "data": data}


def parse_file_intent(text: str) -> dict[str, Any] | None:
    """Run the matching safe helper, or return None for ordinary chat."""
    prompt = _PREFIX.sub("", (text or "").strip()).rstrip("?!. ")
    if not prompt or "\n" in prompt:
        return None

    match = _SEARCH.match(prompt)
    if match and (loc := _location(match["loc"])):
        query = re.sub(r"^(?:(?:a|an|the|my)\s+)?(?:files?\s+(?:named|called)\s+)?",
                       "", match["query"].strip(), flags=re.I).strip("\"'")
        data = search_files(query, loc)
        summary = ""
        if data["ok"]:
            found = "\n".join(r["path"] for r in data["results"])
            summary = (f"{len(data['results'])} match(es) for '{query}' in "
                       f"{data['root']}" + (" (truncated)" if data["truncated"] else "")
                       + (f":\n{found}" if found else "."))
        return _reply("search", data, summary)

    match = _READ.match(prompt)
    if match:
        name = match["file"].strip().strip("\"'")
        loc = _location(match["loc"]) if match["loc"] else None
        if loc and not _location(name):
            name = os.path.join(str(resolve_user_path(loc)), name)
        if _location(name):
            data = read_text_file(name)
            summary = ""
            if data["ok"]:
                note = " (truncated)" if data["truncated"] else ""
                summary = f"Contents of {data['path']}{note}:\n{data['content']}"
            return _reply("read", data, summary)

    match = _OPEN.match(prompt)
    if match and (loc := _location(match["loc"])):
        data = open_in_explorer(loc)
        return _reply("open", data, f"Opened {data['path']} in Explorer.")

    match = _LIST.match(prompt)
    if match and (loc := _location(match["loc"])):
        data = list_directory(loc)
        summary = ""
        if data["ok"]:
            shown = len(data["entries"])
            summary = (f"{data['total']} item(s) in {data['path']}"
                       + (f" (showing {shown})" if data["truncated"] else "")
                       + (f":\n{_listing(data['entries'])}" if shown else "."))
        return _reply("list", data, summary)
    return None
