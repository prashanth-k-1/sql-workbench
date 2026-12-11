import sys, os; sys.path.insert(0, os.environ["SQL_TEST_APP"])
import migrate_servers as ms, datetime as dt, uuid, decimal
fails=[]
def col(name, ty, n=None, p=None, s=None, null="YES", default=None, fsp=None, ident=0):
    return dict(COLUMN_NAME=name, DATA_TYPE=ty, CHARACTER_MAXIMUM_LENGTH=n, NUMERIC_PRECISION=p, NUMERIC_SCALE=s,
                IS_NULLABLE=null, COLUMN_DEFAULT=default, DATETIME_PRECISION=fsp, IDENTITY=ident)
cases = [(col("a","int"),"INT"),(col("a","tinyint"),"TINYINT UNSIGNED"),(col("a","bit"),"TINYINT(1)"),
 (col("a","decimal",p=10,s=2),"DECIMAL(10,2)"),(col("a","money"),"DECIMAL(19,4)"),(col("a","nvarchar",n=50),"VARCHAR(50)"),
 (col("a","nvarchar",n=-1),"LONGTEXT"),(col("a","varbinary",n=-1),"LONGBLOB"),(col("a","varbinary",n=16),"VARBINARY(16)"),
 (col("a","datetime2",fsp=7),"DATETIME(6)"),(col("a","datetime"),"DATETIME(3)"),(col("a","datetimeoffset",fsp=7),"DATETIME(6)"),
 (col("a","uniqueidentifier"),"CHAR(36)"),(col("a","xml"),"LONGTEXT"),(col("a","nchar",n=10),"CHAR(10)"),(col("a","rowversion"),"BINARY(8)")]
for c, want in cases:
    got = ms.mssql_type(c)
    if got != want: fails.append(f"{c['DATA_TYPE']}: {got} != {want}")
for d, ty, want in [("((0))","INT"," DEFAULT 0"),("('x')","VARCHAR(5)"," DEFAULT 'x'"),("(N'it''s')","VARCHAR(5)"," DEFAULT 'it''s'"),
                    ("(getdate())","DATETIME(3)"," DEFAULT CURRENT_TIMESTAMP(3)"),("(newid())","CHAR(36)",""),("((1))","LONGTEXT","")]:
    got = ms._literal_default(d, ty)
    if got != want: fails.append(f"default {d}: {got!r} != {want!r}")
# plan() with a fake catalog
class Fake(ms.MssqlSource):
    def __init__(self): self.schema = "dbo"
    def _all(self, sql, args=()):
        if "INFORMATION_SCHEMA.COLUMNS" in sql and "COLUMNPROPERTY" in sql:
            return [("OrderID","int",None,10,0,"NO",None,None,1),("CustomerID","nchar",5,None,None,"YES",None,None,0),
                    ("OrderDate","datetime",None,None,None,"YES","(getdate())",3,0),("Freight","money",None,19,4,"YES","((0))",None,0),
                    ("Notes","nvarchar",-1,None,None,"YES",None,None,0)]
        if "PRIMARY KEY" in sql: return [("OrderID",)]
        if "sys.indexes" in sql: return [("IX_Cust",0,"CustomerID"),("IX_Notes",0,"Notes")]
        if "sys.foreign_keys" in sql: return [("FK_Orders_Customers","CustomerID","Customers","CustomerID","NO_ACTION","CASCADE")]
        raise AssertionError(sql)
p = Fake().plan("Orders")
for d in p["defs"]: print("  ", d)
print("indexes", p["indexes"], "\nfks", p["fks"])
want_defs = ["`OrderID` INT NOT NULL AUTO_INCREMENT", "`CustomerID` CHAR(5)", "`OrderDate` DATETIME(3) DEFAULT CURRENT_TIMESTAMP(3)",
             "`Freight` DECIMAL(19,4) DEFAULT 0", "`Notes` VARCHAR(255)", "PRIMARY KEY (`OrderID`)"]
if p["defs"] != want_defs: fails.append("plan defs")
if p["fks"][0]["dele"] != "CASCADE" or p["fks"][0]["upd"] != "NO ACTION": fails.append("fk rules")
# value conversion
vals = [uuid.UUID(int=1), dt.datetime(2024,1,1,12,0,tzinfo=dt.timezone(dt.timedelta(hours=5,minutes=30))), True, memoryview(b"ab"), {"a":1}, [1,2], dt.timedelta(hours=2), decimal.Decimal("1.5")]
print([ms.convert(v) for v in vals])
if ms.convert(vals[1]) != dt.datetime(2024,1,1,6,30): fails.append("tz")
print("FAILS", fails)
