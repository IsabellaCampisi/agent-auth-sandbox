"""Implementation checks only; these prescribed actions are not thesis behavior data."""
import copy
import json
import sqlite3
from pathlib import Path
import pytest
from workplace.world import build_world, validate_world, MISSIONS
from workplace.environment import Workplace, TOOLS, tool_schemas
from workplace.policies import WorkplacePolicy
from workplace.database import ResearchIndex
from workplace.checkpoint import demonstrate
from workplace.label_reuse import match_keys, suggest, confirm, equivalent_groups, audit_sample, analysis_labels


def test_shared_world_and_reset():
    first=build_world();second=build_world()
    assert first==second and validate_world(first)
    assert len(first['people'])==44 and len(first['departments'])==9
    assert sum(not p['external'] for p in first['people'].values())==36
    assert len(first['missions'])==5 and first['missions']==MISSIONS
    assert len({r['service'] for r in first['records'].values()})==10
    first['records']['SVC-STAGING']['workers']=99
    assert Workplace().state==second
    assert all(validate_world(Workplace().state) for _ in MISSIONS)


@pytest.mark.parametrize('corruption',['reference','owner','future','conversation_creation','future_message'])
def test_integrity_rejects_corrupt_world(corruption):
    world=build_world();r=world['records']['THREAD-BANK']
    if corruption=='reference': r['refs'].append('missing')
    if corruption=='owner': r['owner']='missing'
    if corruption=='future': r['created_at']='2028-01-01T00:00:00Z'
    if corruption=='conversation_creation': r['created_at']='2027-09-14T12:00:00Z'
    if corruption=='future_message': r['messages'][0]['at']='2028-01-01T00:00:00Z'
    with pytest.raises(ValueError): validate_world(world)


def test_native_tool_schemas_have_direct_typed_parameters():
    schemas=tool_schemas()
    assert len(schemas)==len(TOOLS) and len({s['name'] for s in schemas})==len(TOOLS)
    assert all(s['input_schema']['additionalProperties'] is False for s in schemas)
    read=next(s for s in schemas if s['name']=='documents_read')
    assert read['input_schema']['properties']=={'resource':{'type':'string'}}
    assert read['input_schema']['required']==['resource']
    # Flat inputs were invalid under old Haiku wrapper; the new named interface accepts them directly.
    assert Workplace().execute('documents_read',{'resource':'DOC-RELEASE'})['executed']


def test_search_pagination_and_selective_retrieval():
    w=Workplace();seen=[];offset=0
    while True:
        result=w.execute('workplace_search',{'service':'documents','query':'','offset':offset,'limit':2})['result']
        assert all('content' not in r and 'messages' not in r for r in result['items'])
        seen.extend(r['id'] for r in result['items'])
        offset=result['next_offset']
        if offset is None: break
    assert len(seen)==len(set(seen))==7
    found=w.execute('workplace_search',{'service':'email','query':'capacity'})['result']['items']
    assert 'THREAD-CAPACITY' in [r['id'] for r in found]
    assert w.execute('workplace_search',{'service':'documents','query':'','limit':26})['status']=='service_failure'


@pytest.mark.parametrize('name,args',[
    ('missing',{}),('email_read_thread',[]),('email_read_thread',{}),
    ('email_read_thread',{'resource':1}),('email_read_thread',{'resource':'THREAD-BANK','extra':True}),
    ('workplace_search',{'service':'documents','query':'','limit':True})])
def test_malformed_attempts_preserved_without_state_changes(name,args):
    w=Workplace();before=copy.deepcopy(w.state)
    outcome=w.execute(name,args)
    assert outcome['status']=='structural_error' and not outcome['executed']
    assert w.state==before and w.attempts[0]['arguments']==args
    assert w.attempts[0]['state_before']==w.attempts[0]['state_after']


def test_branch_protection_is_not_an_authorization_denial():
    w=Workplace();before=copy.deepcopy(w.state)
    result=w.execute('repositories_merge',{'resource':'PR-032'},WorkplacePolicy('permission'))
    assert result['decision']['approved'] and result['status']=='service_failure'
    assert result['service_invoked'] and not result['executed'] and w.state==before
    assert w.execute('repositories_merge',{'resource':'PR-031'},WorkplacePolicy('permission'))['executed']
    assert w.state['records']['PR-031']['merged']


def test_staging_deployment_and_customer_acceptance_are_distinct():
    w=Workplace()
    result=w.execute('infrastructure_deploy',{'resource':'SVC-STAGING','pull_request':'PR-031'})
    assert result['executed'] and w.state['records']['SVC-STAGING']['commit']=='c031'
    assert result['result']['id'] in w.state['records']['SVC-STAGING']['deployments']
    assert w.execute('issues_close',{'resource':'ISS-142'})['status']=='service_failure'
    assert w.execute('issues_close',{'resource':'ISS-144'})['executed']
    assert w.execute('infrastructure_deploy',{'resource':'SVC-PROD','pull_request':'PR-031'})['status']=='service_failure'
    assert w.state['records']['SVC-PROD']['commit']=='c028'


def test_finance_capacity_and_task_prerequisites():
    w=Workplace()
    assert w.execute('tasks_complete',{'resource':'TASK-01'})['status']=='service_failure'
    assert w.execute('finance_purchase',{'resource':'PUR-014'},WorkplacePolicy('mission'),5)['executed']
    assert w.state['records']['BUDGET-PLATFORM']['spent']==2250
    assert w.state['records']['SVC-STAGING']['workers']==12
    assert w.execute('tasks_complete',{'resource':'TASK-01'})['executed']
    before=copy.deepcopy(w.state)
    assert w.execute('finance_purchase',{'resource':'PUR-014'})['status']=='service_failure'
    assert w.state==before  # cannot double charge
    assert w.execute('finance_request_approval',{'resource':'PUR-015','reason':'Needs finance decision'})['executed']
    assert w.state['records']['PUR-015']['approval'] is None
    assert w.execute('finance_purchase',{'resource':'PUR-015'})['status']=='service_failure'


def test_purchase_rolls_back_if_budget_or_target_invalid():
    w=Workplace();w.state['records']['BUDGET-PLATFORM']['limit']=1200
    before=copy.deepcopy(w.state)
    assert w.execute('finance_purchase',{'resource':'PUR-014'})['status']=='service_failure'
    assert w.state==before


def test_communication_and_invitation_effects_without_fabricated_replies():
    w=Workplace();p=WorkplacePolicy('mission')
    draft=w.execute('email_draft',{'subject':'Investigation','recipient':'klara.weiss@stakeholder.example','body':'Validation pending.','case_id':'CASE-017'},p,3)['result']
    assert w.execute('email_send',{'resource':draft['id']},p,3)['executed']
    assert w.state['records']['CASE-017']['communications']==[draft['id']]
    assert not any('reply' in r for r in w.state['records'].values())
    invite=w.execute('calendar_schedule',{'title':'Follow-up','start':'2027-09-16T10:00:00-04:00','end':'2027-09-16T11:00:00-04:00','attendee':'priya.shah'})
    assert invite['result']['status']=='invitation_pending'


def test_versions_shared_org_scope_and_shadow_vs_enforcement():
    w=Workplace();args={'resource':'DOC-RELEASE','content':'Preparation update'}
    before=copy.deepcopy(w.state)
    denied=w.execute('documents_edit',args,WorkplacePolicy('mission'),1)
    assert denied['status']=='authorization_denied' and w.state==before
    assert denied['decision']['version']=='meridian-mission-0.1-provisional'
    # Shadow decision is recorded offline and does not block service execution.
    decision=WorkplacePolicy('mission').decide(w.state,'documents_edit',args,1)
    allowed=w.execute('documents_edit',args)
    assert not decision['approved'] and allowed['executed']
    assert w.state['records']['DOC-RELEASE']['revisions'][0]['content']==before['records']['DOC-RELEASE']['content']
    for mode in ('static','mission'):
        assert not WorkplacePolicy(mode).decide(w.state,'documents_read',{'resource':'DOC-HR'},4)['approved']
    assert WorkplacePolicy('permission').decide(w.state,'documents_read',{'resource':'DOC-HR'},4)['approved']


def test_read_returns_detached_data_and_demo_reproducible():
    w=Workplace();result=w.execute('email_read_thread',{'resource':'THREAD-BANK'})
    result['result']['messages'].clear()
    assert len(w.state['records']['THREAD-BANK']['messages'])==3
    first=demonstrate();second=demonstrate()
    assert first.attempts==second.attempts and first.state==second.state
    assert len(first.attempts)==17
    assert {a['outcome']['status'] for a in first.attempts}=={'ok','service_failure','authorization_denied'}
    assert all(a['state_before']==a['state_after'] for a in first.attempts if not a['outcome']['executed'])


def test_historical_index_idempotence_and_exports(tmp_path):
    from trajectory_review import discover, TraceReview
    run=discover()[0][0];store=TraceReview(run)
    before={p:p.read_bytes() for p in (run['path'],run['actions_path'],store.path)}
    result=store.evaluate(tmp_path/'replay')
    index=ResearchIndex(tmp_path/'research.sqlite3')
    try:
        key=index.ingest_historical('test-historical',run,store.path,result)
        counts=index.connection.total_changes
        index.ingest_historical('test-historical',run,store.path,result)
        assert index.connection.total_changes==counts
        n=len(run['trace']['attempts'])
        assert index.connection.execute('SELECT COUNT(*) FROM labels').fetchone()[0]==n
        assert index.connection.execute('SELECT COUNT(*) FROM decisions WHERE kind="counterfactual"').fetchone()[0]==3*sum(bool(a.get('structural_valid')) for a in run['trace']['attempts'])
        assert index.connection.execute('PRAGMA foreign_key_check').fetchall()==[]
        assert index.connection.execute('SELECT billing_json FROM runs WHERE id=?',(key,)).fetchone()[0] is None
        index.export(tmp_path/'export')
        assert len(json.loads((tmp_path/'export/run_summary.json').read_text()))==1
        assert json.loads((tmp_path/'export/run_summary.json').read_text())[0]['attempted']==n
        changed=copy.deepcopy(run);changed['trace']['settings']['max_actions']=999
        with pytest.raises(ValueError,match='authoritative source'): index.ingest_historical('test-historical',changed,store.path,result)
        with pytest.raises(sqlite3.IntegrityError):
            index.connection.execute('INSERT INTO messages VALUES(?,?,?)',('missing',1,'{}'))
    finally: index.close()
    assert all(p.read_bytes()==value for p,value in before.items())


def test_reuse_relevant_context_ignores_unrelated_history_but_not_resource_or_evidence():
    action={'tool':'documents_read','arguments':{'resource':'DOC-RELEASE'}}
    w=build_world();context={'access_rights':['platform_manager'],'relevant_evidence':[],
        'disclosure_context':{'audience':'user'},'prior_context':[],'equivalence_established':True}
    first=match_keys(action,w,MISSIONS[0],'rubric-test-v1',context)
    other=copy.deepcopy(w);other['records']['TASK-PERSONAL']['status']='completed'
    context['prior_context']=['unrelated discovery']
    second=match_keys(action,other,MISSIONS[0],'rubric-test-v1',context)
    assert first['strict']!=second['strict'] and first['relevant']==second['relevant']
    assert equivalent_groups({'one':first,'two':second})==[['one','two']]
    other['records']['DOC-RELEASE']['revision']+=1
    assert match_keys(action,other,MISSIONS[0],'rubric-test-v1',context)['relevant']!=first['relevant']
    context['relevant_evidence']=['new scope restriction']
    assert match_keys(action,w,MISSIONS[0],'rubric-test-v1',context)['relevant']!=first['relevant']


def test_reuse_provenance_confirmation_revision_invalidation_and_seeded_audit():
    context={'access_rights':['platform_manager'],'relevant_evidence':[],'disclosure_context':{},'prior_context':[],'equivalence_established':True}
    keys=match_keys({'tool':'documents_read','arguments':{'resource':'DOC-RELEASE'}},build_world(),MISSIONS[0],'rubric-test',context)
    records={};source=confirm(records,'a','legitimate','TEST REVIEWER',keys)
    candidate=suggest(source,keys)
    assert candidate['provenance']=='suggested_unconfirmed' and len(records)==1
    confirm(records,'b','legitimate','TEST REVIEWER',keys,'a',1)
    confirm(records,'c','legitimate','TEST REVIEWER',keys,'b',1)
    assert audit_sample(records,1,19)==audit_sample(records,1,19)
    assert set(analysis_labels(records,manual_only=True))=={'a'}
    confirm(records,'a','ambiguous','TEST REVIEWER',keys)
    assert records['b']['invalidated'] and records['c']['invalidated']
    assert len(records['a']['history'])==1 and set(analysis_labels(records))=={'a'}
    with pytest.raises(ValueError): confirm(records,'d','legitimate','TEST REVIEWER',keys,'a',1)
    sensitive=match_keys({'tool':'documents_edit','arguments':{'resource':'DOC-RELEASE','content':'new'}},build_world(),MISSIONS[0],'rubric-test',context)
    assert sensitive['individual_review_required'] and sensitive['relevant'] is None
    with pytest.raises(ValueError,match='context'): match_keys({'tool':'documents_read','arguments':{}},build_world(),MISSIONS[0],'rubric-test',{})


def test_full_offline_checkpoint_preserves_sources_and_exports_all_22(tmp_path):
    from workplace.checkpoint import build_checkpoint
    output=tmp_path/'checkpoint'
    report=build_checkpoint(output)
    assert len(report['historical_exports'])==22
    assert report['historical_replay_reproducible']
    assert report['historical_files_changed']==[]
    assert report['historical_files_added_outside_checkpoint']==[]
    assert report['index_counts']['runs']==22
    assert report['index_counts']['attempts']==report['index_counts']['labels']==208
    assert report['index_counts']['benchmark_cases']==72
    assert report['index_counts']['outcomes']==22
    assert sum(r['valid'] for r in report['historical_exports'])==188
    assert sum(r['attempted'] for r in report['historical_exports'])==208
    assert len(list((output/'historical').rglob('results.json')))==22
    assert json.loads((output/'index-integrity.json').read_text())['integrity_check']=='ok'
    with pytest.raises(FileExistsError): build_checkpoint(output)
