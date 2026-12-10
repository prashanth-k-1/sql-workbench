"""Account limits / password expiry / wrong-password lockout, and roles."""

from __future__ import annotations

import json

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, SelectionList, Static

import db


def who(user: str, host: str) -> str:
    return f"'{user}'@'{host}'"


def limits_of(user: str, host: str) -> dict:
    _, r = db.query("SELECT max_questions, max_updates, max_connections, max_user_connections, password_lifetime, "
                    "password_expired, User_attributes FROM mysql.user WHERE User=%s AND Host=%s", (user, host))
    mq, mu, mc, muc, life, expired, attrs = r[0]
    lock = {}
    try:
        lock = (json.loads(attrs) if attrs else {}).get("Password_locking", {})
    except (TypeError, ValueError):
        pass
    return dict(mq=mq, mu=mu, mc=mc, muc=muc, life=life, expired=expired == "Y",
                attempts=lock.get("failed_login_attempts", 0), lock_days=lock.get("password_lock_time_days", 0))


def roles() -> list[tuple[str, str]]:
    _, rows = db.query("SELECT User, Host FROM mysql.user WHERE account_locked='Y' AND password_expired='Y' "
                       "AND authentication_string='' AND User NOT LIKE 'mysql.%' ORDER BY User")
    return [(u, h) for u, h in rows]


def roles_of(user: str, host: str) -> list[tuple[str, str]]:
    _, rows = db.query("SELECT FROM_USER, FROM_HOST FROM mysql.role_edges WHERE TO_USER=%s AND TO_HOST=%s",
                       (user, host))
    return [(u, h) for u, h in rows]


class LimitsScreen(ModalScreen[list[str] | None]):
    """Returns the SQL statements to run."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, user: str, host: str) -> None:
        super().__init__()
        self.user, self.host = user, host
        self.cur = limits_of(user, host)

    def compose(self) -> ComposeResult:
        c = self.cur
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]Limits & password rules for {who(self.user, self.host)}[/b]")
            yield Static("0 means no limit. Useful to stop a student account or app from overloading the server.",
                         classes="msg")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Queries per hour")
                    yield Input(str(c["mq"]), type="integer", id="l-mq")
                with Vertical():
                    yield Label("Changes per hour")
                    yield Input(str(c["mu"]), type="integer", id="l-mu")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Logins per hour")
                    yield Input(str(c["mc"]), type="integer", id="l-mc")
                with Vertical():
                    yield Label("Connections at the same time")
                    yield Input(str(c["muc"]), type="integer", id="l-muc")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Password expires")
                    now = "default" if c["life"] is None else ("never" if c["life"] == 0 else "days")
                    yield Select([("Server default", "default"), ("Never", "never"), ("Every N days", "days")],
                                 value=now, allow_blank=False, id="l-exp")
                with Vertical():
                    yield Label("N days")
                    yield Input(str(c["life"] or 90), type="integer", id="l-days")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Lock after this many wrong passwords (0 = off)")
                    yield Input(str(c["attempts"]), type="integer", id="l-att")
                with Vertical():
                    yield Label("…for this many days (0 = until unlocked)")
                    yield Input(str(c["lock_days"] if c["lock_days"] != -1 else 0), type="integer", id="l-lockd")
            yield Select([("Keep the current password valid", "no"),
                          ("Expire it now — they must choose a new one at next login", "yes")],
                         value="no", allow_blank=False, id="l-now")
            yield Static("", id="l-sql", classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Apply", variant="primary", id="l-ok")
                yield Button("Cancel", id="l-cancel")

    def on_mount(self) -> None:
        self.refresh_sql()

    def num(self, wid: str) -> int:
        try:
            return max(0, int(self.query_one(wid, Input).value or 0))
        except ValueError:
            return 0

    def statements(self) -> list[str]:
        exp = self.query_one("#l-exp", Select).value
        expire = {"default": "PASSWORD EXPIRE DEFAULT", "never": "PASSWORD EXPIRE NEVER",
                  "days": f"PASSWORD EXPIRE INTERVAL {max(1, self.num('#l-days'))} DAY"}[exp]
        att, days = self.num("#l-att"), self.num("#l-lockd")
        lock = f"FAILED_LOGIN_ATTEMPTS {att} PASSWORD_LOCK_TIME {days if days else 'UNBOUNDED'}"
        out = [f"ALTER USER {who(self.user, self.host)} WITH MAX_QUERIES_PER_HOUR {self.num('#l-mq')} "
               f"MAX_UPDATES_PER_HOUR {self.num('#l-mu')} MAX_CONNECTIONS_PER_HOUR {self.num('#l-mc')} "
               f"MAX_USER_CONNECTIONS {self.num('#l-muc')} {expire} {lock}"]
        if self.query_one("#l-now", Select).value == "yes":
            out.append(f"ALTER USER {who(self.user, self.host)} PASSWORD EXPIRE")
        return out

    @on(Input.Changed)
    @on(Select.Changed)
    def refresh_sql(self) -> None:
        self.query_one("#l-sql", Static).update(Text("SQL: " + ";\n".join(self.statements()) + ";", style="dim"))

    @on(Button.Pressed, "#l-ok")
    def ok(self) -> None:
        self.dismiss(self.statements())

    @on(Button.Pressed, "#l-cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class RolesScreen(ModalScreen[list[str] | None]):
    """Pick which roles a user has. Returns SQL statements."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, user: str, host: str) -> None:
        super().__init__()
        self.user, self.host = user, host
        self.all_roles = roles()
        self.has = set(roles_of(user, host))

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]Roles of {who(self.user, self.host)}[/b]")
            yield Static("A role is a named bundle of permissions (e.g. 'reader', 'developer'). Give a user a role "
                         "and they get all its permissions; change the role and every user with it changes. "
                         "Create roles with ＋ New role, set their permissions with Access….", classes="msg")
            if not self.all_roles:
                yield Static(Text("No roles yet — close this and press ＋ New role first.", style="yellow"))
            yield SelectionList(*[(f"{r}  ({db.access_summary(r, h)})", f"{r}@{h}", (r, h) in self.has)
                                  for r, h in self.all_roles], id="r-list")
            with Horizontal(classes="buttons"):
                yield Button("Save", variant="primary", id="r-ok")
                yield Button("Cancel", id="r-cancel")

    @on(Button.Pressed, "#r-ok")
    def ok(self) -> None:
        chosen = {tuple(v.rsplit("@", 1)) for v in self.query_one("#r-list", SelectionList).selected}
        out = []
        for r, h in sorted(chosen - self.has):
            out.append(f"GRANT {who(r, h)} TO {who(self.user, self.host)}")
        for r, h in sorted(self.has - chosen):
            out.append(f"REVOKE {who(r, h)} FROM {who(self.user, self.host)}")
        if out:
            out.append(f"SET DEFAULT ROLE ALL TO {who(self.user, self.host)}")  # active as soon as they log in
        self.dismiss(out)

    @on(Button.Pressed, "#r-cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class NameScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, title: str, hint: str) -> None:
        super().__init__()
        self.t, self.hint = title, hint

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(f"[b]{self.t}[/b]")
            yield Static(self.hint, classes="msg")
            yield Input(id="n-name", restrict=r"[A-Za-z0-9_]*")
            with Horizontal(classes="buttons"):
                yield Button("Create", variant="primary", id="n-ok")
                yield Button("Cancel", id="n-cancel")

    @on(Input.Submitted, "#n-name")
    @on(Button.Pressed, "#n-ok")
    def ok(self) -> None:
        v = self.query_one("#n-name", Input).value.strip()
        if v:
            self.dismiss(v)

    @on(Button.Pressed, "#n-cancel")
    def cancel(self) -> None:
        self.dismiss(None)
