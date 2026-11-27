import ast
for path, names in [("agent/src/eaip/api/routes/auth.py", ["_get_permitted_departments"]), ("agent/src/eaip/core/scope_resolver.py", ["can_access_document"])]:
    src = open(path, encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name in names:
            print("=" * 80 + "\n" + path + "\n" + ast.get_source_segment(src, node))
import sqlite3
print("=" * 80)
for r in sqlite3.connect("data/eaip.db").execute("select email, department, role_level, access_level, is_super_admin from users"):
    print(r)
