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
