from common import *
import model, compare, json
fails = []
# --- parsing
cols, idx = model.parse_table("""id INT PRIMARY KEY AUTO_INCREMENT
 name VARCHAR(50) NOT NULL DEFAULT 'it''s'   -- a comment
price DECIMAL(8,2) DEFAULT 0
made TIMESTAMP DEFAULT CURRENT_TIMESTAMP
code char(3) UNIQUE
UNIQUE INDEX uq_name (name, code)""")
print([ (c['name'],c['type'],c['pk'],c['nn'],c['ai'],c['unique'],c['default']) for c in cols], idx)
again, _ = model.parse_table("\n".join(model.column_line(c) for c in cols))
if again != cols: fails.append("roundtrip line"); print(again)
for bad in ("1x INT", "name", "a INT\na INT", "a INT\nINDEX i (zz)"):
    try: model.parse_table(bad); fails.append("accepted "+bad)
    except ValueError as e: print("rejects:", repr(bad), "->", e)
# --- reverse -> forward -> compare
m = model.from_database("zz_feat")
print("tables", list(m["tables"]), "fks", m["fks"])
done, err = model.run_script(model.script(m, "zz_model_rt"))
print("forward:", done, err)
diffs, sql = compare.compare("zz_feat", "zz_model_rt")
print("diffs after round trip:", diffs)
if diffs or err: fails.append("round trip")
print("FAILS", fails)
