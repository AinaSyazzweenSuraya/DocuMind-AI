"""Source scan: only status_service.py writes ``documents.status`` (Req 14.8, 14.10, 14.12)."""
import ast
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
ALLOWED = {"status_service.py"}
DOC_NAMES = {"doc", "document", "documents", "db_doc", "db_document", "row_doc"}
RAW_SQL = re.compile(r"UPDATE\s+documents\s+SET\s+(?:[^;]*,\s*)?status\s*=", re.IGNORECASE)


def _files():
    for f in APP.rglob("*.py"):
        if "__pycache__" in f.parts or f.name in ALLOWED:
            continue
        yield f


def _name(node) -> str | None:
    return node.id if isinstance(node, ast.Name) else None


def _mentions_document(node) -> bool:
    return any(isinstance(n, ast.Name) and n.id == "Document" for n in ast.walk(node))


def _violations(path: Path) -> list[str]:
    src = path.read_text(encoding="utf-8")
    out = []
    for m in RAW_SQL.finditer(src):
        out.append(f"{path.name}: raw SQL status update at offset {m.start()}")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Attribute) and t.attr == "status" and _name(t.value) in DOC_NAMES:
                    out.append(f"{path.name}:{node.lineno}: assigns {t.value.id}.status")
        elif isinstance(node, ast.Call):
            kws = {k.arg for k in node.keywords}
            if "status" in kws:
                func = node.func
                if isinstance(func, ast.Name) and func.id == "Document":
                    out.append(f"{path.name}:{node.lineno}: Document(status=...)")
                elif isinstance(func, ast.Attribute) and func.attr == "values" and _mentions_document(func.value):
                    out.append(f"{path.name}:{node.lineno}: update(Document).values(status=...)")
            if (
                isinstance(node.func, ast.Name)
                and node.func.id == "setattr"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value == "status"
                and _name(node.args[0]) in DOC_NAMES
            ):
                out.append(f"{path.name}:{node.lineno}: setattr(document, 'status', ...)")
    return out


def test_only_status_service_writes_document_status():
    found = [v for f in _files() for v in _violations(f)]
    assert not found, found


def test_documents_repo_exposes_no_status_setter():
    tree = ast.parse((APP / "repositories" / "documents_repo.py").read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    bad = [n for n in names if re.search(r"status", n, re.IGNORECASE) and n != "set_index_status"]
    bad += [n for n in names if n in {"set_status", "update_status", "set_document_status"}]
    assert not bad, bad


def test_scan_detects_violations(tmp_path):
    p = tmp_path / "bad.py"
    p.write_text(
        'def f(doc, s):\n    doc.status = "FAILED"\n    Document(status="X")\n'
        '    s.execute("UPDATE documents SET status = \'X\'")\n',
        encoding="utf-8",
    )
    assert len(_violations(p)) == 3
