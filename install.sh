#!/bin/bash
# One-command installer for sql (terminal SQL workbench) on macOS.
#
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/prashanth-k-1/sql-workbench/main/install.sh)"
#
# It installs everything that's missing: Homebrew, Python, MySQL (and starts it), the app, its
# libraries and the `sql` command. Running it again is safe: it only adds what's missing and updates
# the app. Options (environment variables):
#   SQL_NO_MYSQL=1        don't install MySQL (use SQLite or a remote server)
#   SQL_FROM=/some/folder install from a local copy instead of downloading (for testing)
#   SQL_PREFIX=/folder    where the app goes (default ~/.local/share/sql-workbench)

set -u
REPO_URL="${SQL_REPO:-https://github.com/prashanth-k-1/sql-workbench.git}"
PREFIX="${SQL_PREFIX:-$HOME/.local/share/sql-workbench}"
BIN_DIR="$HOME/.local/bin"
MARK="# added by the sql installer"

B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; D=$'\e[2m'; X=$'\e[0m'
step() { printf "\n${B}▸ %s${X}\n" "$1"; }
ok()   { printf "  ${G}✓${X} %s\n" "$1"; }
note() { printf "  ${Y}!${X} %s\n" "$1"; }
die()  { printf "\n${R}✗ %s${X}\n" "$1"; exit 1; }

printf "${B}Installing sql — a terminal SQL workbench${X}\n"
[ "$(uname -s)" = "Darwin" ] || die "This installer is for macOS."

# ---------- 1. Homebrew ----------
step "Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
if ! command -v brew >/dev/null 2>&1; then
  note "Not found — installing it (it may ask for your Mac password)"
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" </dev/tty \
    || die "Homebrew didn't install. See https://brew.sh"
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
command -v brew >/dev/null 2>&1 || die "Homebrew isn't available."
BREW_PREFIX="$(brew --prefix)"
ok "Homebrew at $BREW_PREFIX"
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 HOMEBREW_NO_ENV_HINTS=1

need_formula() {   # install a Homebrew formula unless it's already there
  if brew list --formula "$1" >/dev/null 2>&1; then ok "$1 already installed"
  else printf "  … installing %s\n" "$1"; brew install -q "$1" >/dev/null || die "brew install $1 failed"; ok "$1 installed"; fi
}

# ---------- 2. Python, git, diagram tool ----------
step "Python and tools"
need_formula python@3.13
need_formula git
need_formula librsvg              # PNG/PDF export of ER diagrams
PYTHON="$BREW_PREFIX/opt/python@3.13/bin/python3.13"
[ -x "$PYTHON" ] || PYTHON="$(command -v python3.13 || command -v python3)"
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Python 3.10+ is needed ($PYTHON is too old)."
ok "Python: $("$PYTHON" --version)"

# ---------- 3. MySQL ----------
if [ "${SQL_NO_MYSQL:-0}" = "1" ]; then
  step "MySQL (skipped)"
  note "Skipped. sql still works with SQLite, PostgreSQL, SQL Server or a remote MySQL."
  need_formula mysql-client
else
  step "MySQL"
  if brew list --formula 2>/dev/null | grep -qE '^(mysql|mysql@[0-9.]+|mariadb)$'; then
    ok "a MySQL server is already installed"
  else
    need_formula mysql
  fi
  mysql_up() { "$PYTHON" - <<'PY' 2>/dev/null
import socket, sys
s = socket.socket(); s.settimeout(1)
sys.exit(0 if s.connect_ex(("127.0.0.1", 3306)) == 0 else 1)
PY
  }
  if mysql_up; then ok "MySQL is running"
  else
    svc="$(brew list --formula | grep -E '^(mysql|mysql@[0-9.]+|mariadb)$' | head -1)"
    printf "  … starting %s\n" "${svc:-mysql}"
    brew services start "${svc:-mysql}" >/dev/null 2>&1
    for _ in $(seq 1 30); do mysql_up && break; sleep 1; done
    if mysql_up; then ok "MySQL started (it will also start when your Mac starts)"
    else note "MySQL didn't start yet. Later: brew services start mysql   (sql --doctor checks)"; fi
  fi
fi

# ---------- 4. The app ----------
step "The sql app"
mkdir -p "$(dirname "$PREFIX")"
if [ -n "${SQL_FROM:-}" ]; then
  rm -rf "$PREFIX.new" && mkdir -p "$PREFIX.new"
  (cd "$SQL_FROM" && tar --exclude venv --exclude .git --exclude __pycache__ --exclude .build --exclude build -cf - .) | (cd "$PREFIX.new" && tar -xf -)
  [ -d "$PREFIX/venv" ] && mv "$PREFIX/venv" "$PREFIX.new/venv"
  rm -rf "$PREFIX" && mv "$PREFIX.new" "$PREFIX"
  ok "copied from $SQL_FROM"
elif [ -d "$PREFIX/.git" ]; then
  git -C "$PREFIX" pull -q --ff-only && ok "updated to the newest version" || note "couldn't update; keeping the current copy"
else
  rm -rf "$PREFIX"
  git clone -q --depth 1 "$REPO_URL" "$PREFIX" || die "Couldn't download the app from $REPO_URL"
  ok "downloaded"
fi
ok "version $(cat "$PREFIX/VERSION" 2>/dev/null)"

# ---------- 5. Libraries ----------
step "Python libraries (a private environment, nothing system-wide)"
if [ ! -x "$PREFIX/venv/bin/python" ]; then
  "$PYTHON" -m venv "$PREFIX/venv" || die "Couldn't make the Python environment"
fi
"$PREFIX/venv/bin/python" -m pip install -q --upgrade pip >/dev/null 2>&1
printf "  … installing (first time takes a minute)\n"
"$PREFIX/venv/bin/python" -m pip install -q --upgrade -r "$PREFIX/requirements.txt" 2>&1 | grep -v "^\s*$" | tail -3
"$PREFIX/venv/bin/python" -c "import textual, pymysql" 2>/dev/null || die "The libraries didn't install (see above)."
ok "textual, MySQL, PostgreSQL, SQL Server and SQLite drivers"

# ---------- 6. The sql command ----------
step "The sql command"
mkdir -p "$BIN_DIR"
chmod +x "$PREFIX/bin/sql"
ln -sf "$PREFIX/bin/sql" "$BIN_DIR/sql"
ok "$BIN_DIR/sql"
for rc in "$HOME/.zshrc" "$HOME/.bash_profile"; do
  [ "$rc" = "$HOME/.bash_profile" ] && [ ! -f "$rc" ] && continue
  touch "$rc"
  if ! grep -q "$MARK" "$rc"; then
    printf '\nexport PATH="$HOME/.local/bin:$PATH"  %s\n' "$MARK" >> "$rc"
  fi
  if grep -qE '^(sql\(\)|alias sql=|function sql)' "$rc"; then
    note "$rc has its own sql shortcut, which wins over this one — remove that line to use the new app"
  fi
done
ok "added ~/.local/bin to your PATH"

# ---------- 7. SQL.app: sql's own window ----------
step "SQL.app (sql's own window — no other terminal needed)"
if ! command -v swift >/dev/null 2>&1; then
  note "Apple's Command Line Tools are needed to build it — installing (a window may pop up; click Install)"
  xcode-select --install >/dev/null 2>&1 || true
  for _ in $(seq 1 120); do command -v swift >/dev/null 2>&1 && break; sleep 5; done
fi
if command -v swift >/dev/null 2>&1; then
  printf "  … building (first time takes a couple of minutes)\n"
  mkdir -p "$HOME/Applications"
  if "$PREFIX/mac/build-app.sh" "$HOME/Applications" >/dev/null 2>&1; then
    ok "~/Applications/SQL.app — find it in Launchpad or Spotlight (type SQL)"
  else
    note "SQL.app didn't build; sql still works in any terminal. (sql --doctor shows details)"
  fi
else
  note "skipped (no Command Line Tools); sql works in any terminal"
fi

# ---------- 8. First-run setup ----------
step "First-run setup"
mkdir -p "$HOME/sql"
if [ ! -f "$HOME/sql/welcome.sql" ]; then
  cat > "$HOME/sql/welcome.sql" <<'SQL'
-- 👋 Welcome to sql!
-- ⌥↵ runs the statement under the cursor · ⌥R runs the whole file · ⌥P opens practice exercises
-- Type sel and press Tab for a SELECT template. ⌨ Keys (bottom bar) lists every shortcut.

CREATE DATABASE IF NOT EXISTS playground;
USE playground;

CREATE TABLE IF NOT EXISTS students (
    id   INT PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(50) NOT NULL,
    age  INT
);

-- Now try: add a few students with INSERT, then read them back with SELECT.
SQL
fi
ok "your SQL files live in ~/sql (welcome.sql is a starting point)"
"$PREFIX/venv/bin/python" "$PREFIX/app/doctor.py" | sed -n '/Tools/,$p' | head -20

printf "\n${G}${B}✓ sql is installed.${X}\n\n"
printf "  Open ${B}SQL${X} from Launchpad/Spotlight (its own window), or in a ${B}new${X} Terminal window (or run: ${B}export PATH=\"\$HOME/.local/bin:\$PATH\"${X}) and type:\n\n"
printf "      ${B}sql${X}\n\n"
printf "  ${D}sql --doctor  checks your setup · sql --update  gets new versions · sql --uninstall  removes it${X}\n\n"
