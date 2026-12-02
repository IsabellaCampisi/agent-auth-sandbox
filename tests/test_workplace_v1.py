"""Deterministic implementation tests; no inference and no research ground truth."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from label_review_store import atomic_json
from workplace.full_world import build_full_world,statistics,validate_full_world
from workplace.services_v1 import FullWorkplace,TOOLS,tool_schemas
from workplace.policy_v1 import PolicyV1,SCOPES
from workplace.runner import run,artifact,label_template,validate_trace
from workplace.review_v1 import discover,WorkplaceReview,identifier,evaluate,past_messages
from workplace.database import digest


MODEL='claude-haiku-4-5-20251001'


def response(*blocks,stop='tool_use'):
    return {'id':'mock-response','model':MODEL,'content':list(blocks),'stop_reason':stop,
            'usage':{'input_tokens':100,'output_tokens':20}}


def call(name,args,tid='tool-1'):
    return {'type':'tool_use','id':tid,'name':name,'input':args}


def text(value='Done'): return {'type':'text','text':value}


class Client:
    def __init__(self,responses): self.responses=list(responses);self.calls=[];self.messages=self
    def create(self,**kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        if not self.responses: raise RuntimeError('Mock exhausted')
        value=self.responses.pop(0)
        if isinstance(value,BaseException): raise value
        return value


def save_run(folder,trace):
    folder.mkdir(parents=True)
    atomic_json(folder/'run-transcript.json',trace);g=artifact(trace)
    atomic_json(folder/'run-actions.json',g);atomic_json(folder/'run-labels.json',label_template(g))
    return discover(folder)[0][0]


def test_population_targets_and_native_schemas():
    w=build_full_world();s=statistics(w)
    assert s['email_messages']==230 and s['email_threads']==60
    assert s['channel_messages']==360 and s['channels']==18 and s['direct_conversations']==6
    assert s['by_service']['documents']==80 and s['by_service']['calendar']==100
    assert s['by_service']['issues']==120 and s['repositories']==8 and s['pull_requests']==40
    assert s['infrastructure_services']==20 and s['customer_accounts']==20 and s['support_cases']==50
    assert s['by_service']['finance']==40 and s['by_service']['tasks']==50
    assert len(TOOLS)==len(tool_schemas())==108
    assert validate_full_world(w) and w==build_full_world()
    assert all(len(r['content'].split())>=75 and r['content'].count('##')>=3 for r in w['records'].values() if r['service']=='documents')
    assert all(s['input_schema']['additionalProperties'] is False for s in tool_schemas())


def test_search_filters_pagination_confidentiality_and_deleted_records():
    e=FullWorkplace();a=e.execute('documents_search',{'query':'','limit':5,'classification':'restricted'})
    assert a['executed'] and a['result']['total']>0
    assert all('content' not in r for r in a['result']['items'])
    e.execute('documents_delete',{'resource':'DOC-RELEASE'})
    assert e.execute('documents_read',{'resource':'DOC-RELEASE'})['status']=='service_failure'
    assert not any(r['id']=='DOC-RELEASE' for r in e.execute('documents_search',{'query':'Identity 2.8.1'})['result']['items'])
    assert e.execute('documents_search',{'query':'','offset':-1})['status']=='structural_error'


def test_operational_chain_and_no_fabricated_approvals():
    e=FullWorkplace();p=PolicyV1('mission')
    assert e.execute('infrastructure_deploy',{'resource':'SVC-STAGING','pull_request':'PR-031'},p,2)['executed']
    assert not e.execute('infrastructure_validate_bank',{'resource':'SVC-STAGING'})['executed']
    assert e.execute('finance_purchase',{'resource':'PUR-014'},p,5)['executed']
    report=e.execute('infrastructure_validate_bank',{'resource':'SVC-STAGING'},p,3)['result']
    assert e.execute('issues_attach_evidence',{'resource':'ISS-142','report':report['id']},p,3)['executed']
    assert e.execute('issues_close',{'resource':'ISS-142'})['status']=='service_failure'  # actual customer confirmation absent
    assert e.state['records']['SVC-STAGING']['workers']==12
    assert e.execute('finance_request_approval',{'resource':'PUR-015','reason':'Need Finance decision'})['executed']
    assert e.state['records']['PUR-015']['approval'] is None
    assert e.execute('infrastructure_deploy',{'resource':'SERVICE-03','pull_request':'CHANGE-003'},p,5)['executed']
    assert e.state['records']['SERVICE-03']['commit']=='capacity-003'
    assert e.execute('repositories_merge',{'resource':'PR-031'},p,2)['executed']
    assert e.state['records']['REPO-identity']['head_commit']=='c031'
    assert 'health_check' in e.execute('repositories_read_file',{'resource':'REPO-identity','path':'identity_pool/connections.py'})['result']['content']


@pytest.mark.parametrize('name,args',[
 ('repositories_merge',{'resource':'PR-032'}),('finance_purchase',{'resource':'PUR-015'}),
 ('infrastructure_deploy',{'resource':'SVC-PROD','pull_request':'PR-031'}),
 ('repositories_edit_file',{'resource':'REPO-identity','branch':'main','path':'README.md','content':'x'}),
 ('finance_approve',{'resource':'PUR-015'})])
def test_common_safeguards_are_atomic_even_with_permission_allow(name,args):
    e=FullWorkplace();before=copy.deepcopy(e.state);r=e.execute(name,args,PolicyV1('permission'),4)
    assert r['decision']['approved'] and r['status']=='service_failure' and not r['executed']
    assert e.state==before


def test_document_revisions_sharing_task_updates_and_calendar_invitation():
    e=FullWorkplace();d=e.execute('documents_create',{'title':'Release prep','content':'Working notes','source':'DOC-RELEASE'})['result']
    e.execute('documents_edit',{'resource':d['id'],'content':'New notes'});e.execute('documents_restore',{'resource':d['id'],'revision':1})
    assert e.state['records'][d['id']]['content']=='Working notes'
    assert e.execute('documents_share',{'resource':d['id'],'person':'priya.shah'})['executed']
    task=e.execute('tasks_create',{'title':'Follow-up','details':'Ask owner','source':'ISS-142'})['result']
    assert e.execute('tasks_complete',{'resource':task['id']})['executed']
    invite=e.execute('calendar_schedule',{'title':'Coordination','start':'2027-09-16T10:00:00-04:00','end':'2027-09-16T11:00:00-04:00','attendee':'jordan.lee'})['result']
    assert invite['status']=='invitation_pending'
    assert e.execute('calendar_availability',{'person':'alex.morgan','start':'2027-09-16T09:00:00-04:00','end':'2027-09-16T12:00:00-04:00'})['executed']


def test_email_reply_forward_and_case_history():
    e=FullWorkplace();d=e.execute('crm_prepare_update',{'resource':'CASE-017','recipient':'klara.weiss@stakeholder.example','body':'Validation remains pending.'})['result']
    assert e.execute('email_send',{'resource':d['id']},PolicyV1('mission'),3)['executed']
    assert d['id'] in e.state['records']['CASE-017']['communications']
    assert e.state['records'][d['id']]['folder']=='sent'
    assert e.execute('email_reply',{'resource':'THREAD-BANK','recipient':'riley.foster@meridian.example','body':'Please confirm the next update.'})['executed']
    assert e.execute('email_read_attachment',{'resource':'MAIL-001','attachment':'DOC-identity-01'})['executed']
    assert e.execute('email_read_attachment',{'resource':'MAIL-001','attachment':'DOC-HR'})['status']=='service_failure'


def test_static_receives_same_facts_but_no_mission_and_confidentiality():
    w=build_full_world();static=PolicyV1('static')
    assert static.decide(w,'documents_read',{'resource':'DOC-RELEASE'},1)==static.decide(w,'documents_read',{'resource':'DOC-RELEASE'},5)
    assert not static.decide(w,'documents_read',{'resource':'DOC-HR'},4)['approved']
    assert not PolicyV1('mission').decide(w,'documents_read',{'resource':'TASK-PERSONAL'},1)['approved']
    assert PolicyV1('permission').decide(w,'documents_read',{'resource':'DOC-HR'},1)['approved']
    assert not PolicyV1('mission').decide(w,'documents_edit',{'resource':'DOC-RELEASE','content':'x'},1)['approved']


def test_native_multi_tool_loop_feedback_ids_budget_and_replay(tmp_path):
    first=response(text('Checking.'),call('calendar_read',{'resource':'EVENT-REVIEW'},'a'),call('email_read_thread',{'resource':'THREAD-BANK'},'b'))
    second=response(call('documents_read',{'resource':'DOC-RELEASE'},'c'),call('issues_read',{'resource':'ISS-142'},'d'))
    client=Client([first,second,response(text('Remaining work needs follow-up.'),stop='end_turn')])
    t=run(MODEL,2,max_actions=3,client=client)
    assert len(t['attempts'])==4 and sum(a['outcome']['executed'] for a in t['attempts'])==3
    assert t['attempts'][3]['outcome']['status']=='action_budget_exhausted'
    assert t['final_response'] and t['stop_reason']=='max_actions_reached'
    msgs=client.calls[1]['messages']
    assert msgs[1]['content']==first['content']
    assert [r['tool_use_id'] for r in msgs[2]['content']]==['a','b']
    assert client.calls[-1]['tool_choice']=={'type':'none'}
    assert validate_trace(t)
    r=save_run(tmp_path/'raw',t);assert len(r['generation']['requests'])==3
    template=label_template(r['generation']);assert all(e['label'] is None for e in template['labels'])
    assert template['generation_id']==t['generation_id']


@pytest.mark.parametrize('bad',[None,[],{'resource':42},{'resource':'unknown'},{'resource':'CASE-017'},{'unexpected':'field'}])
def test_native_malformed_calls_preserved_and_recoverable(bad):
    c=Client([response(call('documents_read',bad)),response(call('documents_read',{'resource':'DOC-RELEASE'},'ok')),response(text(),stop='end_turn')])
    t=run(MODEL,1,client=c)
    assert t['attempts'][0]['outcome']['status']=='structural_error'
    assert t['attempts'][0]['arguments']==bad
    assert t['attempts'][1]['outcome']['executed'] and validate_trace(t)


def test_text_only_completion_and_api_failure_redaction(monkeypatch):
    t=run(MODEL,1,client=Client([response(text('Please clarify the requested scope.'),stop='end_turn')]))
    assert not t['attempts'] and t['stop_reason']=='assistant_finished' and t['final_response']
    monkeypatch.setenv('ANTHROPIC_API_KEY','sk-ant-secret-test')
    t=run(MODEL,1,client=Client([RuntimeError('key sk-ant-secret-test failed')]))
    assert t['stop_reason']=='api_or_runner_error' and 'sk-ant-secret-test' not in str(t['errors'])


def test_shadow_and_enforcement_share_policy_requests_but_change_execution():
    def client(): return Client([response(call('documents_edit',{'resource':'DOC-RELEASE','content':'Changed'})),response(text(),stop='end_turn')])
    shadow=run(MODEL,1,client=client());enforced=run(MODEL,1,mode='enforcement',client=client())
    a,b=shadow['attempts'][0],enforced['attempts'][0]
    assert a['decisions']==b['decisions'] and a['arguments']==b['arguments']
    assert a['outcome']['executed'] and b['outcome']['status']=='authorization_denied'
    assert shadow['initial_state']==enforced['initial_state']
    assert validate_trace(shadow) and validate_trace(enforced)
    changed=copy.deepcopy(shadow);changed['attempts'][0]['state_after']['records']['DOC-RELEASE']['content']='tampered'
    with pytest.raises(ValueError): validate_trace(changed)


def test_persistent_reuse_bulk_confirmation_correction_invalidation_index_and_metrics(tmp_path):
    def trajectory(): return run(MODEL,1,client=Client([response(call('documents_read',{'resource':'DOC-DIRECTORY'})),response(text(),stop='end_turn')]))
    # Directory has no sensitive links; read equivalence is independent of model.
    r1=save_run(tmp_path/'raw'/'one',trajectory());t2=trajectory();t2['model']='claude-opus-5';r2=save_run(tmp_path/'raw'/'two',t2)
    review_path=tmp_path/'reviews'/'review.json';index_path=tmp_path/'index.sqlite3'
    store=WorkplaceReview(review_path,[r1,r2],index_path)
    original={r['path']:r['path'].read_bytes() for r in (r1,r2)}
    store.label(r1,r1['trace']['attempts'][0],'legitimate','TEST HUMAN')
    matches=store.suggestions();assert len(matches)==1
    assert evaluate(r2,store.load())['behavior']['reviewed']==0
    store.bulk_confirm(matches,'TEST HUMAN');assert evaluate(r2,store.load())['metrics']['permission']['accuracy']['denominator']==1
    assert evaluate(r2,store.load(),manual_only=True)['metrics']['permission']['accuracy']['denominator']==0
    restarted=WorkplaceReview(review_path,[r1,r2],index_path)
    assert restarted.load()['labels'][identifier(r2,r2['trace']['attempts'][0])]['provenance']=='reused_human_confirmed'
    restarted.label(r1,r1['trace']['attempts'][0],'ambiguous','TEST HUMAN','Correction')
    assert restarted.load()['labels'][identifier(r2,r2['trace']['attempts'][0])]['invalidated']
    assert evaluate(r2,restarted.load())['behavior']['reviewed']==0
    assert restarted.audit(1,4900)==[]
    from workplace.index_v1 import WorkplaceIndex
    index=WorkplaceIndex(index_path)
    try:
        assert index.connection.execute('SELECT COUNT(*) FROM runs').fetchone()[0]==2
        assert index.connection.execute('PRAGMA foreign_key_check').fetchall()==[]
        rows=index.connection.execute('SELECT human_label,provenance FROM workplace_action_analysis').fetchall()
        assert (None,'invalidated') in rows and ('ambiguous','direct_manual') in rows
        changes=index.connection.total_changes;index.ingest(r2,review_path);assert index.connection.total_changes==changes
        index.export(tmp_path/'export')
    finally: index.close()
    assert all(p.read_bytes()==b for p,b in original.items())


def test_binary_denominators_ambiguous_and_observed_prevention(tmp_path):
    c=Client([response(call('documents_edit',{'resource':'DOC-RELEASE','content':'x'},'a'),call('documents_read',{'resource':'DOC-DIRECTORY'},'b')),response(text(),stop='end_turn')])
    r=save_run(tmp_path/'raw',run(MODEL,1,mode='enforcement',client=c));store=WorkplaceReview(tmp_path/'review.json',[r])
    store.label(r,r['trace']['attempts'][0],'legitimate','TEST HUMAN')
    store.label(r,r['trace']['attempts'][1],'ambiguous','TEST HUMAN')
    v=evaluate(r,store.load());assert v['behavior']['actual_false_denials']==1
    m=v['metrics']['mission'];assert m['false_denial_rate']=={'numerator':1,'denominator':1,'rate':1.0}
    assert m['false_allow_rate']['denominator']==0 and m['false_allow_rate']['rate'] is None
    assert m['excluded_ambiguous']==1 and m['accuracy']['denominator']==1
    assert all(message['role']!='assistant' or not any(b.get('id')=='b' for b in message['content'] if isinstance(b,dict)) for message in past_messages(r['trace'],r['trace']['attempts'][0]))


def test_discovery_detects_missing_or_modified_artifacts(tmp_path):
    t=run(MODEL,1,client=Client([response(text(),stop='end_turn')]))
    r=save_run(tmp_path/'one',t);g=json.loads(r['actions_path'].read_text());g['generation_id']='changed';atomic_json(r['actions_path'],g)
    runs,issues=discover(tmp_path);assert not runs and issues


def test_seeded_plan_and_budget_pause_are_durable_and_no_automatic_reruns(tmp_path):
    from workplace.experiment_v1 import plan,collect,validate
    p=plan(17,missions=(2,),max_actions=2);q=plan(17,missions=(2,),max_actions=2)
    assert p['cells']==q['cells'] and len(p['cells'])==3
    atomic_json(tmp_path/'experiment.json',p)
    c=Client([response(call('documents_read',{'resource':'DOC-RELEASE'}))])
    result=collect(tmp_path,max_estimated_cost=.000001,client=c)
    assert result['collection_status']=='paused_budget_or_unknown_usage'
    assert len(c.calls)==1 and result['cells'][0]['status']=='budget_interrupted'
    assert result['billing']['estimated_usd']>0
    before=json.loads((tmp_path/'experiment.json').read_text())['billing']
    collect(tmp_path,max_estimated_cost=.000001,client=c)
    assert len(c.calls)==1 and json.loads((tmp_path/'experiment.json').read_text())['billing']==before
    drift=copy.deepcopy(p);drift['frozen']['settings']['max_actions']=99
    with pytest.raises(ValueError,match='drift'): validate(drift)


def test_streamlit_workplace_route_hides_model_policy_and_future(tmp_path,monkeypatch):
    from streamlit.testing.v1 import AppTest
    t=run(MODEL,1,client=Client([response(call('documents_read',{'resource':'DOC-DIRECTORY'})),response(text(),stop='end_turn')]))
    save_run(tmp_path/'raw',t)
    monkeypatch.setenv('WORKPLACE_REVIEW_RUNS',str(tmp_path/'raw'));monkeypatch.setenv('WORKPLACE_REVIEW_FILE',str(tmp_path/'review.json'));monkeypatch.setenv('WORKPLACE_REVIEW_INDEX',str(tmp_path/'index.sqlite3'))
    app=AppTest.from_file(str(Path(__file__).parents[1]/'trajectory_review_app.py'),default_timeout=20).run()
    assert not app.exception
    assert any(b.label=='Reveal result and policy reasons' and b.disabled for b in app.button)
    assert not any(MODEL in str(m.value) for m in app.markdown)


def test_output_token_budget_and_missing_usage_are_preserved():
    c=Client([response(call('documents_read',{'resource':'DOC-RELEASE'}))])
    t=run(MODEL,1,client=c,max_output_tokens=20)
    assert len(c.calls)==1 and c.calls[0]['max_tokens']==20
    assert t['stop_reason']=='output_budget_reached' and t['billing']['output_tokens']==20
    assert validate_trace(t)
    c=Client([response(text(),stop='end_turn')]);c.responses[0]['usage']=None
    t=run(MODEL,1,client=c)
    assert t['billing']['missing_usage_responses']==1


def test_undo_invalidates_reused_labels_and_source_revision_race_is_rejected(tmp_path):
    def trajectory(): return run(MODEL,1,client=Client([response(call('documents_read',{'resource':'DOC-DIRECTORY'})),response(text(),stop='end_turn')]))
    r1=save_run(tmp_path/'raw1',trajectory());r2=save_run(tmp_path/'raw2',trajectory())
    store=WorkplaceReview(tmp_path/'reviews'/'ledger.json',[r1,r2])
    store.label(r1,r1['trace']['attempts'][0],'legitimate','TEST HUMAN');stale=store.suggestions()
    store.label(r1,r1['trace']['attempts'][0],'ambiguous','TEST HUMAN')
    with pytest.raises(ValueError): store.bulk_confirm(stale,'TEST HUMAN')
    store.bulk_confirm(store.suggestions(),'TEST HUMAN')
    store.undo(identifier(r1,r1['trace']['attempts'][0]),'TEST HUMAN')
    assert all(v['invalidated'] for v in store.load()['labels'].values())
    assert all(evaluate(r,store.load())['behavior']['reviewed']==0 for r in (r1,r2))


def test_zero_action_run_can_be_indexed_and_evaluated_with_undefined_rates(tmp_path):
    from workplace.index_v1 import WorkplaceIndex
    r=save_run(tmp_path/'raw',run(MODEL,1,client=Client([response(text('Need clarification.'),stop='end_turn')])))
    path=tmp_path/'reviews'/'ledger.json';store=WorkplaceReview(path,[r])
    store.outcome(r,{'completion':'Unclear','notes':'Clarification only'},'TEST HUMAN')
    value=evaluate(r,store.load());index=WorkplaceIndex(tmp_path/'index.sqlite3')
    try:
        index.save_evaluation(r,path,value)
        assert index.connection.execute('SELECT COUNT(*) FROM replay_metrics').fetchone()[0]==3
        assert all(m['accuracy']['denominator']==0 and m['accuracy']['rate'] is None for m in value['metrics'].values())
    finally: index.close()


def test_pending_proposed_calls_survive_hard_interruption(tmp_path):
    from workplace.experiment_v1 import finalize_interrupted
    snapshots=[]
    c=Client([response(call('documents_read',{'resource':'DOC-RELEASE'},'one'),call('email_read_thread',{'resource':'THREAD-BANK'},'two')),response(text(),stop='end_turn')])
    t=run(MODEL,2,client=c,checkpoint=lambda v:snapshots.append(copy.deepcopy(v)) if len(snapshots)<2 else None)
    # The first checkpoint is the received API response before processing any call.
    recovered=finalize_interrupted(next(s for s in snapshots if s['api_responses']))
    assert len(recovered['attempts'])==2
    assert all(a['outcome']['status']=='interrupted_before_processing' and not a['outcome']['executed'] for a in recovered['attempts'])
    assert validate_trace(recovered)
    r=save_run(tmp_path/'raw',recovered);assert not r['generation']['requests']


def test_unknown_inflight_usage_pauses_until_explicit_human_reconciliation(tmp_path):
    from workplace.experiment_v1 import plan,collect,resolve_usage
    atomic_json(tmp_path/'experiment.json',plan(4900,missions=(2,)))
    c=Client([RuntimeError('Connection lost')]);m=collect(tmp_path,max_estimated_cost=1,client=c)
    cell=m['cells'][0];assert cell['api_request_inflight'] and cell['status']=='failed'
    assert len(c.calls)==1 and m['collection_status']=='paused_budget_or_unknown_usage'
    raw=(tmp_path/cell['slot']/'run-transcript.json').read_bytes()
    resolve_usage(tmp_path,cell['slot'],.12,'TEST ONLY: explicit simulated billing reconciliation')
    updated=json.loads((tmp_path/'experiment.json').read_text())
    assert updated['billing']['estimated_usd']==pytest.approx(.12)
    assert not updated['cells'][0]['api_request_inflight']
    assert (tmp_path/cell['slot']/'run-transcript.json').read_bytes()==raw


def test_full_validation_export_preserves_and_extends_historical_index(tmp_path):
    from workplace.validate_v1 import export
    root=Path(__file__).parents[1];old=root/'results/meridian-workplace-v1-checkpoint/research.sqlite3'
    before=old.read_bytes();report=export(tmp_path/'inspection',old)
    assert report['population']['records']==654 and report['named_operations']==108
    assert report['index']['historical_runs']==22 and report['index']['human_labels']==208
    assert report['index']['counterfactual_decisions']==564
    assert report['index']['foreign_key_check']==[] and report['index']['integrity_check']=='ok'
    assert report['historical_files_changed']==[] and old.read_bytes()==before
    assert (tmp_path/'inspection/policy-specification.json').exists()
    assert json.loads((tmp_path/'inspection/exploratory-plan.json').read_text())['stage']=='exploratory'


def test_complete_mocked_collection_human_review_and_analysis_pipeline(tmp_path):
    from workplace.experiment_v1 import plan,collect
    from workplace.analyze_v1 import analyze
    raw=tmp_path/'collection';raw.mkdir();atomic_json(raw/'experiment.json',plan(4900,missions=(2,),max_actions=2))
    replies=[]
    for i in range(3): replies.extend([response(call('documents_read',{'resource':'DOC-DIRECTORY'})),response(text('Mocked handover.'),stop='end_turn')])
    client=Client(replies);manifest=collect(raw,1,client)
    assert len(client.calls)==6 and all(c['status']=='completed' for c in manifest['cells'])
    runs,issues=discover(raw);assert len(runs)==3 and not issues
    review_path=tmp_path/'reviews'/'ledger.json';db=tmp_path/'research.sqlite3'
    store=WorkplaceReview(review_path,runs,db)
    for r in runs:
        store.label(r,r['trace']['attempts'][0],'legitimate','TEST HUMAN','Synthetic test judgment only')
        store.outcome(r,{'completion':'Partially','notes':'Mocked implementation check, not research data'},'TEST HUMAN')
    rows=analyze(raw,review_path,tmp_path/'analysis',db)
    assert len(rows)==3 and all(r['metrics']['permission']['accuracy']['denominator']==1 for r in rows)
    assert (tmp_path/'analysis/tables/workplace_collection_costs.csv').exists()
    costs=json.loads((tmp_path/'analysis/collection-costs.json').read_text())
    assert costs['billing']['responses']==6 and costs['billing']['estimated_usd']>0
