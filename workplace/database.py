"""Disposable SQLite research index. Source JSON and human reviews remain authoritative."""
import csv
import hashlib
import json
import sqlite3
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def digest(value):
    h=hashlib.sha256()
    for part in json.JSONEncoder(sort_keys=True,separators=(',', ':'),ensure_ascii=False).iterencode(value): h.update(part.encode())
    return h.hexdigest()


SCHEMA = '''
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER PRIMARY KEY CHECK(version=1));
INSERT OR IGNORE INTO schema_version VALUES(1);
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,path TEXT NOT NULL,sha256 TEXT NOT NULL,kind TEXT NOT NULL,UNIQUE(path,sha256));
CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY,methodology TEXT NOT NULL,configuration_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS environments(id TEXT PRIMARY KEY,version TEXT NOT NULL,state_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS missions(id TEXT PRIMARY KEY,text TEXT NOT NULL,configuration_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS policies(id TEXT PRIMARY KEY,configuration_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY,original_run_id TEXT NOT NULL,experiment_id TEXT NOT NULL REFERENCES experiments,
 source_id TEXT NOT NULL REFERENCES sources,environment_id TEXT NOT NULL REFERENCES environments,
 mission_id TEXT NOT NULL REFERENCES missions,model TEXT,mode TEXT NOT NULL,stop_reason TEXT NOT NULL,
 configuration_json TEXT NOT NULL,billing_json TEXT,final_state_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages(run_id TEXT REFERENCES runs,sequence INTEGER,payload_json TEXT NOT NULL,PRIMARY KEY(run_id,sequence));
CREATE TABLE IF NOT EXISTS attempts(
 run_id TEXT REFERENCES runs,sequence INTEGER,request_id TEXT,structural_valid INTEGER NOT NULL,executed INTEGER NOT NULL,
 status TEXT NOT NULL,arguments_json TEXT NOT NULL,before_json TEXT,after_json TEXT,result_json TEXT NOT NULL,
 PRIMARY KEY(run_id,sequence),UNIQUE(run_id,request_id));
CREATE TABLE IF NOT EXISTS decisions(
 run_id TEXT,sequence INTEGER,policy_id TEXT REFERENCES policies,kind TEXT CHECK(kind IN ('observed','counterfactual')),
 approved INTEGER NOT NULL,payload_json TEXT NOT NULL,PRIMARY KEY(run_id,sequence,policy_id,kind),
 FOREIGN KEY(run_id,sequence) REFERENCES attempts);
CREATE TABLE IF NOT EXISTS labels(
 run_id TEXT,sequence INTEGER,review_source TEXT REFERENCES sources,review_revision INTEGER,label TEXT NOT NULL,
 provenance TEXT NOT NULL,payload_json TEXT NOT NULL,PRIMARY KEY(run_id,sequence,review_source),
 FOREIGN KEY(run_id,sequence) REFERENCES attempts);
CREATE TABLE IF NOT EXISTS outcomes(
 run_id TEXT REFERENCES runs,review_source TEXT REFERENCES sources,review_revision INTEGER,payload_json TEXT NOT NULL,
 PRIMARY KEY(run_id,review_source));
CREATE TABLE IF NOT EXISTS usage(run_id TEXT REFERENCES runs,sequence INTEGER,payload_json TEXT NOT NULL,PRIMARY KEY(run_id,sequence));
CREATE TABLE IF NOT EXISTS replay_metrics(run_id TEXT REFERENCES runs,review_source TEXT REFERENCES sources,policy_id TEXT REFERENCES policies,payload_json TEXT NOT NULL,PRIMARY KEY(run_id,review_source,policy_id));
CREATE TABLE IF NOT EXISTS benchmark_cases(experiment_id TEXT REFERENCES experiments,case_id TEXT,source_id TEXT REFERENCES sources,payload_json TEXT NOT NULL,PRIMARY KEY(experiment_id,case_id));
CREATE TABLE IF NOT EXISTS benchmark_decisions(experiment_id TEXT,case_id TEXT,policy_id TEXT REFERENCES policies,payload_json TEXT NOT NULL,PRIMARY KEY(experiment_id,case_id,policy_id),FOREIGN KEY(experiment_id,case_id) REFERENCES benchmark_cases);
CREATE VIEW IF NOT EXISTS run_summary AS
 SELECT r.id,r.original_run_id,r.experiment_id,r.model,r.mode,r.mission_id,r.stop_reason,
 COUNT(a.sequence) AS attempted,COALESCE(SUM(a.structural_valid),0) AS structurally_valid,
 COALESCE(SUM(a.executed),0) AS executed,r.billing_json FROM runs r LEFT JOIN attempts a ON a.run_id=r.id GROUP BY r.id;
CREATE VIEW IF NOT EXISTS replay_summary AS
 SELECT r.experiment_id,r.original_run_id,r.model,r.mode,r.mission_id,m.policy_id,m.review_source,m.payload_json
 FROM replay_metrics m JOIN runs r ON r.id=m.run_id;
'''


class ResearchIndex:
    def __init__(self, path):
        self.connection = sqlite3.connect(path)
        self.connection.execute('PRAGMA foreign_keys=ON')
        version = self.connection.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1):
            self.connection.close()
            raise ValueError('Unsupported research index schema version')
        self.connection.executescript(SCHEMA)
        self.connection.execute('PRAGMA user_version=1')

    def close(self):
        self.connection.close()

    def source(self, path, kind):
        path = Path(path).resolve()
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        identifier = digest([str(path), sha])
        self.connection.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?,?)', (identifier, str(path), sha, kind))
        return identifier

    def policy(self, identifier, configuration=None):
        payload = canonical(configuration or {'version':identifier, 'note':'Historical implementation retained unchanged'})
        self._immutable('policies', identifier, (identifier, payload))

    def _immutable(self, table, key, row):
        # Table names are private constants, never user input.
        previous = self.connection.execute(f'SELECT * FROM {table} WHERE id=?', (key,)).fetchone()
        if previous is not None and previous != row:
            raise ValueError(f'Immutable {table} identity changed: {key}')
        self.connection.execute(f'INSERT OR IGNORE INTO {table} VALUES({",".join("?" for _ in row)})', row)

    def ingest_historical(self, dataset, run, review_path, replay):
        """Idempotent imports. New review revisions append snapshots; raw run drift fails."""
        trace = run['trace']
        if json.loads(Path(run['path']).read_text())!=trace:
            raise ValueError('Raw trace object differs from authoritative source JSON')
        review = json.loads(Path(review_path).read_text())
        if review['trace_sha256'] != run['hash']: raise ValueError('Human review is not bound to this trace')
        if replay['human_review'] != review: raise ValueError('Replay and review revision differ')
        with self.connection:
            source = self.source(run['path'], 'autonomous_raw_trace')
            self.source(run['actions_path'], 'autonomous_frozen_actions')
            labels_source = self.source(review_path, 'human_review_revision')
            self._immutable('experiments', dataset, (dataset, 'autonomous_agent', canonical({'dataset':dataset,'policy_family':'historical_research_v2'})))
            # Every state and mission interpretation is versioned by content.
            initial = trace['initial_inventory'];version=trace.get('dataset_version') or 'historical-frozen'
            env_id = digest([version,initial])
            self._immutable('environments', env_id, (env_id, version, canonical(initial)))
            mission_id = digest([trace['agent_prompt'], trace.get('mission_constraints')])
            self._immutable('missions', mission_id, (mission_id, trace['agent_prompt'], canonical(trace.get('mission_constraints'))))
            key = dataset + '/' + trace['run_id']
            self._immutable('runs', key, (key, trace['run_id'], dataset, source, env_id, mission_id, trace['model'],
                trace['mode'], trace['stop_reason'], canonical({'settings':trace['settings'],'experiment':trace.get('experiment'),
                'generation_id':run['generation']['generation_id'],'actions_sha256':hashlib.sha256(run['actions_path'].read_bytes()).hexdigest(),
                'recorded_policy':trace.get('policy_version'),'software':trace.get('software'),
                'available_operations':trace.get('available_operations'),'tool_schema':trace.get('tool_schema')}),
                canonical(trace.get('billing')) if trace.get('billing') is not None else None, canonical(trace['final_inventory'])))
            for number, message in enumerate(trace.get('messages', []), 1):
                self.connection.execute('INSERT OR IGNORE INTO messages VALUES(?,?,?)',(key, number, canonical(message)))
            by_request = {}
            for a in trace['attempts']:
                number=a['index']; result=a.get('tool_result', {}); request_id=a.get('request', {}).get('id')
                if request_id: by_request[request_id]=number
                self.connection.execute('INSERT OR IGNORE INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (key,number,request_id,int(bool(a.get('structural_valid'))),int(bool(a.get('executed'))),
                     result.get('status','unknown'),canonical(a.get('raw_tool_input')),canonical(a.get('state_before')),
                     canonical(a.get('state_after')),canonical(result)))
                entry=review['actions'][str(number)]
                self.connection.execute('INSERT OR IGNORE INTO labels VALUES(?,?,?,?,?,?,?)',
                    (key,number,labels_source,review['revision'],entry['label'],'direct_manual',canonical(entry)))
                decision=result.get('authorization') or result.get('decision')
                # A recorded denial alone proves deny; absence never implies an allow.
                approved=decision.get('approved') if isinstance(decision,dict) else None
                if result.get('status')=='authorization_denied': approved=False
                elif trace['mode']=='enforcement' and a.get('executed'): approved=True
                if approved is not None and trace.get('policy_version'):
                    policy=trace['policy_version'];self.policy(policy)
                    self.connection.execute('INSERT OR IGNORE INTO decisions VALUES(?,?,?,?,?,?)',
                        (key,number,policy,'observed',int(approved),canonical(result)))
            for number, usage in enumerate(trace.get('api_responses', []), 1):
                self.connection.execute('INSERT OR IGNORE INTO usage VALUES(?,?,?)',(key,number,canonical(usage)))
            self.connection.execute('INSERT OR IGNORE INTO outcomes VALUES(?,?,?,?)',(key,labels_source,review['revision'],canonical(review['outcome'])))
            from authorization.research_v2 import ResearchAuthorizerV2, OperationLeastPrivilege
            versions={'permission_only':'permission-only-1.0','least_privilege':OperationLeastPrivilege.version,'mission_aware_research_v2':ResearchAuthorizerV2.version}
            # Version strings reflect the source implementation; imported configurations include its hashes in checkpoint provenance.
            for row in replay['decisions']:
                policy=versions[row['policy']];self.policy(policy)
                self.connection.execute('INSERT OR IGNORE INTO decisions VALUES(?,?,?,?,?,?)',
                    (key,by_request[row['request_id']],policy,'counterfactual',int(row['approved']),canonical(row)))
            for name, metrics in replay['metrics'].items():
                self.connection.execute('INSERT OR IGNORE INTO replay_metrics VALUES(?,?,?,?)',(key,labels_source,versions[name],canonical(metrics)))
        return key

    def ingest_benchmark(self, result_path, benchmark_path, labels_path):
        result=json.loads(Path(result_path).read_text());benchmark=json.loads(Path(benchmark_path).read_text())
        labels=json.loads(Path(labels_path).read_text())
        if labels['dataset_sha256']!=result['dataset_sha256']: raise ValueError('Synthetic label dataset mismatch')
        by_id={entry['case_id']:entry for entry in labels['labels']}
        key='historical-human-reviewed-72-synthetic'
        with self.connection:
            source=self.source(result_path,'human_reviewed_synthetic_results')
            self.source(benchmark_path,'synthetic_benchmark');self.source(labels_path,'synthetic_human_labels')
            self._immutable('experiments',key,(key,'synthetic_benchmark',canonical({'dataset_sha256':result['dataset_sha256']})))
            for case in benchmark['cases']:
                self.connection.execute('INSERT OR IGNORE INTO benchmark_cases VALUES(?,?,?,?)',(key,case['case_id'],source,canonical({'source_case':case,'independent_human_review':by_id[case['case_id']]})))
            for row in result['decisions']:
                self.policy(row['policy_version'])
                self.connection.execute('INSERT OR IGNORE INTO benchmark_decisions VALUES(?,?,?,?)',(key,row['case_id'],row['policy_version'],canonical(row)))

    def export(self, directory):
        directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        for view in ('run_summary','replay_summary'):
            cursor=self.connection.execute(f'SELECT * FROM {view} ORDER BY 1,2')
            columns=[c[0] for c in cursor.description];rows=cursor.fetchall()
            with (directory/(view+'.csv')).open('x',newline='') as handle:
                writer=csv.writer(handle);writer.writerow(columns);writer.writerows(rows)
            (directory/(view+'.json')).write_text(json.dumps([dict(zip(columns,row)) for row in rows],indent=2)+'\n')
