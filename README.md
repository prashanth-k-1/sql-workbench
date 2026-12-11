# sql — a SQL workbench in your Terminal

A full MySQL Workbench–style tool that runs in the macOS Terminal, built for learning and for daily work.
It also works with PostgreSQL, SQLite and SQL Server.

## Install (one command)

Open Terminal and paste:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/prashanth-k-1/sql-workbench/main/install.sh)"
```

That's all. The installer fetches whatever is missing (Homebrew, Python, MySQL), starts MySQL, installs
the app in its own private folder, and adds the `sql` command. Open a new Terminal window and type:

```bash
sql
```

Running the installer again is safe; it only adds what's missing and updates the app.

## Its own window: SQL.app

The installer also builds **SQL.app**, sql's own window. Open it from Launchpad or Spotlight (type
“SQL”), or run `sql --app`. You don't need Ghostty, iTerm or Terminal, and inside it you get:

- the hand pointer over buttons, an I-beam over text
- normal Mac shortcuts: ⌘S save, ⌘R run all, ⌘↵ run statement, ⌘A select all, ⌘C/⌘V/⌘X, ⌘Z undo,
  ⌘F find, ⌘P practice, ⌘D database, ⌘K connections, ⌘⇧P command palette, ⌘/ keyboard shortcuts
- ⌘+ / ⌘− / ⌘0 to make the text bigger or smaller
- full-screen, a remembered window size, and the menu bar listing every command

## What you get

**Writing and running SQL**
- File tree + tabbed editor with SQL colours, autocomplete (tables, columns, keywords) and Format
- ⌥↵ runs the statement at the cursor, ⌥R the whole file, **⤼ Run new** skips statements that already worked
- Results grid you can edit, sort, filter, export (CSV, JSON, SQL INSERTs) and open as a form
- Snippets: type `sel`, `ins`, `upd`, `join`, `grp`… and press Tab

**Learning**
- 💡 **Error coach**: every error gets a plain-English explanation and a next step (never the answer)
- 🎓 **Practice mode** (⌥P): 24 exercises on a shop database, checked automatically with hints in words.
  Works on MySQL, or on a built-in SQLite lab with no server at all
- F1 context help for the keyword under the cursor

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
| ⌥P, F2 | practice, check answer |
| Ctrl+A / Ctrl+X | select all / cut line |
| Ctrl+P | command palette |

## Where things live

- The app: `~/.local/share/sql-workbench`
- Your SQL files: `~/sql`
- Your data (connections, history, settings, snapshots): `~/.config/sql-practice`
  (set `SQL_PRACTICE_HOME` to move it). Passwords are kept in the macOS Keychain, never in files.

## Requirements

macOS 12 or newer (Apple silicon or Intel). Any terminal works; Ghostty, iTerm2 and WezTerm also show
a hand pointer over buttons. Make the window at least 100 columns wide.

## Licence

MIT. See [LICENSE](LICENSE).
