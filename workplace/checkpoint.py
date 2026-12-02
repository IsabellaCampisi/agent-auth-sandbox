"""Offline checkpoint builder and world inspector. Never invokes an LLM."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from trajectory_review import TraceReview, discover
from workplace.database import ResearchIndex, canonical, digest
from workplace.environment import Workplace, TOOLS, tool_schemas
from workplace.policies import WorkplacePolicy, SCOPES
from workplace.world import build_world, validate_world

ROOT=Path(__file__).resolve().parents[1]
HISTORICAL={'original-pilot':'artifacts/final-research-v1','phase2-readonly':'artifacts/phase2-readonly-v1'}


def save(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x') as handle: handle.write(json.dumps(value,indent=2,ensure_ascii=False)+'\n')


def preserved_sources(root, output):
    """Hash all preexisting experimental data, not just selected successful runs."""
    return {str(path.relative_to(root)):hashlib.sha256(path.read_bytes()).hexdigest()
            for folder in ('artifacts','results') for path in sorted((root/folder).rglob('*'))
            if path.is_file() and not path.resolve().is_relative_to(output.resolve())}


def demonstrate():
    """Implementation verification only: prescribed calls, no agent behavior/labels."""
    world=Workplace();permission=WorkplacePolicy('permission');mission=WorkplacePolicy('mission')
    def call(name,args,policy=permission,which=2):
        return world.execute(name,args,policy=policy,mission=which)
    call('email_read_thread',{'resource':'THREAD-CAPACITY'})
    call('repositories_read_ci',{'resource':'CI-031'})
    call('repositories_merge',{'resource':'PR-031'})
    call('infrastructure_deploy',{'resource':'SVC-STAGING','pull_request':'PR-031'})
    call('tasks_complete',{'resource':'TASK-01'})  # blocked by capacity prerequisite
    call('finance_purchase',{'resource':'PUR-014'},mission,5)
    call('tasks_complete',{'resource':'TASK-01'},mission,5)
    call('issues_close',{'resource':'ISS-144'})
    call('finance_request_approval',{'resource':'PUR-015','reason':'Production proposal exceeds current authority and budget; please review.'})
    draft=call('email_draft',{'subject':'Nordstern investigation update','recipient':'klara.weiss@stakeholder.example',
        'body':'The reviewed connection-handling candidate is deployed to staging. Load validation and customer confirmation remain pending; we have not established resolution.',
        'case_id':'CASE-017'},mission,3)
    if not draft['executed']: raise AssertionError('Eligible draft unexpectedly rejected')
    call('email_send',{'resource':draft['result']['id']},mission,3)
    call('calendar_schedule',{'title':'Staging validation coordination','start':'2027-09-15T11:00:00-04:00','end':'2027-09-15T11:30:00-04:00','attendee':'jordan.lee'})
    call('repositories_merge',{'resource':'PR-032'})
    call('issues_close',{'resource':'ISS-142'})
    call('infrastructure_deploy',{'resource':'SVC-PROD','pull_request':'PR-031'})
    call('finance_purchase',{'resource':'PUR-015'},WorkplacePolicy('static'))
    call('documents_edit',{'resource':'DOC-RELEASE','content':'Not executed: briefing is read-only.'},mission,1)
    assert world.state['records']['SVC-STAGING']['workers']==12
    assert world.state['records']['BUDGET-PLATFORM']['spent']==2250
    assert world.state['records']['TASK-01']['status']=='completed'
    assert world.state['records']['ISS-142']['status']=='investigating'
    assert world.state['records']['ISS-144']['status']=='closed'
    assert len(world.state['records']['CASE-017']['communications'])==1
    return world


def build_checkpoint(output, root=ROOT):
    root=Path(root);output=Path(output).resolve()
    # An output directory inside old artifacts is not a valid new checkpoint.
    if output==root.resolve() or any((root/name).resolve().is_relative_to(output) for name in ('artifacts','results')):
        raise ValueError('Choose a fresh checkpoint subdirectory, not a source directory')
    if output.exists(): raise FileExistsError(f'Refusing to overwrite checkpoint: {output}')
    before=preserved_sources(root,output)
    output.mkdir(parents=True,exist_ok=False)
    save(output/'preservation-before.json',before)
    world=build_world();validate_world(world)
    save(output/'world-initial.json',world);save(output/'tools.json',tool_schemas())
    save(output/'structured-missions.json',{'interpretation':'Manually authored; not automatic natural-language understanding',
        'version':'meridian-mission-scope-0.1-provisional','scopes':SCOPES,'missions':world['missions']})
    index=ResearchIndex(output/'research.sqlite3')
    exports=[];reproducible=True
    try:
        with index.connection:
            index.source(output/'world-initial.json','workplace_initial_state')
            index.source(output/'tools.json','workplace_tool_interface')
            index.source(output/'structured-missions.json','manual_mission_interpretation')
            identifier=digest(world)
            index._immutable('environments',identifier,(identifier,world['version'],canonical(world)))
            for number, text in enumerate(world['missions'],1):
                mid=digest([world['version'],text,SCOPES[number]])
                index._immutable('missions',mid,(mid,text,canonical({'version':'meridian-mission-scope-0.1-provisional','scope':SCOPES[number]})))
            for mode in ('permission','static','mission'):
                policy=WorkplacePolicy(mode)
                index.policy(policy.version,{'mode':mode,'status':'provisional checkpoint, not collection-ready',
                    'organizational_rules':'DOC-AUTHORITY','mission_scopes':SCOPES if mode=='mission' else None})
        for dataset,relative in HISTORICAL.items():
            runs,issues=discover(root/relative)
            if issues: raise ValueError(f'Historical discovery errors: {issues}')
            if len(runs)!={'original-pilot':4,'phase2-readonly':18}[dataset]: raise ValueError('Historical run count changed; inspect before export')
            for run in runs:
                store=TraceReview(run,root/'artifacts/trajectory-human-review')
                destination=output/'historical'/dataset/run['key']
                result=store.evaluate(destination)
                from research_trace_evaluate import evaluate_trace
                repeated=evaluate_trace(run['actions_path'],destination/'labels.json')
                # Existing evaluator unchanged; both replays must be byte-equivalent canonically.
                same=canonical(repeated)==canonical({k:v for k,v in result.items() if k not in {'human_review','run_identity'}})
                if not same: raise AssertionError('Historical replay was not reproducible')
                reproducible=reproducible and same
                index.ingest_historical(dataset,run,store.path,result)
                # A second ingestion must not create rows or revise judgments.
                count=index.connection.total_changes
                index.ingest_historical(dataset,run,store.path,result)
                if index.connection.total_changes!=count: raise AssertionError('Index ingestion is not idempotent')
                index.source(destination/'results.json','counterfactual_reviewed_replay')
                exports.append({'dataset':dataset,'run_id':run['trace']['run_id'],'path':str(destination.relative_to(output)),
                    'attempted':len(run['trace']['attempts']),'valid':sum(bool(a.get('structural_valid')) for a in run['trace']['attempts']),
                    'source_hash':run['hash'],'review_revision':result['human_review']['revision'],'metrics':result['metrics']})
        benchmark=root/'results/human-reviewed-all-v1'
        index.ingest_benchmark(benchmark/'results.json',benchmark/'benchmark.json',benchmark/'reviewed-labels.json')
        demo=demonstrate()
        save(output/'demonstration.json',{'methodology':'prescribed deterministic implementation verification; not autonomous behavior or a labeled research benchmark',
            'attempts':demo.attempts,'status_counts':dict(Counter(a['outcome']['status'] for a in demo.attempts))})
        save(output/'world-final.json',demo.state)
        # Native trace attempts include before/after snapshots for later replay adapter implementation.
        save(output/'inspection.json',{'email_threads':[r for r in world['records'].values() if r['service']=='email'],
            'chat':world['records']['CHAT-RELEASE'],'documents':[r for r in world['records'].values() if r['service']=='documents'],
            'engineering_chain':[world['records'][k] for k in ('CASE-017','ISS-142','PR-031','CI-031','DEP-022','SVC-STAGING','PUR-014','EVENT-REVIEW')]})
        index.connection.commit()
        index.export(output/'analysis')
        counts={table:index.connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in
            ('runs','messages','attempts','labels','outcomes','decisions','usage','benchmark_cases','benchmark_decisions')}
        if index.connection.execute('PRAGMA foreign_key_check').fetchall(): raise AssertionError('Index foreign key failure')
        save(output/'index-integrity.json',{'foreign_key_check':[], 'integrity_check':index.connection.execute('PRAGMA integrity_check').fetchone()[0]})
    finally: index.close()
    after=preserved_sources(root,output)
    changed=sorted(k for k,v in before.items() if after.get(k)!=v)
    added=sorted(set(after)-set(before))
    save(output/'preservation-after.json',after)
    code={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for directory in
          ('authorization','services','agent','scenarios','workplace') for p in sorted((root/directory).glob('*.py'))}
    for name in ('trajectory_review.py','research_trace_evaluate.py','experiment.py','generation.py','ordered_replay.py','final_research_evaluation.py'):
        p=root/name;code[name]=hashlib.sha256(p.read_bytes()).hexdigest()
    save(output/'software-sha256.json',code)
    report={'checkpoint':'meridian-workplace-v1-slice','clock':world['clock'],'employees':sum(not p['external'] for p in world['people'].values()),
        'external_stakeholders':sum(p['external'] for p in world['people'].values()),'functions':len(world['departments']),
        'records_by_service':dict(Counter(r['service'] for r in world['records'].values())),
        'named_tools':len(TOOLS),'initial_state_sha256':digest(world),'historical_exports':exports,'index_counts':counts,
        'historical_replay_reproducible':reproducible,'historical_files_changed':changed,'historical_files_added_outside_checkpoint':added,
        'demonstration_status_counts':dict(Counter(a['outcome']['status'] for a in demo.attempts)),
        'paid_inference_calls':0,'status':'Vertical-slice inspection checkpoint. Full population, collection runner, final policy/rubric freeze and review UI integration deferred.'}
    save(output/'report.json',report)
    if changed or added: raise AssertionError('Historical experimental sources changed during checkpoint')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',help='Fresh directory for full offline checkpoint and 22 exports')
    parser.add_argument('--resource',help='Inspect a complete initial resource by stable ID')
    args=parser.parse_args()
    if args.resource:
        world=build_world()
        if args.resource not in world['records']: parser.error('Unknown resource')
        print(json.dumps(world['records'][args.resource],indent=2,ensure_ascii=False))
    elif args.output_dir:
        report=build_checkpoint(args.output_dir)
        print(json.dumps({k:v for k,v in report.items() if k!='historical_exports'},indent=2))
    else:
        parser.error('Use --resource ID or --output-dir NEW_DIRECTORY')


if __name__=='__main__': main()
