#!/usr/bin/env python3
"""List literal texts passed to UI/output functions without _() (third i18n sweep)."""
import ast, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent / "src" / "miixkey"
UI = {"QLabel", "QPushButton", "QCheckBox", "QGroupBox", "QRadioButton", "QAction", "setText", "setToolTip",
      "setPlaceholderText", "setWindowTitle", "showMessage", "notify", "error", "information", "question",
      "warning", "critical", "addItem", "addRow", "setHorizontalHeaderLabels", "print", "exit", "busy",
      "addTab", "addGroup", "getText", "getOpenFileName", "getSaveFileName", "getExistingDirectory",
      "getOpenFileNames", "addButton", "setTitle", "Light", "Step", "Template", "Issue", "Finding", "add",
      "PageHeader", "setLabelText", "add_argument", "add_parser", "ArgumentParser"}
EXC = re.compile(r"(Error|Exception)$")
sys.path.insert(0, str(ROOT.parent))
from miixkey.i18n import parse_po
_cat = parse_po((ROOT / "locale" / "de.po").read_text(encoding="utf-8"))
EN = {w.lower() for k in _cat for w in re.findall(r"[A-Za-z]{3,}", k)} | {
    "miixkey", "kdbx", "keepassxc", "firmware", "chameleon", "openpgp", "aaguid", "fido", "slot", "backup",
    "warning", "problem", "nrf", "bytes", "pin", "admin", "piv", "version", "status", "sudo", "systemctl",
    "enable", "now", "pcscd", "socket", "set", "password", "reset", "config", "latest", "the", "and"}
for p in sorted(ROOT.rglob("*.py")):
    if p.name in ("i18n.py",):
        continue
    tree = ast.parse(p.read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        if name not in UI and not EXC.search(name or ""):
            continue
        args = list(n.args) + [k.value for k in n.keywords if k.arg in ("help", "description", "text", "title")]
        for a in args:
            vals = [a] if isinstance(a, (ast.Constant, ast.JoinedStr)) else []
            if isinstance(a, ast.List):
                vals = [x for x in a.elts if isinstance(x, (ast.Constant, ast.JoinedStr))]
            for v in vals:
                if isinstance(v, ast.Constant) and not isinstance(v.value, str):
                    continue
                text = v.value if isinstance(v, ast.Constant) else ast.unparse(v)
                letters = re.sub(r"\{[^}]*\}", "", text)
                if name in ("add_argument", "add_parser", "Template") and v is n.args[0] if n.args else False:
                    continue
                unknown = [w for w in re.findall(r"[A-Za-zÄÖÜäöüß]{3,}", letters) if w.lower() not in EN]
                if not unknown or re.fullmatch(r"[-\w./]+", text):
                    continue
                print(f"{p.relative_to(ROOT)}:{v.lineno}: {name}: {text[:100]!r}  <{' '.join(unknown[:4])}>")
