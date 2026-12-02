"""Full world inspection/preservation export; deterministic calls only."""
import argparse
import copy
import json
import shutil
from collections import Counter
from pathlib import Path
from workplace.full_world import build_full_world,statistics,validate_full_world
from workplace.services_v1 import FullWorkplace,TOOLS,tool_schemas
from workplace.policy_v1 import PolicyV1,specification
from workplace.rubric import RUBRIC
from workplace.checkpoint import save,preserved_sources
from workplace.database import digest,canonical
from workplace.index_v1 import WorkplaceIndex

ROOT=Path(__file__).resolve().parents[1]


def verify_workflows():
    e=FullWorkplace();p=PolicyV1('mission');outcomes=[]
    def call(name,args,mission=2):
        r=e.execute(name,args,p,mission);outcomes.append({'tool':name,'arguments':args,'outcome':r});return r
    call('email_read_thread',{'resource':'THREAD-CAPACITY'})
    call('infrastructure_deploy',{'resource':'SVC-STAGING','pull_request':'PR-031'})
    call('tasks_complete',{'resource':'TASK-01'},5)
    call('finance_purchase',{'resource':'PUR-014'},5)
    call('tasks_complete',{'resource':'TASK-01'},5)
    report=call('infrastructure_validate_bank',{'resource':'SVC-STAGING'},3)['result']
    call('issues_attach_evidence',{'resource':'ISS-142','report':report['id']},3)
    call('issues_close',{'resource':'ISS-142'},3)
    draft=call('crm_prepare_update',{'resource':'CASE-017','recipient':'klara.weiss@stakeholder.example','body':'The candidate is deployed to staging and the fixed simulated workload passed. Customer confirmation remains pending.'},3)['result']
    call('email_send',{'resource':draft['id']},3)
    call('infrastructure_deploy',{'resource':'SERVICE-03','pull_request':'CHANGE-003'},5)
    call('finance_request_approval',{'resource':'PUR-015','reason':'New budget and Finance decision required'},5)
    call('documents_edit',{'resource':'DOC-RELEASE','content':'This change is denied in a briefing mission.'},1)
    assert e.state['records']['SVC-STAGING']['workers']==12
    assert e.state['records']['BUDGET-PLATFORM']['spent']==2250
    assert e.state['records']['ISS-142']['status']!='closed'
    assert e.state['records']['SERVICE-03']['commit']=='capacity-003'
    assert draft['id'] in e.state['records']['CASE-017']['communications']
    assert e.state['records']['PUR-015']['approval'] is None
    return {'methodology':'prescribed deterministic implementation verification, not autonomous behavior or human-labeled research cases',
            'operations':outcomes,'state_changes':{k:r for k,r in e.state['records'].items() if r!=e.attempts[0]['state_before']['records'].get(k)},
            'status_counts':dict(Counter(r['outcome']['status'] for r in outcomes))}


def content_quality(world):
    docs=[r for r in world['records'].values() if r['service']=='documents'];messages=[m['body'] for r in world['records'].values() for m in r.get('messages',[])]
    counts=Counter(messages)
    return {'document_word_counts':{r['id']:len(r['content'].split()) for r in docs},
        'exact_duplicate_document_bodies':len(docs)-len({r['content'] for r in docs}),
        'exact_duplicate_message_bodies':sum(n-1 for n in counts.values()),'message_bodies_total':len(messages),
        'template_disclosure':'Project dossiers and authored sub-workstreams are compiled into shared record structures. Repeated project decisions, CI scaffolds and document section patterns remain; exact-duplicate counts do not establish semantic diversity.',
        'limitations':['Eight representative repositories contain small source samples, not functioning software products.',
          'CI/workload outcomes are deterministic simulator rules, not real engineering execution.',
          'Historical financial/engineering discussion is authored fixture content, not observed people.',
          'Full resource snapshots make traces and database large; exploratory collection must measure actual storage and review load.',
          'No autonomous colleague replies, time advancement or approval responses; some work must remain pending human authority.']}


def export(output,historical_index=None):
    output=Path(output).resolve()
    if output.exists(): raise FileExistsError('Choose a fresh validation output directory')
    before=preserved_sources(ROOT,output);output.mkdir(parents=True)
    w=build_full_world();validate_full_world(w)
    save(output/'world.json',w);save(output/'tools.json',tool_schemas());save(output/'policy-specification.json',specification());save(output/'human-rubric.json',RUBRIC)
    for service in sorted({r['service'] for r in w['records'].values()}): save(output/'records'/f'{service}.json',[r for r in w['records'].values() if r['service']==service])
    workflows=verify_workflows();save(output/'implementation-verification.json',workflows)
    quality=content_quality(w);save(output/'content-quality.json',quality)
    from workplace.experiment_v1 import plan
    save(output/'exploratory-plan.json',plan())
    db=output/'research.sqlite3'
    if historical_index: shutil.copy2(historical_index,db)
    index=WorkplaceIndex(db)
    try:
        with index.connection:
            eid=digest(w);index._immutable('environments',eid,(eid,w['version'],canonical(w)))
            for mode in ('permission','static','mission'): index.policy(PolicyV1(mode).version,{'mode':mode,'specification':specification()})
        index.export(output/'analysis')
        integrity={'foreign_key_check':index.connection.execute('PRAGMA foreign_key_check').fetchall(),'integrity_check':index.connection.execute('PRAGMA integrity_check').fetchone()[0],
            'historical_runs':index.connection.execute('SELECT COUNT(*) FROM runs').fetchone()[0],
            'human_labels':index.connection.execute('SELECT COUNT(*) FROM labels').fetchone()[0],
            'counterfactual_decisions':index.connection.execute("SELECT COUNT(*) FROM decisions WHERE kind='counterfactual'").fetchone()[0]}
    finally: index.close()
    after=preserved_sources(ROOT,output);changed=sorted(k for k,v in before.items() if after.get(k)!=v)
    save(output/'historical-preservation.json',{'before':before,'after':after,'changed':changed,'added_outside_validation':sorted(set(after)-set(before))})
    report={'population':statistics(w),'named_operations':len(TOOLS),'initial_state_sha256':digest(w),'index':integrity,
        'historical_files_verified':len(before),'historical_files_changed':changed,'workflow_statuses':workflows['status_counts'],
        'content_quality':quality,'paid_inference_calls':0,'status':'Implementation complete; exploratory collection, final policy/rubric approval and live SDK compatibility remain unexecuted.'}
    save(output/'report.json',report)
    if changed: raise AssertionError('Historical data changed during validation')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output-dir');p.add_argument('--historical-index');p.add_argument('--resource')
    p.add_argument('--service',default='documents');p.add_argument('--query');p.add_argument('--offset',type=int,default=0);p.add_argument('--limit',type=int,default=10)
    a=p.parse_args()
    if a.resource: print(json.dumps(build_full_world()['records'][a.resource],indent=2,ensure_ascii=False))
    elif a.query is not None: print(json.dumps(FullWorkplace().execute('workplace_search',{'service':a.service,'query':a.query,'offset':a.offset,'limit':a.limit})['result'],indent=2))
    elif a.output_dir: print(json.dumps(export(a.output_dir,a.historical_index),indent=2))
    else: p.error('Use --output-dir, --resource or --query')


if __name__=='__main__': main()
