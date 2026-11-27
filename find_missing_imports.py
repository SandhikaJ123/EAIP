import ast, pathlib

missing = []
for f in pathlib.Path('agent/src/eaip').rglob('*.py'):
    try:
        tree = ast.parse(f.read_text(encoding='utf-8'), filename=str(f))
    except Exception as e:
        print(f"Skipping {f}: parse error {e}")
        continue
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                try:
                    __import__(alias.name.split('.')[0])
                except ImportError:
                    missing.append((alias.name, str(f)))
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            try:
                __import__(node.module.split('.')[0])
            except ImportError:
                missing.append((node.module, str(f)))

print('Missing modules found:')
for mod, file in sorted(set(missing)):
    print(f'  {mod}  (used in {file})')