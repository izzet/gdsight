#!/usr/bin/env python3
"""screen_strip.py — E36 helper: copy a Python workload with its comments and docstrings removed, so an analyst who reads
the code sees what it does but not what its author already knew about it. Usage: screen_strip.py SRC DST"""
import ast, io, sys, tokenize

src = open(sys.argv[1]).read()
tree = ast.parse(src)
doc_lines = set()
for node in ast.walk(tree):
    if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant) \
                and isinstance(first.value.value, str):
            doc_lines.update(range(first.lineno, first.end_lineno + 1))
out = []
for tok in tokenize.generate_tokens(io.StringIO(src).readline):
    if tok.type == tokenize.COMMENT and not tok.string.startswith("#!"):
        continue
    if tok.start[0] in doc_lines:
        continue
    out.append(tok)
code = tokenize.untokenize(out)
# argparse help strings stay (a user sees them with --help); collapse blank runs left by removed lines
lines = [l.rstrip() for l in code.splitlines()]
res = []
for l in lines:
    if l or (res and res[-1]):
        res.append(l)
open(sys.argv[2], "w").write("\n".join(res).strip() + "\n")
