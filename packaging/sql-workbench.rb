# Homebrew formula for sql. The published copy lives in github.com/prashanth-k-1/homebrew-tap
# (Formula/sql-workbench.rb); release.sh there fills in url and sha256 for each version.
class SqlWorkbench < Formula
  desc "SQL workbench in the terminal: editor, results, ER diagrams, a SQL course and practice"
  homepage "https://github.com/prashanth-k-1/sql-workbench"
  url "https://github.com/prashanth-k-1/sql-workbench/archive/refs/tags/v@VERSION@.tar.gz"
  sha256 "@SHA256@"
  license "MIT"

  depends_on "python@3.13"
  depends_on "librsvg"
  depends_on "mysql-client"

  def install
    libexec.install Dir["*"]
    chmod 0755, libexec/"bin/sql"
    # The Python libraries live in var/, outside the keg: Homebrew rewrites the libraries inside a keg
    # after install, and some wheels' libraries (psycopg's) can't be rewritten.
    (libexec/"venv").make_symlink var/"sql-workbench/venv"
    bin.install_symlink libexec/"bin/sql"
  end

  def post_install
    venv = var/"sql-workbench/venv"
    rm_r venv if venv.exist?
    venv.dirname.mkpath
    system Formula["python@3.13"].opt_bin/"python3.13", "-m", "venv", venv
    system venv/"bin/python", "-m", "pip", "install", "--no-cache-dir", "-q", "-r", libexec/"requirements.txt"
  end

  def caveats
    <<~EOS
      Start it with:  sql
      It works with MySQL, PostgreSQL, SQL Server and SQLite. The practice course runs on a built-in
      SQLite lab if there's no MySQL server. For a local MySQL server:
        brew install mysql && brew services start mysql
      Its Python libraries are in #{var}/sql-workbench (remove that folder after brew uninstall).
      SQL.app (sql's own Mac window) comes with the one-command installer instead:
        https://github.com/prashanth-k-1/sql-workbench#install-one-command
    EOS
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/sql --version")
    system libexec/"venv/bin/python", "-c", "import textual, pymysql, sqlglot"
  end
end
