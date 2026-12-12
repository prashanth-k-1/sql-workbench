# sql — a SQL workbench in your Terminal

[![checks](https://github.com/prashanth-k-1/sql-workbench/actions/workflows/checks.yml/badge.svg)](https://github.com/prashanth-k-1/sql-workbench/actions/workflows/checks.yml)

A full MySQL Workbench–style tool that runs in the terminal on macOS and Linux: write and run SQL, browse
and edit data, chart results, explain and speed up queries, and manage the server.
It also works with PostgreSQL, SQLite and SQL Server.

![sql: writing a query, running it, charting the result and explaining it](docs/demo.gif)

## Install (one command)

Open Terminal (macOS) or a terminal (Linux: Ubuntu/Debian, Fedora, Arch; on Windows use WSL) and paste:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/prashanth-k-1/sql-workbench/main/install.sh)"
```

That's all. The installer fetches whatever is missing (on a Mac: Homebrew, Python, MySQL; on Linux:
Python and a MySQL server with apt/dnf/pacman, so it asks for your password), starts MySQL, installs the
app in its own private folder, and adds the `sql` command. Open a new terminal window and type:

```bash
sql
```

Running the installer again is safe; it only adds what's missing and updates the app.

**With Homebrew** (macOS or Linux), if you already have MySQL or use another database:

```bash
brew install prashanth-k-1/tap/sql-workbench
```

(The Homebrew version doesn't build SQL.app or install MySQL; the one-command installer above does both.)

## Its own window: SQL.app

The installer also builds **SQL.app**, sql's own window. Open it from Launchpad or Spotlight (type
“SQL”), or run `sql --app`. You don't need Ghostty, iTerm or Terminal, and inside it you get:

- the hand pointer over buttons, an I-beam over text
- normal Mac shortcuts: ⌘S save, ⌘R run all, ⌘↵ run statement, ⌘A select all, ⌘C/⌘V/⌘X, ⌘Z undo,
  ⌘F find, ⌘D database, ⌘K connections, ⌘⇧P command palette, ⌘/ keyboard shortcuts
- ⌘+ / ⌘− / ⌘0 to make the text bigger or smaller
- full-screen, a remembered window size, and the menu bar listing every command

## What you get

**Writing and running SQL**
- File tree + tabbed editor with SQL colours, autocomplete (tables, columns, keywords) and Format
- ⌥↵ runs the statement at the cursor, ⌥R the whole file, **⤼ Run new** skips statements that already worked
- Results grid you can edit, sort, filter, export (CSV, JSON, SQL INSERTs) and open as a form
- 📈 **Charts**: any result with numbers becomes a bar or line chart, right in the window
- 📌 **Pin a result** so the next run doesn't replace it, then **⇄ Compare** it with a new result: the
  rows only one of them has, and how many match (handy before and after an UPDATE or a query change)
- **Query parameters**: write `WHERE city = :city` and sql asks for the value when you run it, and
  remembers it for next time. Text in quotes, comments and PostgreSQL `::casts` are left alone
- **Auto-save**: files save themselves a second after you stop typing (turn off in ☰ More)
- Snippets: type `sel`, `ins`, `upd`, `join`, `grp`… and press Tab

**Understanding queries and errors**
- 🧭 **What does this query do?** (⇧⌥E): any statement explained step by step in plain English, in the
  order the database really runs it
- 💡 **Plain-English errors**: every error gets a short explanation of what went wrong and where to look
- F1 context help for the keyword under the cursor

![What does this query do?](docs/explain.png)

**Speed**
- ◇ Visual EXPLAIN with a one-line verdict (“full scan of orders — an index on order_date would help”)
- ⏱ Query timeline: compare runs of the same query before and after an index
- Performance reports, server status, slow-query and index advice

**Safety**
- Asks before DELETE/UPDATE without WHERE, DROP and TRUNCATE
- 📸 Snapshots: save a database before a risky change and restore it in one step
- Transactions with Commit / Rollback buttons

**Workbench features**
- ER diagrams (open, edit, export to PNG/PDF/SVG), model files, import from MySQL Workbench `.mwb`
- Connections manager (SSH tunnel, SSL, passwords in the macOS Keychain), users & privileges,
  backup/restore, data import/export, schema compare, migration between engines, replication setup
- 🎲 Fill any table with realistic sample data (valid foreign keys, unique values)
- Five dark themes, session restore, command palette (Ctrl+P), plugins

![Results and the 📈 chart view](docs/chart.png)

## Commands

| Command | What it does |
|---|---|
| `sql` | start (opens `~/sql`) |
| `sql <folder>` / `sql <file.sql>` | open a folder or a file |
| `sql --app` | open sql in its own window (SQL.app) |
| `sql --doctor` | check your setup and say how to fix anything missing |
| `sql --update` | get the newest version |
| `sql --uninstall` | remove the app (your files and data stay) |

## Keyboard

⌥ is the Option key; every ⌥ shortcut also works with Ctrl. Click **⌨ Keys** in the bottom bar for the
full list.

| Keys | Action |
|---|---|
| ⌥↵ / ⌥R | run statement / run file |
| ⌥E / ⌥F | explain / format |
| ⌥N / ⌥S / ⌥W | new file / save / close tab |
| ⌥D / ⌥K | pick database / connections |
| ⇧⌥E | what does this query do? |
| Ctrl+A / Ctrl+X | select all / cut line |
| Ctrl+P | command palette |

## Where things live

- The app: `~/.local/share/sql-workbench`
- Your SQL files: `~/sql`
- Your data (connections, history, settings, snapshots): `~/.config/sql-practice`
  (set `SQL_PRACTICE_HOME` to move it). Passwords are kept in the Keychain
  (macOS) or the system keyring (Linux), never in files.

## Requirements

macOS 12 or newer (Apple silicon or Intel), or a Linux with Python 3.10+ (Ubuntu 22.04+, Debian 12+,
Fedora, Arch). Any terminal works; Ghostty, iTerm2 and WezTerm also show a hand pointer over buttons.
SQL.app is Mac-only. Make the window at least 100 columns wide.

## Development

```bash
tests/run.sh        # runs every test case against a local MySQL (root, no password)
```

GitHub runs the same tests on every push, plus a fresh one-command install on Ubuntu and on macOS.

## Licence

MIT. See [LICENSE](LICENSE).
