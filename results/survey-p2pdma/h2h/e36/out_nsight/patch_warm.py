p = "loader_x.py"; s = open(p).read()
w = '''    if os.environ.get("WARM"):
        with kvikio.CuFile(a.path, "r") as f:
            ws = [threading.Thread(target=lambda t: f.read(bufB[t], a.sb, BBASE + 4096*t), args=(t,)) for t in range(a.threads)]
            [x.start() for x in ws]; [x.join() for x in ws]
'''
s = s.replace("    t0 = time.time()\n", w + "    t0 = time.time()\n", 1); open(p, "w").write(s)
