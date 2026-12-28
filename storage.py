from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf8') as output:
        temporary = Path(output.name)
        output.write(text)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_data(legacy):
    database = legacy.with_suffix('.sqlite3')
    if database.is_file():
        with closing(sqlite3.connect(database)) as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='entries'").fetchone():
                rows = conn.execute('SELECT section, name, value FROM entries ORDER BY rowid')
                if legacy.name == 'playlists.json':
                    return {'version': 1, 'playlists': [json.loads(row[2]) for row in rows]}
                data = {'files': {}, 'netease': {}}
                for section, key, value in rows:
                    data[section][key] = json.loads(value)
                return data
    if legacy.exists():
        return json.loads(legacy.read_text(encoding='utf-8-sig'))
    return None


def write_data(legacy, data):
    legacy.parent.mkdir(parents=True, exist_ok=True)
    if 'playlists' in data:
        sections = {'playlists': {item['id']: item for item in data['playlists']}}
    else:
        sections = data
    with closing(sqlite3.connect(legacy.with_suffix('.sqlite3'))) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('CREATE TABLE IF NOT EXISTS entries(section TEXT, name TEXT, value TEXT, PRIMARY KEY(section,name))')
        conn.execute('DELETE FROM entries')
        conn.executemany('INSERT INTO entries VALUES (?,?,?)',
                         ((section, key, json.dumps(value, ensure_ascii=False))
                          for section, records in sections.items() for key, value in records.items()))
