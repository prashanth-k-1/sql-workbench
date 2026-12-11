"""Where sql keeps your own data (connections, history, settings, snapshots, snippets, plugins).

The app code can live anywhere (an install folder or a git checkout); your data always stays in
~/.config/sql-practice, or in the folder named by the SQL_PRACTICE_HOME environment variable.
"""
import os
from pathlib import Path

DATA = Path(os.environ.get("SQL_PRACTICE_HOME") or os.path.expanduser("~/.config/sql-practice"))
DATA.mkdir(parents=True, exist_ok=True)
CODE = Path(__file__).resolve().parent

# Homebrew lives in /opt/homebrew on Apple-silicon Macs and /usr/local on Intel Macs.
BREW = Path(os.environ.get("HOMEBREW_PREFIX") or ("/opt/homebrew" if Path("/opt/homebrew").exists() else "/usr/local"))


def tool(name: str) -> str:
    """Full path of a command-line tool (mysql, mysqldump…): PATH first, then Homebrew's folders."""
    import shutil
    found = shutil.which(name)
    if found:
        return found
    for d in [BREW / "bin", *sorted((BREW / "opt").glob("mysql*/bin")), *sorted((BREW / "opt").glob("libpq*/bin"))]:
        if (d / name).exists():
            return str(d / name)
    return name


# ---------------- shortcut labels ----------------
# Inside SQL.app (sql's own Mac window) the ⌘ keys are wired to the same commands as the ⌥ keys,
# so every label shows the ⌘ version there. In Terminal / Ghostty / iTerm the ⌥ labels stay.
IN_SQL_APP = os.environ.get("TERM_PROGRAM") == "SQLApp"
_MAC = {"⇧⌥R": "⌘⇧R", "⇧⌥E": "⌘⇧E", "⌥F": "⌘⌥F", "⌥H": "⌘Y", "Ctrl+P": "⌘⇧P", "^P": "⌘⇧P"}


def keys(text):
    """'Run all ⌥R' → 'Run all ⌘R' inside SQL.app; unchanged anywhere else. Works on str or rich Text."""
    if not IN_SQL_APP or text is None:
        return text
    import re
    pat = re.compile(r"⇧⌥R|⇧⌥E|Ctrl\+P|\^P|⌥(?:↵|↑|↓|\]|\[|[RSONWGEFHPDKJTLQI])|Option\+([RS])")

    def sub(m):
        s = m.group(0)
        if m.group(1):
            return "⌘" + m.group(1)
        return _MAC.get(s) or "⌘" + s[1:]
    if isinstance(text, str):
        return pat.sub(sub, text)
    try:                                   # rich Text: rewrite each span-free piece in place
        from rich.text import Text
        if isinstance(text, Text):
            out = text.copy()
            for m in reversed(list(pat.finditer(out.plain))):
                new = sub(m)
                out = out[:m.start()] + Text(new, style=_style_at(text, m.start())) + out[m.end():]
            return out
    except Exception:
        pass
    return text


def _style_at(text, offset):
    style = text.style
    for span in text.spans:
        if span.start <= offset < span.end:
            style = span.style
    return style
