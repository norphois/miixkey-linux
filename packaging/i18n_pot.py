#!/usr/bin/env python3
"""Write src/miixkey/locale/miixkey.pot (all English source texts) – the starting point for a new language.

    python3 packaging/i18n_pot.py
New language: copy miixkey.pot to <code>.po, fill in the msgstr lines, add <code> to i18n.SUPPORTED.
tests/test_i18n.py then checks completeness and placeholders.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "src" / "miixkey"


def q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


def main() -> None:
    import sys
    sys.path.insert(0, str(ROOT.parent))
    from miixkey import limits
    seen: dict[str, list[str]] = {}
    for p in sorted(ROOT.rglob("*.py")):
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_" and n.args \
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                seen.setdefault(n.args[0].value, []).append(f"{p.relative_to(ROOT)}:{n.lineno}")
    for v in limits.MODE_DATABASES.values():
        seen.setdefault(v, []).append("limits.py")
    out = ['msgid ""', 'msgstr ""', '"Content-Type: text/plain; charset=UTF-8\\n"', ""]
    for mid, locs in sorted(seen.items(), key=lambda kv: kv[1][0]):
        out.append("#: " + " ".join(locs[:3]))
        if "{" in mid:
            out.append("#, python-brace-format")
        out += [f"msgid {q(mid)}", 'msgstr ""', ""]
    (ROOT / "locale" / "miixkey.pot").write_text("\n".join(out), encoding="utf-8")
    print(len(seen), "texts")


if __name__ == "__main__":
    main()
