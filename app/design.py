"""Look & feel: a calm dark "slate" style — rounded cards on a dark window, soft (desaturated) colours,
one orange accent for the main action, even spacing."""

from __future__ import annotations

import dataclasses

from rich.style import Style
from rich.terminal_theme import TerminalTheme
from textual.theme import Theme

# ---- base (charcoal) ----  (old NAVY_* names kept so other files keep working)
NAVY_BG = "#111318"       # window
NAVY_PANEL = "#181B22"    # cards
NAVY_RAISED = "#222630"   # bars, inputs, buttons
PANEL_HI = "#1E222A"      # raised cards (ER boxes)
LINE = "#2A2F3A"          # card borders
HOVER = "#2C313D"         # hover on buttons and rows
TEXT = "#E3E5EA"          # soft white
MUTED = "#8A92A2"
FAINT = "#5C6372"         # hints, key caps

# ---- accents (bright enough to read on charcoal) ----
ORANGE = "#F09A4A"        # the one accent: Run, Check, focus, the active tab
ORANGE_SOFT = "#4A3320"   # dark orange fills (selection, cursor row)
ORANGE_HI = "#5C3F26"
BLUE = "#7AAEEC"
BLUE_SOFT = "#1D2C42"
MINT = "#6CCB97"          # green
PINK = "#EC8DB6"
LAVENDER = "#B3A2F2"
YELLOW = "#E5C470"
TEAL = "#68C6B8"
CORAL = "#EE9078"
GREEN = MINT
RED = "#EC7676"
PURPLE = LAVENDER
ON_ACCENT = "#14161B"     # text on the orange fill

# ---- themes (all dark). The chosen one replaces the colours above; it applies when sql starts. ----
THEMES = {
    "charcoal": ("Charcoal · orange (default)", {}),
    "midnight": ("Midnight · blue", dict(NAVY_BG="#0E1320", NAVY_PANEL="#141A29", NAVY_RAISED="#1C2436",
                                         PANEL_HI="#1A2232", LINE="#2A3550", ORANGE="#5DA8F5",
                                         ORANGE_SOFT="#1D3A5E", ORANGE_HI="#24476F", BLUE="#F2A65A",
                                         BLUE_SOFT="#4A3218")),
    "forest": ("Forest · green", dict(NAVY_BG="#111613", NAVY_PANEL="#171E1A", NAVY_RAISED="#202A23",
                                     PANEL_HI="#1E2721", LINE="#2E3B32", ORANGE="#4CC98A", ORANGE_SOFT="#1C4630",
                                     ORANGE_HI="#235639")),
    "violet": ("Violet · purple", dict(NAVY_BG="#15131C", NAVY_PANEL="#1C1926", NAVY_RAISED="#262233",
                                      PANEL_HI="#231F2F", LINE="#373148", ORANGE="#B8A4FA", ORANGE_SOFT="#3A3061",
                                      ORANGE_HI="#463A74", LAVENDER="#F07AAE", PURPLE="#F07AAE")),
    "contrast": ("High contrast", dict(NAVY_BG="#000000", NAVY_PANEL="#0A0A0A", NAVY_RAISED="#1A1A1A",
                                      PANEL_HI="#161616", LINE="#6A6A6A", TEXT="#FFFFFF", MUTED="#C0C0C0",
                                      ORANGE="#FFB000", ORANGE_SOFT="#5A3E00", ORANGE_HI="#6E4C00",
                                      BLUE="#6CB8FF", ON_ACCENT="#000000")),
}


def _apply_theme() -> str:
    try:
        import prefs
        name = prefs.get("theme", "charcoal")
    except Exception:
        name = "charcoal"
    if name not in THEMES:
        name = "charcoal"
    globals().update(THEMES[name][1])
    return name


THEME_NAME = _apply_theme()

APP_THEME = Theme(
    name="sql-practice",
    primary=ORANGE, secondary=BLUE, accent=BLUE,
    foreground=TEXT, background=NAVY_BG, surface=NAVY_PANEL, panel=NAVY_RAISED, boost="#FFFFFF08",
    success=GREEN, warning=YELLOW, error=RED, dark=True,
    variables={
        "block-cursor-background": ORANGE_SOFT,
        "block-cursor-foreground": TEXT,
        "block-cursor-blurred-background": BLUE_SOFT,
        "block-cursor-blurred-foreground": TEXT,
        "footer-background": NAVY_BG,
        "input-selection-background": f"{BLUE} 25%",
        "scrollbar": "#2E3440",
        "scrollbar-hover": "#465063",
        "scrollbar-active": ORANGE,
        "scrollbar-background": NAVY_PANEL,
        "text-muted": MUTED,
    },
)

# Plain colour names used all over the app ("yellow", "green", "dim"…) are mapped through this table, so
# they come out as soft, readable shades on charcoal.
ANSI_DARK = TerminalTheme(
    (0x1C, 0x1E, 0x24), (0xE6, 0xE4, 0xE0),
    [(0x2A, 0x2D, 0x36), (0xF2, 0x6D, 0x6D), (0x4C, 0xC9, 0x8A), (0xE8, 0xC1, 0x5A),
     (0x5D, 0xA8, 0xF5), (0xD9, 0x8C, 0xF0), (0x4C, 0xC4, 0xB3), (0xC8, 0xCC, 0xD4)],
    [(0x8F, 0x96, 0xA3), (0xFF, 0x8A, 0x8A), (0x6F, 0xDE, 0xA4), (0xF5, 0xD3, 0x7A),
     (0x86, 0xC0, 0xFF), (0xE5, 0xA8, 0xF7), (0x6F, 0xDA, 0xCB), (0xF2, 0xF0, 0xEC)],
)
ANSI_LIGHT = ANSI_DARK   # old name

# Old hex colours still written in a few places -> current palette.
HEX_MAP = {"#8C95AD": MUTED, "#F05252": RED, "#FBBF24": YELLOW, "#F5A33B": ORANGE, "#22C55E": GREEN,
           "#E6E9F2": TEXT}


def navy_code_theme() -> None:
    """Re-colour the built-in 'vscode_dark' editor theme (all editors use it) to match the app."""
    import textual._text_area_theme as tat
    base = tat._BUILTIN_THEMES["vscode_dark"]
    syn = dict(base.syntax_styles)
    for k in ("keyword", "conditional", "keyword.function", "keyword.return", "keyword.operator", "repeat",
              "exception", "include"):
        syn[k] = Style(color=BLUE, bold=True)
    for k in ("string", "string.documentation", "inline_code"):
        syn[k] = Style(color=MINT)
    for k in ("number", "float", "boolean", "constant.builtin", "json.null"):
        syn[k] = Style(color=ORANGE)
    for k in ("function", "function.call", "method", "method.call"):
        syn[k] = Style(color=LAVENDER)
    for k in ("type", "type.builtin", "type.class", "class"):
        syn[k] = Style(color=TEAL)
    syn["comment"] = Style(color="#6F7684", italic=True)
    syn["operator"] = Style(color=PINK)
    for k in ("punctuation.bracket", "punctuation.delimiter"):
        syn[k] = Style(color="#9AA1AD")
    tat._BUILTIN_THEMES["vscode_dark"] = dataclasses.replace(
        base,
        base_style=Style(color=TEXT, bgcolor=NAVY_PANEL),
        gutter_style=Style(color="#555B68", bgcolor=NAVY_PANEL),
        # the terminal draws a thin blinking line cursor (sql_app.term_cursor); no drawn block
        cursor_style=Style(color=TEXT, bgcolor="#23262E"),
        cursor_line_style=Style(bgcolor="#23262E"),
        cursor_line_gutter_style=Style(color=ORANGE, bgcolor="#23262E", bold=True),
        selection_style=Style(bgcolor=BLUE_SOFT),
        bracket_matching_style=Style(bgcolor="#3A3157", bold=True),
        syntax_styles=syn,
    )


# per-button colours: (id, colour)
EDBAR_COLOURS = []         # one accent (▶ Run); every other button is calm and neutral
FOOT_COLOURS = []          # the bottom bar is one calm colour; the hover shows the accent


def _per_button() -> str:
    out = []
    for bid, c in EDBAR_COLOURS:
        out.append(f"#edbar #{bid} {{ color: {c}; }}\n#edbar #{bid}:hover {{ background: {c} 12%; }}")
    for bid, c in FOOT_COLOURS:
        out.append(f"#footbar #{bid} {{ color: {c}; }}\n#footbar #{bid}:hover {{ background: {c} 12%; color: {c}; }}")
    return "\n".join(out)


CSS = f"""
Screen {{ background: {NAVY_BG}; color: {TEXT}; }}

/* ---------- header ---------- */
#topbar {{ height: 3; background: {NAVY_BG}; padding: 1 3 0 3; }}
#topbar Static {{ width: auto; height: 1; }}
#topbar .sep {{ color: {LINE}; padding: 0 1; }}
#t-brand {{ text-style: bold; margin-right: 2; }}
#topbar .spring {{ width: 1fr; }}
#t-conn {{ color: {MUTED}; padding: 0 1; background: {NAVY_RAISED}; }}
#t-conn:hover {{ background: {HOVER}; }}
#t-db {{ padding: 0 1; }}
#t-folder {{ color: {MINT}; }}

/* ---------- panels ---------- */
#main {{ height: 1fr; padding: 0 2; }}
#sidebar {{ width: 34; border: round {LINE}; background: {NAVY_PANEL}; margin-right: 1; padding: 0 1; }}
#right {{ width: 1fr; }}
#work {{ height: 3fr; border: round {LINE}; background: {NAVY_PANEL}; padding: 0 1; }}
#results {{ height: 2fr; border: round {LINE}; background: {NAVY_PANEL}; margin-top: 1; padding: 0 1; }}
#results.solo {{ display: none; }}
#sidebar:focus-within, #work:focus-within, #results:focus-within {{ border: round {ORANGE} 55%; }}

/* one tab style everywhere: the active tab is bright text over an orange line */
Tabs {{ background: transparent; }}
Tab {{ color: {MUTED}; padding: 0 2; }}
Tab.-active {{ color: {TEXT}; text-style: bold; }}
Tab:hover {{ color: {TEXT}; }}
Tabs:focus .-active {{ background: {HOVER}; color: {TEXT}; text-style: bold; }}
Underline > .underline--bar {{ background: {LINE}; color: {ORANGE}; }}

#side-title {{ color: {MUTED}; padding: 0 1; height: 2; content-align: left middle; }}
#side-head {{ height: 2; padding: 1 1 0 1; }}
#side-head #b-newfile {{ width: 1fr; height: 1; color: {TEXT}; background: {NAVY_RAISED}; border: none; }}
#side-head #b-newfile:hover {{ background: {HOVER}; color: {ORANGE}; }}
DirectoryTree, DbTree, Tree {{ background: {NAVY_PANEL}; color: {TEXT}; }}
DirectoryTree > .directory-tree--folder {{ color: {TEXT}; text-style: bold; }}
DirectoryTree > .directory-tree--file {{ color: {TEXT}; }}
DirectoryTree > .directory-tree--extension {{ color: {MUTED}; text-style: none; }}
Tree > .tree--cursor {{ background: {HOVER}; color: {TEXT}; text-style: bold; }}
Tree:focus > .tree--cursor {{ background: {ORANGE_SOFT}; }}
Tree > .tree--guides {{ color: {LINE}; }}
Tree > .tree--highlight-line {{ background: {NAVY_RAISED} 60%; }}

/* ---------- editor ---------- */
#nofile {{ height: 1fr; padding: 1 1; background: {NAVY_PANEL}; }}
#filebar {{ height: 1; padding: 0 1; background: {NAVY_PANEL}; color: {MUTED}; }}
#editor {{ background: {NAVY_PANEL}; }}

#edbar {{ height: 2; background: {NAVY_PANEL}; border-top: solid {LINE}; padding: 0 0; }}
#edbar Button {{ height: 1; width: auto; min-width: 4; margin: 0 1 0 0; padding: 0 2; background: {NAVY_RAISED};
                 border: none; color: {TEXT}; text-style: none; }}
#edbar Button:hover {{ background: {HOVER}; }}
#edbar #b-run {{ background: {ORANGE}; color: {ON_ACCENT}; border: none; text-style: bold; }}
#edbar #b-run:hover {{ background: #F6AE68; }}
#edbar #b-stop {{ background: #3A2226; color: {RED}; }}
#edbar #b-stop:disabled {{ background: #251D20; color: #7A4A4E; text-opacity: 100%; }}
#edbar .vsep {{ width: 1; height: 1; color: {LINE}; margin: 0 1; }}
#edbar #outbar {{ width: 1fr; height: 1; }}
#edbar Select {{ width: 20; height: 1; }}
#edbar SelectCurrent {{ background: {NAVY_RAISED}; border: none; height: 1; color: {BLUE}; }}
#results {{ border-title-align: right; border-title-color: {MUTED}; }}

#output {{ background: {NAVY_PANEL}; padding: 1 1; color: {TEXT}; }}
RichLog {{ background: {NAVY_PANEL}; color: {TEXT}; }}

/* ---------- bottom bar ---------- */
#footbar {{ height: 2; background: {NAVY_BG}; padding: 1 3 0 3; }}
#footbar Button {{ height: 1; width: auto; min-width: 4; padding: 0 1; margin: 0 2 0 0; background: transparent;
                   border: none; color: {MUTED}; text-style: none; }}
#footbar Button:hover {{ color: {TEXT}; background: {NAVY_RAISED}; }}
#footbar #f-quit_app:hover {{ color: {RED}; }}
#keys-dialog {{ width: 144; max-width: 96%; max-height: 92%; }}
#keys-scroll {{ height: 1fr; margin: 1 0; }}
#keys-dialog {{ height: 90%; }}
#footbar .spring {{ width: 1fr; }}
#footbar .vsep {{ width: 1; height: 1; color: {LINE}; margin: 0 1; }}

{_per_button()}

/* ---------- buttons, tables, forms used elsewhere ---------- */
.toolbar {{ background: transparent; }}
.toolbar Button {{ color: {MUTED}; background: transparent; padding: 0 1; }}
.toolbar Button:hover {{ background: {HOVER}; color: {TEXT}; }}
.status {{ background: {NAVY_RAISED}; color: {TEXT}; }}
.dialog {{ background: {NAVY_PANEL}; border: round #3A4150; color: {TEXT}; padding: 1 3; }}
ModalScreen {{ background: #000000 60%; }}
/* flat buttons: a soft block, no bevel; the colour says what kind of action it is */
Button {{ height: 1; min-width: 10; padding: 0 3; background: {NAVY_RAISED}; color: {TEXT}; border: none; }}
Button:hover {{ background: {HOVER}; }}
Button:focus {{ text-style: bold; background: {HOVER}; }}
Button.-primary {{ background: {ORANGE}; color: {ON_ACCENT}; text-style: bold; }}
Button.-primary:hover, Button.-primary:focus {{ background: #F6AE68; }}
Button.-success {{ background: #1D3529; color: {MINT}; }}
Button.-error {{ background: #3A2327; color: {RED}; }}
Button.-warning {{ background: #37301F; color: {YELLOW}; }}
.dialog OptionList {{ border: round {LINE}; padding: 0 1; }}
.dialog OptionList:focus {{ border: round {ORANGE} 50%; }}
.dialog Input {{ border: round {LINE}; height: 3; }}
.dialog Input:focus {{ border: round {ORANGE} 60%; }}
Button.-textual-compact {{ border: none; }}
DataTable {{ background: {NAVY_PANEL}; color: {TEXT}; }}
DataTable > .datatable--header {{ background: {NAVY_PANEL}; color: {MUTED}; text-style: bold; }}
DataTable > .datatable--cursor {{ background: {ORANGE_SOFT}; color: {TEXT}; }}
DataTable > .datatable--hover {{ background: {HOVER}; }}
DataTable > .datatable--even-row {{ background: #1C2028; }}
DataTable > .datatable--fixed {{ background: {NAVY_RAISED}; }}
Checkbox {{ background: transparent; color: {TEXT}; }}
Checkbox > .toggle--button {{ color: {NAVY_PANEL}; background: {LINE}; }}
Checkbox.-on > .toggle--button {{ color: {ON_ACCENT}; background: {MINT}; }}
SelectionList {{ background: {NAVY_PANEL}; }}
SelectionList > .selection-list--button {{ color: {NAVY_PANEL}; background: {LINE}; }}
SelectionList > .selection-list--button-selected {{ color: {ON_ACCENT}; background: {MINT}; }}
OptionList {{ background: {NAVY_PANEL}; color: {TEXT}; }}
OptionList > .option-list--option-highlighted {{ background: #343A48; color: {TEXT}; text-style: bold; }}
Select > SelectOverlay {{ background: {NAVY_PANEL}; }}
SelectCurrent {{ background: {NAVY_RAISED}; color: {TEXT}; }}
Input {{ background: #13151B; color: {TEXT}; border: tall {LINE}; }}
Input > .input--cursor {{ background: transparent; color: {TEXT}; text-style: none; }}
Input:focus {{ border: tall {ORANGE} 70%; }}
Input > .input--placeholder {{ color: #5F6672; }}
Input.-textual-compact {{ border: none; height: 1; background: #13151B; }}
Input.-textual-compact:focus {{ border: none; background: {HOVER}; }}
TextArea {{ background: {NAVY_PANEL}; }}
Toast {{ background: {NAVY_RAISED}; color: {TEXT}; border-left: outer {ORANGE}; }}
Tooltip {{ background: {NAVY_RAISED}; color: {TEXT}; border: round #3A4150; padding: 0 1; }}

/* ---------- home (connection tiles) ---------- */
#home {{ background: {NAVY_BG}; }}
#home-top {{ height: 3; padding: 1 4 0 4; background: {NAVY_BG}; }}
#home-top Static {{ width: auto; height: 1; }}
#home-top .spring {{ width: 1fr; }}
#home-welcome {{ height: auto; padding: 1 4 0 4; }}
#home-welcome Static {{ height: auto; }}
#home-body {{ padding: 0 4; height: 1fr; }}
#home-head {{ height: 1; margin: 2 0 0 0; }}
#home-head Static {{ width: auto; }}
#home-head .spring {{ width: 1fr; }}
#home-head Button {{ height: 1; width: auto; min-width: 0; margin-left: 2; padding: 0 1; border: none;
                     background: transparent; color: {MUTED}; }}
#home-head Button:hover, #home-head Button:focus {{ background: {NAVY_RAISED}; color: {TEXT}; }}
#home-rule {{ height: 1; border-bottom: solid {LINE}; margin-bottom: 1; }}
#home-scroll {{ height: 1fr; background: {NAVY_BG}; scrollbar-background: {NAVY_BG}; scrollbar-color: {LINE}; }}
#tiles {{ grid-gutter: 1 2; background: {NAVY_BG}; }}
.tile {{ height: 9; min-height: 9; padding: 1 2; background: {NAVY_BG}; border: round {LINE}; }}
.tile:hover {{ border: round #48505F; }}
.tile:focus {{ border: round {ORANGE}; }}
.tile.add {{ border: round {LINE}; background: {NAVY_BG}; content-align: center middle; text-align: center;
             color: {MUTED}; }}
.tile.add:hover, .tile.add:focus {{ border: round {ORANGE}; color: {TEXT}; }}
#home-actions {{ height: 3; padding: 1 4 0 4; background: {NAVY_BG}; border-top: solid {LINE}; }}
#home-actions Button {{ height: 1; width: auto; min-width: 0; margin-right: 2; padding: 0 2; border: none;
                        background: {NAVY_RAISED}; color: {TEXT}; }}
#home-actions Button:hover {{ background: {HOVER}; }}
#home-actions #h-connect {{ background: {ORANGE}; color: {ON_ACCENT}; text-style: bold; }}
#home-actions #h-connect:hover {{ background: #F6AE68; }}
#home-actions #h-del {{ background: transparent; color: {RED}; }}
#home-actions #h-del:hover {{ background: #3A2327; }}
#home-status {{ width: 1fr; height: 1; padding-left: 2; color: {MUTED}; }}
#home-keys {{ height: 2; padding: 1 4 0 4; background: {NAVY_BG}; color: {FAINT}; }}

/* ---------- result panes ---------- */
.rbar {{ padding: 0 0; }}
.rbar Button.on, #r-chartview .toolbar Button.on {{ background: {NAVY_RAISED}; color: {TEXT}; text-style: bold; }}
.rbar .vsep {{ width: 1; color: {LINE}; margin: 0 1; }}
.rbar .rspring {{ width: 1fr; }}
.rbar #r-value, .rbar #r-inserts, .rbar #r-edit {{ display: none; }}
.rbar .pageinfo {{ margin-right: 2; }}
.rbar #r-apply, .rbar #r-discard {{ display: none; }}
.rswitch {{ height: 1fr; }}
#r-formview {{ height: 1fr; }}
#rf-table {{ height: 1fr; }}
#r-statsview {{ height: 1fr; padding: 0 2; }}
#r-chartview {{ height: 1fr; }}
#rc-scroll {{ height: 1fr; padding: 1 2; }}
#r-mapview {{ height: 1fr; padding: 0 2; overflow-x: auto; }}
#r-maptext {{ width: auto; }}
.valview {{ width: 90%; height: 85%; }}
#vv-switch {{ height: 1fr; }}
#vv-text {{ height: 1fr; }}
#vv-pic {{ height: 1fr; padding: 1 2; background: {NAVY_PANEL}; }}
#t-tx {{ width: auto; }}
#edbar #b-auto {{ color: {GREEN}; }}
#edbar #b-commit {{ color: {GREEN}; }}
#edbar #b-rollback {{ color: {CORAL}; }}
#edbar #b-more {{ color: {TEXT}; }}
#edbar #b-commit:disabled, #edbar #b-rollback:disabled {{ color: #4A505C; text-opacity: 100%; }}

/* ---------- context help ---------- */
#edrow {{ height: 1fr; }}
#edrow #editor {{ width: 1fr; }}
#helppanel {{ width: 46; border-left: solid {LINE}; background: {NAVY_PANEL}; }}
#help-head {{ height: 1; padding: 0 1; background: {NAVY_PANEL}; }}
#help-title {{ width: 1fr; color: {ORANGE}; }}
#help-head Button {{ width: 3; min-width: 3; height: 1; background: transparent; color: {MUTED}; }}
#help-scroll {{ height: 1fr; padding: 0 1; }}
#practice {{ width: 54; border-left: solid {LINE}; background: {NAVY_PANEL}; padding-left: 1; }}
#tl-bar {{ height: 1; }}
#tl-title {{ width: 1fr; }}
#tl-bar Button {{ margin-left: 1; }}
#tl-main {{ height: 1fr; }}
#tl-grid {{ width: 3fr; }}
#tl-detail {{ width: 2fr; border-left: solid {LINE}; padding: 0 1; }}
#pr-head {{ height: 1; padding: 0 1; background: {NAVY_PANEL}; }}
#pr-title {{ width: 1fr; color: {ORANGE}; }}
#pr-score {{ width: auto; margin-right: 1; }}
#pr-head Button {{ width: 3; min-width: 3; height: 1; background: transparent; color: {MUTED}; }}
#pr-list {{ height: 1fr; max-height: 35%; border: none; background: {NAVY_PANEL}; padding: 0; }}
#pr-body {{ height: 1fr; padding: 0 1; border-top: solid {LINE}; }}
#pr-feedback {{ margin-top: 1; }}
#pr-bar {{ height: 1; padding: 0 1; background: {NAVY_PANEL}; }}
#pr-bar Button {{ margin-right: 1; min-width: 6; background: {NAVY_RAISED}; color: {TEXT}; }}
#pr-bar Button.primary {{ background: {ORANGE}; color: {ON_ACCENT}; text-style: bold; }}
#pr-bar2, #pr-modes {{ height: 1; padding: 0 1; background: {NAVY_PANEL}; }}
#pr-bar2 Button, #pr-modes Button {{ margin-right: 2; min-width: 4; background: transparent; color: {MUTED}; }}
#pr-bar2 Button:hover, #pr-modes Button:hover {{ color: {TEXT}; background: transparent; }}
#pr-modes Button.on {{ color: {ORANGE}; text-style: bold underline; }}
#pr-modes .spring {{ width: 1fr; }}
#pr-timer {{ height: auto; }}
#explain-pane VerticalScroll {{ overflow-x: auto; }}
.vexplain {{ width: auto; }}

/* ---------- ER canvas ---------- */
#er-scroll {{ height: 1fr; background: {NAVY_PANEL}; }}
#er-canvas {{ margin: 0 0 0 0; }}
#er-canvas:focus {{ background-tint: {BLUE} 3%; }}

/* ---------- search table data ---------- */
#ds-bar {{ height: 3; padding: 1 1 0 1; }}
#ds-bar Input {{ height: 1; border: none; }}
#ds-text {{ width: 1fr; }}
#ds-limit {{ width: 6; }}
#ds-bar Select {{ width: 22; height: 1; margin: 0 1; }}
#ds-bar Label {{ height: 1; color: {MUTED}; }}
#ds-bar Button {{ margin-left: 1; }}
#ds-note {{ padding: 0 1; height: auto; }}
#ds-grid {{ height: 1fr; }}

/* ---------- offline models ---------- */
#mdl-scroll {{ height: 1fr; background: {NAVY_PANEL}; }}
#mdl-canvas:focus {{ background-tint: {BLUE} 3%; }}
#mdl-note {{ height: auto; padding: 0 1; }}
#mdl-bar .vsep {{ width: 3; color: {LINE}; content-align: center middle; }}
#mdl-bar Button {{ margin-right: 1; }}
#mdl-bar .vsep, #mdl-bar #mdl-saveas, #mdl-bar #mdl-edit, #mdl-bar #mdl-del, #mdl-bar #mdl-unrel,
#mdl-bar #mdl-objects, #mdl-bar #mdl-sync, #mdl-bar #mdl-picture, #mdl-bar #mdl-export {{ display: none; }}
#mt-dialog {{ width: 110; max-height: 95%; }}
#mt-cols {{ height: 16; }}
#mt-name {{ width: 40; }}
#ms-dialog {{ width: 120; max-height: 95%; }}
#ls-dialog {{ width: 96; max-width: 95%; height: 85%; max-height: 90%; }}
#ls-scroll {{ height: 1fr; }}
#pg-dialog {{ width: 100; max-width: 95%; height: 85%; max-height: 90%; }}
#pg-scroll {{ height: 1fr; }}
#xq-dialog {{ width: 104; max-width: 95%; }}
#xq-scroll {{ height: auto; max-height: 30; }}
#tu-dialog {{ width: 100; max-width: 95%; height: 80%; max-height: 90%; }}
#tu-log {{ height: 1fr; border: round {LINE}; padding: 0 1; }}
#tk-dialog {{ width: 88; max-width: 95%; }}
#ms-sql {{ height: 22; }}

/* ---------- scripting shell ---------- */
#sc-out {{ height: 1fr; background: #121317; padding: 0 1; }}
#sc-inrow {{ height: 1; background: #121317; }}
#sc-prompt {{ width: 4; color: {ORANGE}; text-style: bold; padding-left: 1; }}
#sc-in {{ height: 1; border: none; width: 1fr; background: #121317; }}
"""

