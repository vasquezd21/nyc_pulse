import duckdb
con = duckdb.connect("nyc_pulse.duckdb", read_only=True)
print("Type a query and press Enter. Ctrl+C to quit.")
while True:
    q = input("sql> ")
    try:
        con.sql(q).show()
    except Exception as e:
        print("Error:", e)
