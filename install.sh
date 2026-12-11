#!/bin/bash
# One-command installer for sql (terminal SQL workbench) on macOS and Linux.
#
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/prashanth-k-1/sql-workbench/main/install.sh)"
#
# It installs everything that's missing: Python, MySQL (and starts it), the app, its libraries and the
# `sql` command — with Homebrew on a Mac, with apt/dnf/pacman on Linux (it may ask for your password). Running it again is safe: it only adds what's missing and updates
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
OS="$(uname -s)"
[ "$OS" = "Darwin" ] || [ "$OS" = "Linux" ] || die "This installer is for macOS and Linux (on Windows, use WSL)."

mysql_up() {   # is something listening on MySQL's port?
  (exec 3<>/dev/tcp/127.0.0.1/3306) 2>/dev/null
}

if [ "$OS" = "Linux" ]; then
# ================= Linux =================
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
if command -v apt-get >/dev/null 2>&1; then PM=apt
elif command -v dnf >/dev/null 2>&1; then PM=dnf
elif command -v pacman >/dev/null 2>&1; then PM=pacman
else die "No apt, dnf or pacman found. Install python3 (3.10+), python3-venv, git and a MySQL server, then run this again."; fi
pkgs() {
  case $PM in
    apt)    $SUDO apt-get update -qq >/dev/null && $SUDO DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@" >/dev/null ;;
    dnf)    $SUDO dnf install -y -q "$@" >/dev/null ;;
    pacman) $SUDO pacman -Sy --noconfirm --needed "$@" >/dev/null ;;
  esac
}
step "Python and tools"
case $PM in
  apt)    pkgs python3 python3-venv python3-pip git librsvg2-bin curl || die "Couldn't install the basic tools" ;;
  dnf)    pkgs python3 python3-pip git librsvg2-tools curl || die "Couldn't install the basic tools" ;;
  pacman) pkgs python python-pip git librsvg curl || die "Couldn't install the basic tools" ;;
esac
PYTHON="$(command -v python3.13 || command -v python3.12 || command -v python3)"
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Python 3.10+ is needed ($PYTHON is too old)."
ok "Python: $("$PYTHON" --version)"
if [ "${SQL_NO_MYSQL:-0}" = "1" ]; then
  step "MySQL (skipped)"
  note "Skipped. sql still works with SQLite, PostgreSQL, SQL Server or a remote MySQL."
else
  step "MySQL"
  if command -v mysqld >/dev/null 2>&1 || command -v mariadbd >/dev/null 2>&1; then ok "a MySQL server is already installed"
  else
    printf "  … installing the MySQL server\n"
    case $PM in
      apt)    pkgs default-mysql-server default-mysql-client || pkgs mariadb-server mariadb-client ;;
      dnf)    pkgs mysql-server || pkgs mariadb-server ;;
      pacman) pkgs mariadb && $SUDO mariadb-install-db --user=mysql --basedir=/usr --datadir=/var/lib/mysql >/dev/null 2>&1 ;;
    esac || die "Couldn't install a MySQL server"
    ok "installed"
  fi
  if ! mysql_up; then
    for svc in mysql mysqld mariadb; do $SUDO systemctl enable --now "$svc" >/dev/null 2>&1 && break; done
    for _ in $(seq 1 30); do mysql_up && break; sleep 1; done
  fi
  if mysql_up; then ok "MySQL is running"; else note "MySQL didn't start yet: sudo systemctl start mysql"; fi
  # Linux MySQL lets root in only through sudo, so sql gets its own local account named after you
  # (no password, reachable only from this computer).
  me="$(id -un)"
  if mysql_up && ! mysql -h 127.0.0.1 -u "$me" -e "SELECT 1" >/dev/null 2>&1; then
    $SUDO mysql -e "CREATE USER IF NOT EXISTS '$me'@'localhost' IDENTIFIED BY ''; \
      CREATE USER IF NOT EXISTS '$me'@'127.0.0.1' IDENTIFIED BY ''; \
      GRANT ALL PRIVILEGES ON *.* TO '$me'@'localhost' WITH GRANT OPTION; \
      GRANT ALL PRIVILEGES ON *.* TO '$me'@'127.0.0.1' WITH GRANT OPTION; FLUSH PRIVILEGES;" >/dev/null 2>&1 \
      && ok "MySQL account '$me' (local only, no password) for sql" \
      || note "Couldn't make a MySQL account for you; set the user in sql's Connections (⌥K)"
  else
    ok "MySQL account '$me' works"
  fi
fi
else
# ================= macOS =================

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
fi   # macOS / Linux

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
for rc in "$HOME/.zshrc" "$HOME/.bash_profile" "$HOME/.bashrc"; do
  [ "$rc" != "$HOME/.zshrc" ] && [ ! -f "$rc" ] && continue
  [ "$OS" = "Linux" ] && [ "$rc" = "$HOME/.zshrc" ] && [ ! -f "$rc" ] && continue
  touch "$rc"
  if ! grep -q "$MARK" "$rc"; then
    printf '\nexport PATH="$HOME/.local/bin:$PATH"  %s\n' "$MARK" >> "$rc"
  fi
  if grep -qE '^(sql\(\)|alias sql=|function sql)' "$rc"; then
    note "$rc has its own sql shortcut, which wins over this one — remove that line to use the new app"
  fi
done
ok "added ~/.local/bin to your PATH"

# ---------- 7. SQL.app: sql's own window (Mac only) ----------
if [ "$OS" = "Darwin" ]; then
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
[ "$OS" = "Darwin" ] && printf "  Open ${B}SQL${X} from Launchpad/Spotlight (its own window), or in a ${B}new${X} Terminal window (or run: ${B}export PATH=\"\$HOME/.local/bin:\$PATH\"${X}) and type:\n\n"
[ "$OS" = "Linux" ] && printf "  Open a ${B}new${X} terminal (or run: ${B}export PATH=\"\$HOME/.local/bin:\$PATH\"${X}) and type:\n\n"
printf "      ${B}sql${X}\n\n"
printf "  ${D}sql --doctor  checks your setup · sql --update  gets new versions · sql --uninstall  removes it${X}\n\n"
