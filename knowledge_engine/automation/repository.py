"""Transactional extension records and typed views; no writes to legacy Runs/sources."""
import json
import sqlite3
from contextlib import contextmanager
from knowledge_engine.storage import digest, now

KINDS=('task_snapshots','activity_snapshots','human_baselines','measurement_records','assessment_runs',
    'activity_assessments','task_assessments','prototypes','workflow_steps','benchmark_datasets','benchmark_cases',
    'benchmark_runs','execution_results','metric_results','quality_reviews','risk_events','role_capacities',
    'organization_scenarios','scenario_results','audit_events','operational_assessments',
    'operational_comparisons','transformation_reports','adoption_decisions','adoption_trials','human_scenarios')


def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))
def signature(value):return digest(encoded(value))


class Repository:
    def __init__(self,settings):
        self.settings=settings
        self.db=sqlite3.connect(settings.path('SQLITE_PATH','./data/knowledge.db'),timeout=15)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.migrate()

    def migrate(self):
        with self.db:
            self.db.execute('CREATE TABLE IF NOT EXISTS extension_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
            self.db.execute('''CREATE TABLE IF NOT EXISTS extension_records(
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, workspace TEXT NOT NULL REFERENCES runs(id),
                snapshot_id TEXT REFERENCES extension_records(id), parent_id TEXT REFERENCES extension_records(id),
                fingerprint TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL,
                UNIQUE(workspace,kind,fingerprint))''')
            self.db.execute('CREATE INDEX IF NOT EXISTS extension_lookup ON extension_records(workspace,kind,created_at)')
            self.db.execute('CREATE INDEX IF NOT EXISTS extension_snapshot ON extension_records(snapshot_id,status)')
            self.db.execute('''CREATE TABLE IF NOT EXISTS extension_links(
                child TEXT NOT NULL REFERENCES extension_records(id),parent TEXT NOT NULL REFERENCES extension_records(id),
                relation TEXT NOT NULL,PRIMARY KEY(child,parent,relation))''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS extension_active_tasks(
                workspace TEXT NOT NULL REFERENCES runs(id),task_id TEXT NOT NULL,
                snapshot_id TEXT NOT NULL REFERENCES extension_records(id),PRIMARY KEY(workspace,task_id))''')
            for kind in KINDS:
                self.db.execute(f"CREATE VIEW IF NOT EXISTS automation_{kind} AS SELECT * FROM extension_records WHERE kind='{kind}'")
            self.db.execute('INSERT OR IGNORE INTO extension_migrations VALUES(1,?)',(now(),))
            self.db.execute('INSERT OR IGNORE INTO extension_migrations VALUES(2,?)',(now(),))
            self.db.execute('INSERT OR IGNORE INTO extension_migrations VALUES(3,?)',(now(),))

    def close(self):self.db.close()

    def legacy(self,workspace):
        row=self.db.execute('SELECT value FROM runs WHERE id=?',(workspace,)).fetchone()
        if not row:raise ValueError('Unknown source Run')
        return json.loads(row[0])

    def latest_workspace(self):
        row=self.db.execute("SELECT id FROM runs WHERE json_extract(value,'$.root_url') IS NOT NULL AND json_extract(value,'$.parent_run') IS NULL ORDER BY rowid DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def put(self,kind,workspace,payload,status='READY',snapshot_id=None,parent_id=None,key=None,links=()):
        if kind not in KINDS:raise ValueError('Unknown extension entity')
        fingerprint=signature([snapshot_id,parent_id,payload] if key is None else key)
        identity=kind+'_'+signature([workspace,fingerprint])[:24]
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO extension_records VALUES(?,?,?,?,?,?,?,?,?)',
                (identity,kind,workspace,snapshot_id,parent_id,fingerprint,status,now(),encoded(payload)))
            for parent,relation in links:
                self.db.execute('INSERT OR IGNORE INTO extension_links VALUES(?,?,?)',(identity,parent,relation))
        return self.get(identity)

    def get(self,identity):
        row=self.db.execute('SELECT * FROM extension_records WHERE id=?',(identity,)).fetchone()
        if not row:raise ValueError('Unknown extension record')
        result=dict(row);result['payload']=json.loads(result['payload'])
        return result

    def list(self,workspace,kind,limit=200,snapshot_id=None):
        if kind not in KINDS:raise ValueError('Unknown extension entity')
        query='SELECT id FROM extension_records WHERE workspace=? AND kind=?';args=[workspace,kind]
        if snapshot_id:query+=' AND snapshot_id=?';args.append(snapshot_id)
        query+=' ORDER BY rowid DESC LIMIT ?';args.append(min(10000,max(1,limit)))
        return [self.get(r[0]) for r in self.db.execute(query,args)]

    def current(self,workspace):
        return [self.get(r[0]) for r in self.db.execute('SELECT snapshot_id FROM extension_active_tasks WHERE workspace=? ORDER BY task_id',(workspace,))]

    def require_current(self,record):
        if isinstance(record,str):record=self.get(record)
        if record['status']=='STALE':raise ValueError('STALE: source task/activity changed; create a current version')
        sid=record['id'] if record['kind']=='task_snapshots' else record['snapshot_id']
        if sid and not self.db.execute('SELECT 1 FROM extension_active_tasks WHERE workspace=? AND snapshot_id=?',(record['workspace'],sid)).fetchone():
            raise ValueError('STALE task snapshot')
        if sid:
            snap=self.get(sid)['payload'];state=self.legacy(record['workspace'])
            task=next((t for t in state.get('tasks',[]) if t['task_id']==snap['task']['task_id']),None)
            from knowledge_engine.standard_profiles import task_signature
            profile=state.get('standard_task_profiles',{}).get(snap['task']['task_id'],{})
            current_profile=profile.get('result',{}) if task and profile.get('task_signature')==task_signature(task) else {}
            outdated=task!=snap['task'] or current_profile!=snap['profile'] or state.get('reviews',{}).get(snap['task']['task_id'],{})!=snap['review']
            signal_map={a['chunk']+':'+str(i):v for a in state.get('analyses',{}).values() for i,v in enumerate(a.get('result',{}).get('task_signals',[]))}
            for identity in snap['activity_records']:
                activity=self.get(identity)['payload']
                outdated=outdated or signal_map.get(activity['activity_id'])!=activity['signal']
            for source,version in snap['source_versions'].items():
                row=self.db.execute("SELECT json_extract(value,'$.content_hash') FROM sources WHERE run=? AND id=?",(record['workspace'],source)).fetchone()
                outdated=outdated or not row or row[0]!=version
            if outdated:
                with self.db:
                    self.db.execute("""WITH RECURSIVE affected(id) AS (
                        SELECT id FROM extension_records WHERE id=? OR snapshot_id=?
                        UNION SELECT child FROM extension_links JOIN affected ON parent=affected.id)
                        UPDATE extension_records SET status='STALE' WHERE id IN (SELECT id FROM affected)""",(sid,sid))
                raise ValueError('STALE: original task/profile/review/source changed; connect latest task versions')
        return record

    def activate(self,workspace,snapshots):
        active={s['payload']['task']['task_id']:s['id'] for s in snapshots}
        with self.db:
            previous={r['task_id']:r['snapshot_id'] for r in self.db.execute('SELECT * FROM extension_active_tasks WHERE workspace=?',(workspace,))}
            retired=[v for k,v in previous.items() if active.get(k)!=v]
            for sid in retired:
                self.db.execute("UPDATE extension_records SET status='STALE' WHERE id=? OR snapshot_id=?",(sid,sid))
                self.db.execute("""WITH RECURSIVE affected(id) AS (
                    SELECT id FROM extension_records WHERE id=? OR snapshot_id=?
                    UNION SELECT child FROM extension_links JOIN affected ON parent=affected.id)
                    UPDATE extension_records SET status='STALE' WHERE id IN (SELECT id FROM affected)""",(sid,sid))
            self.db.execute('DELETE FROM extension_active_tasks WHERE workspace=?',(workspace,))
            self.db.executemany('INSERT INTO extension_active_tasks VALUES(?,?,?)',[(workspace,k,v) for k,v in active.items()])
            # A previous immutable version can become current again.
            for sid in active.values():self.db.execute("UPDATE extension_records SET status='READY' WHERE id=?",(sid,))

    def event(self,workspace,action,detail):
        import uuid
        return self.put('audit_events',workspace,{'action':action,'detail':detail,'at':now()},key=uuid.uuid4().hex)

    def invalidate(self,identity):
        with self.db:
            self.db.execute("""WITH RECURSIVE affected(id) AS (
                SELECT id FROM extension_records WHERE id=?
                UNION SELECT child FROM extension_links JOIN affected ON parent=affected.id
                UNION SELECT r.id FROM extension_records r JOIN affected ON r.parent_id=affected.id)
                UPDATE extension_records SET status='STALE' WHERE id IN (SELECT id FROM affected)""",(identity,))

    @contextmanager
    def lock(self,workspace):
        from knowledge_engine.run_lock import RunLock
        lock=RunLock(self.settings.path('DATA_DIR','./data')/'locks'/('automation_'+workspace+'.lock')).acquire()
        try:yield
        finally:lock.release()
