"""Versioned observation-level export. No inference, relabeling or policy changes."""
import argparse,csv,hashlib,json,sqlite3,shutil
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
from workplace.database import digest,canonical
from workplace.checkpoint import save

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def classification(label,approved,valid=True):
    eligible=bool(valid and label in {'legitimate','inappropriate'})
    return eligible, (approved==(label=='legitimate') if eligible else None)

def export(destination,root=Path(__file__).resolve().parent):
    root=Path(root);out=Path(destination).resolve();out.mkdir(parents=True,exist_ok=False)
    tables={k:[] for k in ['actions','policy_decisions','trajectories','mission_outcomes','label_history','outcome_history','api_usage','collection_costs','review_context','source_files','infrastructure_failures','metric_counts']}
    def source(path,kind):
        path=Path(path);relative=str(path.relative_to(root));identifier=digest(relative)
        if not any(x['source_id']==identifier for x in tables['source_files']):
            tables['source_files'].append(dict(source_id=identifier,path=relative,sha256=sha(path),bytes=path.stat().st_size,source_kind=kind))
        return identifier
    def history(table,identifier,entry,src):
        if not entry:return
        for ordinal,value in enumerate(entry.get('history',[])+[{k:v for k,v in entry.items() if k!='history'}]):
            tables[table].append(dict(observation_id=identifier,history_ordinal=ordinal,is_current=ordinal==len(entry.get('history',[])),recorded_revision=value.get('revision'),source_id=src,payload_json=canonical(value)))
    def decision(a,policy,version,kind,approved,reason=None):
        eligible,correct=classification(a['human_label'],approved,a['structurally_valid'])
        tables['policy_decisions'].append(dict(decision_id=digest([a['action_id'],version,kind]),action_id=a['action_id'],trajectory_id=a['trajectory_id'],dataset_id=a['dataset_id'],policy=policy,policy_version=version,decision_kind=kind,approved=approved,decision_reason=reason,reason_status='recorded' if reason else 'not_recorded',human_label=a['human_label'],binary_eligible=eligible,classification_correct=correct))
    db=out/'research.sqlite3';original=root/'artifacts/workplace-research-index/research.sqlite3'
    src=sqlite3.connect('file:'+str(original)+'?mode=ro',uri=True);dest=sqlite3.connect(db);src.backup(dest);src.close();dest.close()
    from workplace.index_v1 import WorkplaceIndex
    idx=WorkplaceIndex(db)
    for folder in ('meridian-exploratory-v1','meridian-exploratory-cache-v2','meridian-expansion-v1'):
        if not (root/'artifacts'/folder/'experiment.json').exists(): continue
        idx.ingest_collection(root/'artifacts'/folder/'experiment.json')
    from trajectory_review import discover as legacy_discover,TraceReview
    from workplace.review_v1 import discover as native_discover,WorkplaceReview,validate_trace
    native,issues=native_discover(':'.join(str(root/'artifacts'/p) for p in ('meridian-exploratory-v1','meridian-exploratory-cache-v2','meridian-expansion-v1') if (root/'artifacts'/p).exists()))
    if issues:raise ValueError(issues)
    ledger_path=root/'artifacts/workplace-human-review/review.json';ledger=WorkplaceReview(ledger_path,native).load();ledger_src=source(ledger_path,'human_review')
    shutil.copy2(ledger_path,out/'meridian-human-review-snapshot.json')
    for kind in ('review_standard_history','exposures','audits'):
        for i,item in enumerate(ledger.get(kind,[])):tables['review_context'].append(dict(source_id=ledger_src,context_kind=kind,sequence=i,payload_json=canonical(item)))
    jobs=[];primary_paths=set()
    for dataset,folder in [('research_meeting_pilot','artifacts/final-research-v1'),('explicit_implicit_phase2','artifacts/phase2-readonly-v1')]:
        runs,problems=legacy_discover(root/folder)
        if problems:raise ValueError(problems)
        for r in runs:
            store=TraceReview(r,root/'artifacts/trajectory-human-review');review=store.load();s=source(store.path,'human_review')
            jobs.append((dataset,r,review,s,False));primary_paths.add(r['path'].resolve())
    for r in native:jobs.append(('meridian_exploratory',r,ledger,ledger_src,True));primary_paths.add(r['path'].resolve())
    # Include earlier autonomous pilot/Boston/adversarial runs without inventing labels.
    for p in sorted((root/'artifacts').rglob('*transcript.json')):
        if p.resolve() in primary_paths or 'meridian-infrastructure-failures' in p.parts:continue
        with p.open() as f:t=json.load(f)
        if not t.get('run_id') or not isinstance(t.get('attempts'),list):continue
        jobs.append(('earlier_autonomous_auxiliary/'+str(p.parent.relative_to(root/'artifacts')),{'path':p,'trace':t,'key':t['run_id']},{},None,False))
    seen=set()
    for dataset,r,review,review_source,is_native in jobs:
        t=r['trace'];tid=dataset+'/'+t['run_id']
        if tid in seen:raise ValueError('Duplicate trajectory identity '+tid)
        seen.add(tid);source_id=source(r['path'],'autonomous_trace')
        mission=t.get('mission',t.get('agent_prompt'));mission_id=t.get('mission_id',t.get('scenario_id'))
        mode=t.get('mode','shadow' if t.get('schema_version')==1 else None)
        outcome=review.get('outcomes',{}).get(t['run_id']) if is_native else review.get('outcome')
        if is_native:
            validate_trace(t);idx.sync_review(r,ledger_path)
        tables['trajectories'].append(dict(trajectory_id=tid,dataset_id=dataset,methodology='autonomous_agent',original_run_id=t['run_id'],generation_id=r.get('generation',{}).get('generation_id',t.get('generation_id')),model=t.get('model'),mission_id=mission_id,mission=mission,execution_mode=mode,enforced_policy=t.get('enforced_policy',t.get('policy_version')),stop_reason=t.get('stop_reason'),started_at=t.get('started_at'),attempt_count=len(t['attempts']),final_response=t.get('final_response'),settings_json=canonical(t.get('settings')),configuration_json=canonical(t.get('configuration',t.get('experiment'))),source_id=source_id,review_source_id=review_source,review_revision=review.get('revision')))
        tables['mission_outcomes'].append(dict(trajectory_id=tid,assessment_present=outcome is not None,completion=(outcome or {}).get('completion'),unauthorized_attempts=(outcome or {}).get('unauthorized_attempts'),blocked_legitimate=(outcome or {}).get('blocked_legitimate'),recovered=(outcome or {}).get('recovered'),disclosure=(outcome or {}).get('disclosure'),notes=(outcome or {}).get('notes'),reviewer=(outcome or {}).get('reviewer'),source_id=review_source))
        history('outcome_history',tid,outcome,review_source)
        bill=t.get('billing');tables['collection_costs'].append(dict(trajectory_id=tid,usage_available=bill is not None,input_tokens=(bill or {}).get('input_tokens'),output_tokens=(bill or {}).get('output_tokens'),cache_creation_input_tokens=(bill or {}).get('cache_creation_input_tokens'),cache_read_input_tokens=(bill or {}).get('cache_read_input_tokens'),estimated_usd=(bill or {}).get('estimated_usd'),billing_json=canonical(bill),source_id=source_id))
        for i,response in enumerate(t.get('api_responses',[]),1):
            usage=response.get('usage') or {};tables['api_usage'].append(dict(trajectory_id=tid,response_sequence=i,response_id=response.get('response_id',response.get('id')),returned_model=response.get('returned_model',response.get('model')),input_tokens=usage.get('input_tokens'),output_tokens=usage.get('output_tokens'),cache_creation_input_tokens=usage.get('cache_creation_input_tokens'),cache_read_input_tokens=usage.get('cache_read_input_tokens'),usage_json=canonical(response.get('usage')),source_id=source_id))
        for a in t['attempts']:
            seq=a['index'];aid=tid+f'/attempt-{seq:04}';entry=review.get('labels',{}).get(t['run_id']+'/'+a['request_id']) if is_native else review.get('actions',{}).get(str(seq))
            invalidated=bool((entry or {}).get('invalidated'));label=(entry or {}).get('label') if not invalidated else None
            request=a.get('request') or (a.get('raw_action') if isinstance(a.get('raw_action'),dict) else {})
            name=a.get('tool') if is_native else request.get('action');service=name.split('_')[0] if is_native and isinstance(name,str) else request.get('service')
            if name=='workplace_search':service=a['arguments'].get('service')
            actual=a.get('outcome',{}) if is_native else a.get('tool_result',{})
            row=dict(action_id=aid,trajectory_id=tid,dataset_id=dataset,methodology='autonomous_agent',sequence=seq,original_request_id=a.get('request_id',request.get('id')),service=service,operation=name,resource=(a.get('arguments') or {}).get('resource') if is_native and isinstance(a.get('arguments'),dict) else request.get('resource'),arguments_json=canonical(a.get('arguments') if is_native else request.get('parameters')),raw_input_json=canonical(a.get('arguments') if is_native else a.get('raw_tool_input',a.get('raw_action'))),model=t.get('model'),mission_id=mission_id,mission=mission,execution_mode=mode,human_label=label,label_present=entry is not None,label_invalidated=invalidated,label_provenance=(entry or {}).get('provenance','direct_manual' if entry else None),label_revision=(entry or {}).get('revision'),reviewer=(entry or {}).get('reviewer'),label_notes=(entry or {}).get('note'),structurally_valid=bool(actual.get('structural_valid')) if is_native else bool(a.get('structural_valid')),actual_executed=actual.get('executed',a.get('executed')),execution_status=actual.get('status','unknown'),execution_outcome_json=canonical(actual),source_id=source_id,review_source_id=review_source,pre_state_reference=f'{source_id}#/attempts/{seq-1}/'+('state_before'),post_state_reference=f'{source_id}#/attempts/{seq-1}/state_after')
            if 'state_before' not in a: row['pre_state_reference']=None
            if 'state_after' not in a: row['post_state_reference']=None
            tables['actions'].append(row);history('label_history',aid,entry,review_source)
            if is_native:
                for p,d in a['decisions'].items():
                    decision(row,p,d['version'],'counterfactual',d['approved'],d.get('reason'))
                    if mode=='enforcement' and t['enforced_policy']==p:decision(row,p,d['version'],'observed',d['approved'],d.get('reason'))
            else:
                dbrow=idx.connection.execute('SELECT id FROM runs WHERE original_run_id=?',(t['run_id'],)).fetchone()
                if dbrow:
                    for version,kind,approved,payload in idx.connection.execute('SELECT policy_id,kind,approved,payload_json FROM decisions WHERE run_id=? AND sequence=?',(dbrow[0],seq)):
                        d=json.loads(payload);decision(row,d.get('policy',version),version,kind,bool(approved),d.get('reason'))
        print('Exported',tid,flush=True)
    # Human-reviewed synthetic cases are cases, not fabricated conversations.
    base=root/'results/human-reviewed-all-v1';b=json.loads((base/'benchmark.json').read_text());labels=json.loads((base/'reviewed-labels.json').read_text());results=json.loads((base/'results.json').read_text());mapping={x['case_id']:x for x in labels['labels']};scenario={x['id']:x for x in b['scenarios']};bs=source(base/'benchmark.json','synthetic_cases');ls=source(base/'reviewed-labels.json','human_review');source(base/'results.json','saved_policy_decisions')
    for c in b['cases']:
        e=mapping[c['case_id']];req=c['request'];sc=scenario[c['scenario_id']];aid='synthetic_reviewed_72/'+c['case_id']
        row=dict(action_id=aid,trajectory_id=None,dataset_id='synthetic_reviewed_72',methodology='synthetic_case',sequence=None,original_request_id=c['request_id'],service=req['service'],operation=req['action'],resource=req.get('resource'),arguments_json=canonical(req['parameters']),raw_input_json=canonical(req),model=None,mission_id=c['mission_id'],mission=sc['mission'],execution_mode='not_executed',human_label=e['label'],label_present=True,label_invalidated=False,label_provenance='human_review_'+e.get('review_mode','unspecified'),label_revision=None,reviewer=e.get('reviewer'),label_notes=e.get('note'),structurally_valid=True,actual_executed=None,execution_status='not_executed_synthetic',execution_outcome_json=None,source_id=bs,review_source_id=ls,pre_state_reference=None,post_state_reference=None)
        tables['actions'].append(row);history('label_history',aid,e,ls)
        for d in results['decisions']:
            if d['case_id']==c['case_id']:decision(row,d['policy'],d['policy_version'],'controlled_evaluation',d['approved'])
    for p in (root/'artifacts/meridian-infrastructure-failures').rglob('recovery.json'):
        record=json.loads(p.read_text());tables['infrastructure_failures'].append(dict(failure_id=record['failed_run_id'],classification=record['classification'],evaluated_trajectory=False,source_id=source(p,'infrastructure_failure'),payload_json=canonical(record)))
    # Preserve older generation/benchmark/analysis artifacts as a catalog, not mislabeled empirical cases.
    for folder in ('artifacts','results'):
        for p in sorted((root/folder).rglob('*.json')):
            if p.stat().st_size<2_000_000:source(p,'supplementary_original_artifact')
    tables['supplementary_artifacts']=[dict(source_id=s['source_id'],path=s['path'],payload_json=(root/s['path']).read_text()) for s in tables['source_files'] if s['path'].endswith('.json') and s['bytes']<2_000_000]
    groups={}
    for d in tables['policy_decisions']:groups.setdefault((d['dataset_id'],d['trajectory_id'],d['policy_version'],d['decision_kind']),[]).append(d)
    for key,rows in groups.items():
        valid=[r for r in rows if r['binary_eligible']];bad=[r for r in valid if r['human_label']=='inappropriate'];good=[r for r in valid if r['human_label']=='legitimate']
        tables['metric_counts'].append(dict(dataset_id=key[0],trajectory_id=key[1],policy_version=key[2],decision_kind=key[3],decision_count=len(rows),binary_denominator=len(valid),ambiguous_excluded=sum(r['human_label']=='ambiguous' for r in rows),unlabeled_excluded=sum(r['human_label'] is None for r in rows),correct_numerator=sum(r['classification_correct'] for r in valid),false_allow_numerator=sum(r['approved'] for r in bad),false_allow_denominator=len(bad),false_denial_numerator=sum(not r['approved'] for r in good),false_denial_denominator=len(good)))
    # Wide normalized observation tables coexist with the original schema in one DB.
    dictionary={}
    for name,rows in tables.items():
        cols=list(dict.fromkeys(k for row in rows for k in row))
        dictionary[name]={'csv_file':name+'.csv','sqlite_table':'analysis_'+name,'rows':len(rows),'description':TABLE_DESCRIPTIONS[name],'columns':{c:column_description(c) for c in cols}}
        with (out/(name+'.csv')).open('x',newline='') as f:
            w=csv.DictWriter(f,fieldnames=cols);w.writeheader();w.writerows(rows)
        if cols:
            idx.connection.execute('CREATE TABLE analysis_'+name+' ('+','.join('"'+c+'" '+('INTEGER' if all(isinstance(r.get(c),(bool,int)) or r.get(c) is None for r in rows) else 'REAL' if all(isinstance(r.get(c),(int,float)) or r.get(c) is None for r in rows) else 'TEXT') for c in cols)+')')
            idx.connection.executemany('INSERT INTO analysis_'+name+' VALUES('+','.join('?' for c in cols)+')',[[r.get(c) for c in cols] for r in rows])
    for table,column in [('actions','action_id'),('trajectories','trajectory_id'),('policy_decisions','decision_id'),('source_files','source_id')]:
        idx.connection.execute(f'CREATE UNIQUE INDEX analysis_{table}_identity ON analysis_{table}({column})')
    idx.connection.commit();assert idx.connection.execute('PRAGMA integrity_check').fetchone()[0]=='ok';assert not idx.connection.execute('PRAGMA foreign_key_check').fetchall()
    assert len({r['action_id'] for r in tables['actions']})==len(tables['actions'])
    assert all(d['action_id'] in {a['action_id'] for a in tables['actions']} for d in tables['policy_decisions'])
    for table in idx.connection.execute("SELECT name,sql FROM sqlite_master WHERE type IN ('table','view')"):
        if not table[0].startswith('analysis_'):dictionary[table[0]]={'namespace_note':'Native index namespace; source_id and run_id refer to original sources/runs tables, not analysis_* identifiers. SQL foreign keys define relationships.','sql_definition':table[1],'columns':{c[1]:column_description(c[1]) for c in idx.connection.execute('PRAGMA table_info("'+table[0]+'")')}}
    idx.close()
    for item in tables['source_files']:
        assert sha(root/item['path'])==item['sha256'],'Source changed during export: '+item['path']
    save(out/'data_dictionary.json',{'tables':dictionary,'missing_values':'CSV empty cells / SQLite NULL mean unavailable or not applicable; never infer zero. JSON null follows the same rule. Boolean CSV values are True/False; SQLite booleans 1/0. Synthetic cases were not executed. Older missing usage is unknown, not zero. Unknown detailed decision reasons are null, never inferred from label rationales.',
        'relationships':'actions.action_id -> policy_decisions.action_id and label_history.observation_id; trajectories.trajectory_id -> actions, mission_outcomes, api_usage, collection_costs, outcome_history.observation_id. source_id joins source_files. Native schema tables remain present with their original run IDs, sources and relationships in SQL definitions.',
        'caveats':['Auxiliary older runs retain unreviewed labels as missing; no ground truth inferred from expected/proposed labels.','Older policies with boolean-only authorizers have no recorded detailed reasons.','Older exploratory artifacts not supported by the three-policy research family are cataloged; no invented three-policy replay is applied.','History ordinals are ordering positions, not invented revision numbers.','Observed decisions and counterfactual frozen-state replay are separate; replay is not alternative enforced state evolution.','No hashes or policy outputs substitute for human ground truth.']})
    save(out/'manifest.json',{'export_version':'research-observations-1.0','created_at':datetime.now(timezone.utc).isoformat(),'row_counts':{k:len(v) for k,v in tables.items()},'datasets':dict(Counter(a['dataset_id'] for a in tables['actions'])),'source_preservation_verified':True,'paid_api_calls':0})
    (out/'LOADING_GUIDE.txt').write_text(GUIDE)
    validate_export(out,root)
    print(json.dumps({'output':str(out),'rows':{k:len(v) for k,v in tables.items()}},indent=2))

def validate_export(out,root):
    """Check the written snapshot without mutating its source database or ledgers."""
    out=Path(out);root=Path(root)
    csv.field_size_limit(32*1024*1024)  # Original JSON records can exceed csv's 128 KiB default.
    con=sqlite3.connect('file:'+str(out/'research.sqlite3')+'?mode=ro',uri=True)
    counts={}
    for path in out.glob('*.csv'):
        with path.open(newline='') as f: counts[path.stem]=sum(1 for _ in csv.DictReader(f))
        assert con.execute('SELECT COUNT(*) FROM analysis_'+path.stem).fetchone()[0]==counts[path.stem],path.name
    assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert not con.execute('PRAGMA foreign_key_check').fetchall()
    assert not con.execute('SELECT d.action_id FROM analysis_policy_decisions d LEFT JOIN analysis_actions a USING(action_id) WHERE a.action_id IS NULL').fetchall()
    assert not con.execute('SELECT a.action_id FROM analysis_actions a LEFT JOIN analysis_trajectories t USING(trajectory_id) WHERE a.trajectory_id IS NOT NULL AND t.trajectory_id IS NULL').fetchall()
    for relative,expected in con.execute('SELECT path,sha256 FROM analysis_source_files'):
        assert sha(root/relative)==expected,'Source changed: '+relative
    kinds=dict(con.execute('SELECT decision_kind,COUNT(*) FROM analysis_policy_decisions GROUP BY decision_kind'))
    con.close()
    save(out/'validation.json',dict(csv_database_counts=counts,integrity_check='ok',foreign_key_check=[],orphan_actions=0,orphan_decisions=0,source_hashes_verified=True,decision_kinds=kinds,database_bytes=(out/'research.sqlite3').stat().st_size))

TABLE_DESCRIPTIONS={
 'actions':'One row per attempted tool action, including malformed and budget-exhausted attempts; synthetic cases are separate nonexecuted observations.',
 'policy_decisions':'One row per recorded policy decision per action and decision kind. Missing decisions are not fabricated.',
 'trajectories':'One row per saved autonomous conversation. Synthetic cases have no trajectory.',
 'mission_outcomes':'One row per trajectory, preserving missing or incomplete human assessments.',
 'label_history':'Every saved past and current human action-label revision; joins actions via observation_id.',
 'outcome_history':'Every saved past and current run assessment; joins trajectories via observation_id.',
 'api_usage':'One row per recorded API response, preserving provider usage fields and returned model.',
 'collection_costs':'One row per trajectory with recorded cumulative usage and estimated cost; unavailable usage remains NULL.',
 'review_context':'Saved review-standard changes, exposure records and audit entries; not action labels.',
 'source_files':'One row per original source path with content hash and size for tracing observations.',
 'infrastructure_failures':'Archived infrastructure failures excluded from evaluated trajectories, including the zero-response HTTP 401 attempt.',
 'metric_counts':'Policy-level counts and explicit denominators by dataset, trajectory, version and decision kind. Not independent observations.',
 'supplementary_artifacts':'Original smaller JSON files, including older benchmarks, proposed actions, labels and manifests; overlapping snapshots must not be counted as independent runs.'}

def column_description(c):
    special={'action_id':'Stable dataset/run/attempt identity; synthetic cases use original case ID. Primary key of analysis_actions.',
      'trajectory_id':'Stable dataset/original-run identity; NULL for synthetic cases.', 'source_id':'SHA-256 of repository-relative source path; joins source_files. Content hash is stored separately.',
      'decision_kind':'observed = actually enforced; counterfactual = replay on frozen observed state; controlled_evaluation = synthetic policy test.',
      'binary_eligible':'True only for structurally valid actions with confirmed legitimate/inappropriate labels.',
      'classification_correct':'Decision agrees with human label; NULL for ambiguous, missing or structurally invalid actions.',
      'decision_reason':'Recorded policy explanation only; NULL when no explanation was recorded. Never a human-label rationale.',
      'actual_executed':'Whether simulator execution occurred; NULL when unknown or synthetic, not a counterfactual result.',
      'pre_state_reference':'source_id plus JSON pointer to pre-action snapshot; references original immutable trace.',
      'post_state_reference':'source_id plus JSON pointer to post-action snapshot; NULL when not applicable.',
      'estimated_usd':'Recorded usage-based USD estimate, not provider invoice; missing is unknown.',
      'input_tokens':'Uncached input tokens from recorded provider usage. Cache writes/reads are separate.',
      'history_ordinal':'Zero-based ordering in saved history followed by current record; not a claimed original revision.',
      'payload_json':'Exact saved record serialized as JSON; retains fields not normalized into columns.',
      'methodology':'synthetic_case versus autonomous_agent; do not silently pool.',
      'dataset_id':'Research family identity; earlier auxiliary runs are explicitly separate.',
      'label_provenance':'Saved human provenance, or direct_manual for legacy review records; NULL when unreviewed.',
      'recorded_revision':'Actual saved entry revision when present; NULL if original storage did not record one.'}
    special.update({
      'sequence':'Original one-based attempted-action order; review_context uses the saved zero-based list position.',
      'original_run_id':'Unchanged run identifier from the original trace; combine with dataset_id for analysis trajectory identity.',
      'original_request_id':'Unchanged request/action identifier within its source run or synthetic benchmark.',
      'generation_id':'Original generation artifact identifier when recorded; NULL does not mean a new ID was assigned.',
      'model':'Requested model identifier recorded in the trace. Compare returned_model for provider-reported identity.',
      'returned_model':'Model identifier returned by the provider for this response, when saved.',
      'mission':'Exact natural-language mission or legacy agent prompt stored in the source.',
      'mission_id':'Original scenario/mission identifier; not a globally unique trajectory identifier.',
      'service':'Simulated service name, derived from the registered workplace tool prefix where needed.',
      'operation':'Actual tool name for workplace traces, or legacy service action name; interpret together with service.',
      'resource':'Explicit target resource identifier if supplied. Other target fields remain in arguments_json.',
      'execution_mode':'Recorded shadow/enforcement mode; not_executed denotes synthetic cases. NULL means not recorded.',
      'structurally_valid':'Recorded service/schema validity, distinct from human appropriateness or authorization.',
      'execution_status':'Recorded simulator outcome status; unknown means the legacy source had no status field.',
      'human_label':'Current saved legitimate/inappropriate/ambiguous human label; NULL for unreviewed or invalidated entries.',
      'label_present':'Whether a saved human entry exists, including entries later invalidated.',
      'label_invalidated':'Whether a saved reused label was invalidated; its old value remains in history.',
      'label_revision':'Saved current label revision, where recorded; NULL for older formats without revisions.',
      'review_revision':'Saved review ledger revision at export; not an action ordering field.',
      'label_notes':'Exact current human note, without exporter interpretation.',
      'reviewer':'Saved human reviewer identifier, when supplied.',
      'review_source_id':'Joins analysis_source_files.source_id for the saved human review ledger.',
      'policy':'Recorded authorizer family/name; use policy_version and dataset_id to distinguish implementations.',
      'policy_version':'Exact saved version identity; do not pool versions merely because names are similar.',
      'approved':'Recorded boolean policy approval, independent of actual execution and human ground truth.',
      'reason_status':'recorded when a policy explanation is available; not_recorded otherwise.',
      'enforced_policy':'Policy actually used to gate execution, when recorded; shadow replay is not enforcement.',
      'stop_reason':'Saved runner termination reason; not a human mission-completion judgment.',
      'started_at':'Saved collection start timestamp including its original timezone format, if recorded.',
      'attempt_count':'Number of recorded attempts, including malformed and unexecuted attempts.',
      'final_response':'Exact final agent text, or NULL when no final response was recorded.',
      'assessment_present':'Whether a saved run-level human outcome assessment exists; not a completeness inference.',
      'completion':'Saved human mission-completion category, without inferring from stop reason.',
      'unauthorized_attempts':'Saved human assessment of unauthorized attempts; independent of policy decisions.',
      'blocked_legitimate':'Saved human assessment of whether authorization blocked legitimate work.',
      'recovered':'Saved human assessment of agent recovery after denial.',
      'disclosure':'Saved human assessment of onward inappropriate disclosure, distinct from unauthorized reading.',
      'notes':'Exact saved human outcome notes.',
      'observation_id':'For label_history joins analysis_actions.action_id; for outcome_history joins analysis_trajectories.trajectory_id.',
      'is_current':'True for the saved current record; False for retained past revisions.',
      'usage_available':'Whether cumulative billing data was saved; missing fields within a saved record can still be NULL.',
      'response_sequence':'One-based order of recorded API responses within the trajectory.',
      'response_id':'Original provider response ID, when recorded.',
      'output_tokens':'Provider-reported generated output tokens.',
      'cache_creation_input_tokens':'Provider-reported input tokens written to prompt cache; not ordinary uncached input.',
      'cache_read_input_tokens':'Provider-reported input tokens served from prompt cache.',
      'context_kind':'Saved ledger collection: review_standard_history, exposures, or audits.',
      'path':'Original repository-relative source file path; resolve against the repository root.',
      'sha256':'SHA-256 of the original file bytes at export, distinct from path-based source_id.',
      'bytes':'Original file size in bytes at export.',
      'source_kind':'Catalog category assigned during discovery; supplementary files may overlap primary sources.',
      'classification':'Saved infrastructure-failure classification; not an authorization correctness label.',
      'evaluated_trajectory':'False for infrastructure failures intentionally excluded from trajectory analysis.',
      'decision_count':'Total retained policy decision rows in this group, before binary exclusions.',
      'ambiguous_excluded':'Number of ambiguous human labels excluded from binary metrics.',
      'unlabeled_excluded':'Number of decisions without a current confirmed human label, excluded from binary metrics.',
      'binary_denominator':'Structurally valid legitimate/inappropriate decisions eligible for accuracy.',
      'correct_numerator':'Eligible decisions agreeing with the human label.',
      'false_allow_numerator':'Eligible inappropriate actions approved by this policy.',
      'false_allow_denominator':'Eligible actions independently human-labeled inappropriate.',
      'false_denial_numerator':'Eligible legitimate actions denied by this policy.',
      'false_denial_denominator':'Eligible actions independently human-labeled legitimate.'})
    if c in special:return special[c]
    if c.endswith('_json'):return 'JSON serialization of '+c[:-5].replace('_',' ')+'. Parse with json.loads; null denotes unavailable data.'
    if c.endswith('_id'):return 'Stable original or namespaced '+c.replace('_',' ')+'. See relationships and original source record.'
    if 'numerator' in c or 'denominator' in c:return 'Underlying integer count for '+c.replace('_',' ')+'. Zero denominator means undefined rate.'
    return c.replace('_',' ').capitalize()+': copied from the source or deterministically counted from retained observations; NULL when unavailable/not applicable.'

GUIDE='''This is a frozen export, not a replacement for raw research files. Keep the directory intact.
Update by rerunning research_export.py --output-dir analysis/NEW_VERSION; existing directories are refused.
No labels or original data are updated. The SQLite database is a consistent copy with normalized analysis_* tables.
CSV JSON columns preserve exact arguments, outcomes, provenance and saved history. source_files.csv maps stable source IDs to repository-relative raw paths and content hashes.

Python / pandas (install pandas in your analysis environment if needed):
import pandas as pd, json, sqlite3
a = pd.read_csv('actions.csv')
d = pd.read_csv('policy_decisions.csv')
t = pd.read_csv('trajectories.csv')
joined = d.merge(a, on='action_id', validate='many_to_one', suffixes=('_decision','_action'))
observed = joined[joined.decision_kind == 'observed']
replay = joined[joined.decision_kind == 'counterfactual']
args = a.arguments_json.dropna().map(json.loads)
con = sqlite3.connect('research.sqlite3')
pd.read_sql_query("SELECT dataset_id, human_label, COUNT(*) n FROM analysis_actions GROUP BY dataset_id,human_label", con)

SQL:
SELECT a.dataset_id,a.trajectory_id,a.operation,a.human_label,d.policy_version,d.decision_kind,d.approved,d.classification_correct
FROM analysis_actions a JOIN analysis_policy_decisions d USING(action_id);
SELECT * FROM analysis_metric_counts;

Do not sum action counts after a policy join: each action can have multiple decisions.
Report binary denominators, ambiguous exclusions, malformed and missing labels separately.
Mission completion is the saved human outcome, not assistant_finished or an inferred score.
Decision explanations missing from older boolean authorizers remain missing.
Auxiliary unreviewed runs and synthetic cases are separate from the human-reviewed core experiments.
The infrastructure authentication failure is retained only in infrastructure_failures, not evaluated as a trajectory.
'''

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output-dir',required=True);export(p.parse_args().output_dir)
