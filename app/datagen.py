"""Fill a table with realistic sample rows (names, cities, emails, dates, prices…).

Columns are recognised by name first (name, email, city, phone, price, age…), then by type. Primary/unique
keys get unique values, AUTO_INCREMENT columns are left to MySQL, and foreign keys pick ids that exist in
the parent table — so the rows always pass the table's rules."""

from __future__ import annotations

import datetime as dt
import random
import re

import db

FIRST = ("Aarav Aditi Akash Ananya Arjun Asha Bhavya Chetan Deepa Divya Farhan Gautam Isha Ishaan Kavya Kiran "
         "Lakshmi Manoj Meera Mohan Nandini Neha Nikhil Pooja Pranav Priya Rahul Ravi Rohan Sameer Sana Sanjay "
         "Shreya Sneha Suresh Tanvi Uday Varun Vikram Zara Abdul Fatima John Maria David Sara").split()
LAST = ("Sharma Reddy Rao Iyer Nair Patel Gupta Khan Singh Das Mehta Joshi Kumar Verma Pillai Menon Shah Bose "
        "Chopra Kapoor Naidu Varma Thomas Fernandes").split()
CITIES = ("Hyderabad Bengaluru Chennai Mumbai Pune Delhi Kolkata Ahmedabad Jaipur Kochi Vizag Mysuru Nagpur "
          "Indore Lucknow").split()
COUNTRIES = ["India", "India", "India", "USA", "UK", "Singapore", "UAE", "Germany"]
WORDS = ("alpha bright cloud data eagle fresh green happy island jungle kite lemon magic noble ocean pixel "
         "quick river smart tiger urban vivid wave yellow zen").split()
PRODUCTS = ("Notebook Pen Backpack Bottle Lamp Mug Chair Desk Phone Charger Cable Speaker Watch Shoes Shirt "
            "Book Puzzle Ball Bat Kettle").split()
CATEGORIES = "Books Electronics Home Kitchen Toys Sports Fashion Stationery".split()
DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "mail.com"]
STATUSES = ["new", "paid", "shipped", "delivered", "cancelled"]


def columns(database: str, table: str) -> list[dict]:
    _, rows = db.query(
        "SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, EXTRA, COLUMN_KEY, CHARACTER_MAXIMUM_LENGTH, "
        "NUMERIC_PRECISION, NUMERIC_SCALE, GENERATION_EXPRESSION FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION", (database, table))
    _, fks = db.query(
        "SELECT COLUMN_NAME, REFERENCED_TABLE_SCHEMA, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME "
        "FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
        "AND REFERENCED_TABLE_NAME IS NOT NULL", (database, table))
    _, uniq = db.query(
        "SELECT COLUMN_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
        "AND NON_UNIQUE=0", (database, table))
    fk = {r[0]: (r[1], r[2], r[3]) for r in fks}
    unique = {r[0] for r in uniq}
    out = []
    for name, dtype, ctype, nullable, extra, key, maxlen, prec, scale, gen in rows:
        if "auto_increment" in (extra or "") or "GENERATED" in (extra or "").upper() or gen:
            continue
        out.append(dict(name=name, type=dtype.lower(), ctype=ctype.lower(), nullable=nullable == "YES",
                        maxlen=maxlen, prec=prec, scale=scale, fk=fk.get(name), unique=name in unique,
                        pk=key == "PRI"))
    return out


class Gen:
    def __init__(self, database: str, table: str, seed: int | None = None) -> None:
        self.database, self.table = database, table
        self.rnd = random.Random(seed)
        self.cols = columns(database, table)
        self.parents: dict[str, list] = {}
        self.used: dict[str, set] = {}
        self.next_int: dict[str, int] = {}

    def prepare(self) -> None:
        for c in self.cols:
            if c["fk"]:
                sch, t, col = c["fk"]
                _, rows = db.query(f"SELECT DISTINCT {db.q(col)} FROM {db.q(sch)}.{db.q(t)} LIMIT 5000")
                if not rows and not c["nullable"]:
                    raise ValueError(f"{c['name']} must point at a row of {t}, but {t} is empty. "
                                     f"Fill {t} first.")
                self.parents[c["name"]] = [r[0] for r in rows]
            if c["unique"]:
                _, rows = db.query(f"SELECT {db.q(c['name'])} FROM {db.q(self.database)}.{db.q(self.table)}")
                self.used[c["name"]] = {r[0] for r in rows}
                if c["type"] in ("int", "bigint", "smallint", "mediumint", "tinyint"):
                    nums = [v for v in self.used[c["name"]] if isinstance(v, int)]
                    self.next_int[c["name"]] = (max(nums) if nums else 0) + 1

    # ---- one value ----
    def value(self, c: dict, row: dict):
        r = self.rnd
        n, t = c["name"].lower(), c["type"]
        if c["fk"]:
            pool = self.parents.get(c["name"]) or [None]
            return r.choice(pool)
        if c["unique"] and t in ("int", "bigint", "smallint", "mediumint", "tinyint"):
            v = self.next_int[c["name"]]
            self.next_int[c["name"]] += 1
            return v
        if c["nullable"] and r.random() < 0.04 and not c["unique"]:
            return None
        if t in ("enum", "set"):
            opts = re.findall(r"'((?:[^']|'')*)'", c["ctype"])
            return r.choice(opts) if opts else None
        v = self.by_name(n, t, c, row)
        if v is None:
            v = self.by_type(t, c)
        if isinstance(v, str) and c["maxlen"]:
            v = v[: int(c["maxlen"])]
        if c["unique"] and v is not None:
            base, k = v, 1
            while v in self.used.setdefault(c["name"], set()):
                k += 1
                v = f"{base}{k}" if isinstance(base, str) else base + k
                if isinstance(v, str) and c["maxlen"]:
                    v = v[-int(c["maxlen"]):]
            self.used[c["name"]].add(v)
        return v

    def by_name(self, n: str, t: str, c: dict, row: dict):
        r = self.rnd
        texty = t in ("varchar", "char", "text", "tinytext", "mediumtext", "longtext")
        if texty:
            if n in ("first_name", "firstname", "fname"):
                return r.choice(FIRST)
            if n in ("last_name", "lastname", "surname", "lname"):
                return r.choice(LAST)
            if "email" in n or n == "mail":
                who = row.get("_first") or r.choice(FIRST)
                return f"{who.lower()}.{r.choice(LAST).lower()}{r.randint(1, 999)}@{r.choice(DOMAINS)}"
            if "phone" in n or "mobile" in n:
                return f"9{r.randint(100000000, 999999999)}"
            if "city" in n:
                return r.choice(CITIES)
            if "country" in n:
                return r.choice(COUNTRIES)
            if "address" in n or "street" in n:
                return f"{r.randint(1, 999)}, {r.choice(WORDS).title()} Street, {r.choice(CITIES)}"
            if "zip" in n or "pin" in n or "postal" in n:
                return str(r.randint(500001, 600099))
            if n in ("password", "pass", "pwd", "password_hash"):
                return "".join(r.choice("abcdef0123456789") for _ in range(16))
            if "user" in n:
                return f"{r.choice(FIRST).lower()}{r.randint(1, 9999)}"
            if "category" in n or n == "type":
                return r.choice(CATEGORIES)
            if "status" in n:
                return r.choice(STATUSES)
            if "product" in n or n in ("item", "title"):
                return f"{r.choice(WORDS).title()} {r.choice(PRODUCTS)}"
            if "name" in n:
                first = r.choice(FIRST)
                row["_first"] = first
                return f"{first} {r.choice(LAST)}" if (c["maxlen"] or 50) >= 16 else first
            if "url" in n or "website" in n:
                return f"https://{r.choice(WORDS)}{r.randint(1, 99)}.example.com"
            if "color" in n or "colour" in n:
                return r.choice(["red", "blue", "green", "black", "white", "yellow"])
            if "gender" in n:
                return r.choice(["F", "M"])
            if "desc" in n or "note" in n or "comment" in n or "bio" in n:
                return " ".join(r.choice(WORDS) for _ in range(r.randint(4, 9))).capitalize() + "."
            if "code" in n or "sku" in n:
                return f"{r.choice('ABCDEFGH')}{r.choice('ABCDEFGH')}-{r.randint(1000, 9999)}"
        num = t in ("int", "bigint", "smallint", "mediumint", "tinyint", "decimal", "float", "double")
        if num:
            if "age" == n or n.endswith("_age"):
                return r.randint(18, 70)
            if any(k in n for k in ("price", "amount", "cost", "salary", "total", "fee", "balance")):
                v = round(r.uniform(50, 5000) if "salary" not in n else r.uniform(20000, 150000), 2)
                return v if t in ("decimal", "float", "double") else int(v)
            if any(k in n for k in ("qty", "quantity", "count", "stock")):
                return r.randint(1, 20)
            if "rating" in n or "score" in n:
                return r.randint(1, 5)
            if "year" in n:
                return r.randint(1990, 2026)
        if t in ("date", "datetime", "timestamp"):
            if "birth" in n or "dob" in n:
                d = dt.date(1960, 1, 1) + dt.timedelta(days=r.randint(0, 16000))
            else:
                d = dt.date(2024, 1, 1) + dt.timedelta(days=r.randint(0, 900))
            if t == "date":
                return d
            return dt.datetime(d.year, d.month, d.day, r.randint(8, 21), r.randint(0, 59), r.randint(0, 59))
        return None

    def by_type(self, t: str, c: dict):
        r = self.rnd
        if t == "tinyint":
            return r.randint(0, 1) if "(1)" in c["ctype"] else r.randint(0, 100)
        if t in ("int", "bigint", "smallint", "mediumint"):
            return r.randint(1, 1000)
        if t in ("decimal", "float", "double"):
            scale = c["scale"] or 2
            top = 10 ** max(1, min(6, (c["prec"] or 8) - scale)) - 1
            return round(r.uniform(0, top), scale)
        if t in ("bit", "bool", "boolean"):
            return r.randint(0, 1)
        if t == "year":
            return r.randint(1990, 2026)
        if t == "time":
            return f"{r.randint(0, 23):02d}:{r.randint(0, 59):02d}:00"
        if t == "json":
            return '{"source": "%s", "score": %d}' % (r.choice(WORDS), r.randint(1, 100))
        if t in ("blob", "binary", "varbinary", "longblob", "mediumblob", "tinyblob"):
            return bytes(r.randint(0, 255) for _ in range(8))
        if t in ("varchar", "char", "text", "tinytext", "mediumtext", "longtext"):
            return " ".join(r.choice(WORDS) for _ in range(r.randint(1, 3)))
        return None

    def rows(self, n: int) -> list[tuple]:
        out = []
        for _ in range(n):
            row: dict = {}
            out.append(tuple(self.value(c, row) for c in self.cols))
        return out


def fill(database: str, table: str, n: int, seed: int | None = None) -> int:
    g = Gen(database, table, seed)
    if not g.cols:
        raise ValueError("Every column is filled by MySQL itself (AUTO_INCREMENT / generated) — nothing to fill.")
    g.prepare()
    names = ", ".join(db.q(c["name"]) for c in g.cols)
    marks = ", ".join(["%s"] * len(g.cols))
    sql = f"INSERT INTO {db.q(database)}.{db.q(table)} ({names}) VALUES ({marks})"
    done = 0
    with db.conn(database) as c, c.cursor() as cur:
        while done < n:
            batch = g.rows(min(500, n - done))
            cur.executemany(sql, batch)
            done += len(batch)
        c.commit()
    return done


def ask(app, database: str, table: str) -> None:
    from workbench import FormScreen

    def got(vals) -> None:
        if not vals:
            return
        try:
            n = max(1, min(200000, int(vals["n"])))
        except ValueError:
            app.notify("Type a number of rows", severity="error")
            return

        def work() -> None:
            try:
                k = fill(database, table, n)
            except Exception as e:
                msg = e.args[1] if len(getattr(e, "args", ())) > 1 else str(e)
                app.call_from_thread(app.notify, f"✗ {table}: {msg}", severity="error", timeout=12)
                return
            app.call_from_thread(app.notify, f"✓ Added {k} sample row(s) to {table}")
            app.call_from_thread(app.refresh_db_tree)
        app.notify(f"⏳ Filling {table}…", timeout=2)
        app.run_worker(work, thread=True, group="datagen")
    app.push_screen(FormScreen(f"Fill {database}.{table} with sample data",
                               [("n", "How many rows", "100", "100")],
                               "Realistic names, cities, emails, dates and prices. Keys stay unique and foreign "
                               "keys point at existing rows. Tip: fill parent tables first.", "Fill"), got)
