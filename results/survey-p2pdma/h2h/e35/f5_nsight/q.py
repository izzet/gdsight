import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
for sql in sys.argv[2:]:
    cur = db.execute(sql); print("--", sql[:90]); print([d[0] for d in cur.description] if cur.description else "")
    for r in cur.fetchall()[:60]: print(r)
