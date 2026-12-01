import hashlib
import json
import sqlite3
import tempfile
import time
import os
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A unique file prevents concurrent exporters from replacing one another's
    # temporary data. Windows indexers can briefly hold a destination open.
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,
            prefix=path.name+'.',suffix='.tmp',delete=False) as handle:
        json.dump(value,handle,ensure_ascii=False,indent=2)
        handle.flush();os.fsync(handle.fileno());tmp=Path(handle.name)
    try:
        for attempt in range(8):
            try:tmp.replace(path);return
            except PermissionError:
                if attempt==7:raise
                time.sleep(min(.05*2**attempt,.5))
    finally:
        if tmp.exists():tmp.unlink()


class Store:
    def __init__(self, settings, run_id=None):
        self.s = settings
        db = settings.path('SQLITE_PATH', './data/knowledge.db')
        db.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sources(run TEXT, id TEXT, value TEXT, PRIMARY KEY(run,id));
        CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS events(run TEXT, at TEXT, kind TEXT, value TEXT);
        CREATE TABLE IF NOT EXISTS source_versions(run TEXT,id TEXT,hash TEXT,value TEXT,at TEXT,PRIMARY KEY(run,id,hash));
        ''')
        self.run_id = run_id

    def latest(self):
        row=self.db.execute("SELECT id FROM runs WHERE json_extract(value,'$.root_url') IS NOT NULL AND json_extract(value,'$.parent_run') IS NULL AND EXISTS(SELECT 1 FROM sources WHERE sources.run=runs.id) ORDER BY rowid DESC LIMIT 1").fetchone()
        if not row:row=self.db.execute("SELECT id FROM runs WHERE json_extract(value,'$.root_url') IS NOT NULL ORDER BY rowid DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def save_run(self, state):
        self.db.execute('INSERT OR REPLACE INTO runs VALUES (?,?)', (self.run_id, json.dumps(state, ensure_ascii=False)))
        self.db.commit()
        atomic_json(self.s.path('DATA_DIR', './data') / 'checkpoints' / f'{self.run_id}.json', state)

    def load_run(self):
        row = self.db.execute('SELECT value FROM runs WHERE id=?', (self.run_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, doc):
        old=self.db.execute('SELECT value FROM sources WHERE run=? AND id=?',(self.run_id,doc.source_id)).fetchone()
        if old:
            previous=json.loads(old[0]);key=previous.get('content_hash') or digest(old[0])
            self.db.execute('INSERT OR IGNORE INTO source_versions VALUES (?,?,?,?,?)',(self.run_id,doc.source_id,key,old[0],now()))
            if previous.get('raw_content')!=doc.raw_content:
                history=self.s.path('DATA_DIR','./data')/'versions'/self.run_id/doc.source_id
                history.mkdir(parents=True,exist_ok=True)
                (history/(key+'.txt')).write_text(previous.get('raw_content',''),encoding='utf-8')
        self.db.execute('INSERT OR REPLACE INTO sources VALUES (?,?,?)', (self.run_id, doc.source_id, doc.model_dump_json()))
        self.db.commit()
        base = self.s.path('DATA_DIR', './data')
        raw = base / 'raw' / self.run_id / f'{doc.source_id}.txt'
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_text(doc.raw_content, encoding='utf-8')
        atomic_json(base / 'normalized' / self.run_id / f'{doc.source_id}.json', doc.model_dump(exclude={'raw_content'}))

    def documents(self):
        from .schemas import SourceDocument
        return [SourceDocument.model_validate_json(r[0]) for r in self.db.execute('SELECT value FROM sources WHERE run=?', (self.run_id,))]

    def cache_get(self, key):
        row = self.db.execute('SELECT value FROM cache WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def cache_set(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO cache VALUES (?,?)', (key, json.dumps(value, ensure_ascii=False)))
        self.db.commit()

    def event(self, kind, value):
        def redact_values(item):
            if isinstance(item,str):return self.s.redact(item)
            if isinstance(item,list):return [redact_values(v) for v in item]
            if isinstance(item,dict):return {k:redact_values(v) for k,v in item.items()}
            return item
        safe = json.dumps(redact_values(value),ensure_ascii=False)
        self.db.execute('INSERT INTO events VALUES (?,?,?,?)', (self.run_id, now(), kind, safe))
        self.db.commit()

    def events(self, kind=None):
        rows = self.db.execute('SELECT rowid,at,kind,value FROM events WHERE run=? ORDER BY rowid', (self.run_id,))
        result=[]
        for rowid,a,k,v in rows:
            try:value=json.loads(v)
            except json.JSONDecodeError:
                import re
                # The old redactor treated the non-secret token budget as a secret.
                # Recover only its unquoted numeric replacement, with provenance.
                # This historical defect occurred while the configured value was
                # exactly 2,000,000. Later budget changes must not alter old usage.
                repaired=re.sub(r'(?<=[0-9.])\[REDACTED\](?=[0-9,}])','2000000',v)
                try:
                    value=json.loads(repaired)
                    value['_legacy_numeric_redaction_recovery']={'rowid':rowid,'configuration':'MAX_TOTAL_TOKENS_PER_RUN',
                        'historical_value':2000000,'original_sha256':digest(v)}
                    if kind is None or k==kind:result.append(dict(at=a,kind=k,value=value))
                    continue
                except json.JSONDecodeError:pass
                # Preserve the immutable original row; surface a readable diagnostic.
                value={'original_kind':k,'rowid':rowid,'sha256':digest(v),'detail':'Legacy redaction damaged JSON; original SQLite row retained'}
                k='corrupt_event'
            if kind is None or k==kind:result.append(dict(at=a,kind=k,value=value))
        return result
