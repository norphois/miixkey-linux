#!/usr/bin/env python3
"""List string literals that still look German (vocabulary taken from locale/de.po)."""
import ast, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent / "src" / "miixkey"
sys.path.insert(0, str(ROOT.parent))
from miixkey.i18n import parse_po
cat = parse_po((ROOT / "locale" / "de.po").read_text(encoding="utf-8"))
words = lambda s: set(re.findall(r"[A-Za-zÄÖÜäöüß]{4,}", s))
en = set().union(*(words(k) for k in cat)) | {w.lower() for k in cat for w in words(k)}
de = {w for v in cat.values() for w in words(v) if w not in en and w.lower() not in en}
de |= {"keine", "kein", "nicht", "unbekannt", "aktiv", "gesetzt"}
for p in sorted(ROOT.rglob("*.py")):
    if p.name == "i18n.py":
        continue
    src = p.read_text(encoding="utf-8"); tree = ast.parse(src)
    skip = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("_", "N_"):
            for a in n.args: skip.add(id(a))
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            skip.add(id(n.body[0].value))
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
            s = n.value
            hit = [w for w in words(s) if w in de] or re.findall(r"[äöüÄÖÜß]", s)
            if hit:
                print(f"{p.relative_to(ROOT)}:{n.lineno}: {s[:110]!r}")
