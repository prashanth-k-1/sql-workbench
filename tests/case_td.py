from common import *
async def go(app, pilot):
    shot(app, "d1-empty")
    print("nofile shown:", app.query_one("#nofile").display, "editor shown:", app.editor.display)
    app.open_file(S/"root"/"t.sql"); await pilot.pause(0.3)
    app.editor.load_text("SELECT c.name, SUM(o.amount) AS total\nFROM customers c\nJOIN orders o ON o.customer_id = c.id\nGROUP BY c.name;")
    await pilot.press("alt+r"); await pilot.pause(1.5)
    shot(app, "d2-results")
    app.query_one("#footbar #f-connections").press(); await pilot.pause(0.5); print("footer button ->", type(app.screen).__name__)
    await pilot.press("escape"); await pilot.pause(0.3)
    app.open_table("zz_feat", "customers"); await pilot.pause(0.8)
    print("results hidden on table tab:", app.query_one("#results").has_class("solo"))
    shot(app, "d3-table")
    await app.run_action("close_tab"); await pilot.pause(0.3); print("results back:", not app.query_one("#results").has_class("solo"))
async def main():
    (S/"root").mkdir(exist_ok=True); (S/"root"/"t.sql").write_text("")
    dbx.use(cx.load()["profiles"][0])
    app = sql_app.SqlPractice(S/"root", "zz_feat", None)
    async with app.run_test(size=(160, 46)) as pilot:
        await pilot.pause(0.6); await go(app, pilot)
mysql_setup = "DROP DATABASE IF EXISTS zz_feat; CREATE DATABASE zz_feat; USE zz_feat; CREATE TABLE customers(id INT PRIMARY KEY AUTO_INCREMENT, name VARCHAR(50), city VARCHAR(30)); CREATE TABLE orders(id INT PRIMARY KEY AUTO_INCREMENT, customer_id INT, amount DECIMAL(8,2)); INSERT INTO customers(name,city) VALUES ('Ravi','Hyd'),('Anu','Blr'); INSERT INTO orders(customer_id,amount) VALUES (1,100),(1,250),(2,80);"
import subprocess; subprocess.run(["mysql","-u","root","-e",mysql_setup])
asyncio.run(main())
