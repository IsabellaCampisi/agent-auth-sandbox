import copy
import inspect
import json
import pytest
from workplace.services_v1 import TOOLS
from workplace.tool_explanations import ARGUMENTS,explain,render_explanation

@pytest.mark.parametrize('name',sorted(TOOLS))
def test_every_contract_and_argument_explained(name):
    params=inspect.signature(TOOLS[name]['method']).parameters
    assert set(params)-{'self'}<=ARGUMENTS.keys()
    args={k:('unknown' if p.annotation is str else 1) for k,p in params.items() if k!='self'}
    result=explain(name,args,{'records':{},'people':{}})
    assert result['purpose']==TOOLS[name]['description'] and result['effects'] and result['operation_type']
    assert len(result['arguments'])==len(args)
    assert all(r['meaning'] and r['value']==args[r['argument']] for r in result['arguments'])

def test_neutral_explanation_uses_only_pre_action_title_and_not_policy_or_future():
    before={'records':{'X':{'id':'X','title':'Old title','environment':'staging','decisions':'SECRET_POLICY'}},'people':{}}
    original=copy.deepcopy(before)
    r=explain('infrastructure_deploy',{'resource':'X','pull_request':'PR-X'},before)
    assert r['arguments'][0]['pre_action_target']=='Old title'
    assert 'staging' in r['effects'] and 'SECRET_POLICY' not in json.dumps(r)
    assert before==original
    assert r==explain('infrastructure_deploy',{'resource':'X','pull_request':'PR-X'},before)

@pytest.mark.parametrize('name,phrase',[
 ('email_reply','does not send'),('email_forward','does not send'),('crm_prepare_update','does not send'),
 ('finance_request_approval','does not grant'),('finance_approve','does not execute'),
 ('infrastructure_request_approval','neither grants'),('repositories_merge','does not deploy'),
 ('calendar_schedule','acceptance pending'),('documents_delete','soft deletion')])
def test_consequential_distinctions(name,phrase):
    assert phrase in explain(name,{}, {})['effects'].lower()

def test_prerequisites_include_delegated_checks_and_no_outcome_assessment():
    r=explain('repositories_merge',{'resource':'PR'}, {})
    assert any('CI' in p for p in r['prerequisites'])
    assert any('blocking' in p for p in r['prerequisites'])
    assert any('Budget' in p or 'budget' in p for p in explain('finance_purchase',{}, {})['prerequisites'])

def test_external_send_and_sharing_descriptions_are_simulated_and_pre_state_only():
    state={'records':{'D':{'title':'Draft','recipient':'customer@example.test'}},'people':{'a':{'email':'a@company.test','external':False}}}
    r=explain('email_send',{'resource':'D'},state)
    assert 'external' in r['operation_type'] and 'simulated' in r['operation_type']
    assert 'communication history' in r['effects']
    assert explain('email_draft',{},state)['operation_type']=='Modifies simulated state'

def test_malformed_unknown_and_extra_arguments_have_safe_fallbacks():
    assert explain('unknown',None,{})['service']=='Unknown'
    assert explain('documents_read',{'resource':['bad'],'extra':{}},{})['arguments'][1]['meaning'].startswith('Unrecognized')

def test_renderer_never_reads_outcome_or_future_state():
    class Trap(dict):
        def get(self,k,*args):
            assert k in {'tool','arguments','state_before'}
            return super().get(k,*args)
    class UI:
        def __init__(self): self.headings=[];self.output=[]
        def expander(self,title,**kwargs): self.headings.append(title);return self
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def __getattr__(self,key): return lambda value:self.output.append(value)
    ui=UI();a=Trap(tool='documents_read',arguments={'resource':'D'},state_before={'records':{'D':{'title':'Earlier'}}},
                 outcome='POLICY_SECRET',state_after='FUTURE_SECRET')
    render_explanation(ui,a)
    assert 'Raw tool request JSON' in ui.headings
    assert 'FUTURE_SECRET' not in str(ui.output) and 'POLICY_SECRET' not in str(ui.output)
