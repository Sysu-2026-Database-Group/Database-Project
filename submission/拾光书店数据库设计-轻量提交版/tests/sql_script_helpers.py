import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def execute_sql_script(cursor, relative_path):
    script = (ROOT / 'db' / relative_path).read_text(encoding='utf-8-sig')
    script = re.sub(r'(?im)^\s*:On Error exit\s*$', '', script)
    script = re.sub(r'(?im)^\s*USE \[\$\(DatabaseName\)\];?\s*$', '', script)
    for batch in re.split(r'(?im)^\s*GO\s*$', script):
        if not batch.strip():
            continue
        cursor.execute(batch)
        while cursor.nextset():
            if cursor.description:
                cursor.fetchall()
