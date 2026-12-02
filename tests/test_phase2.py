import copy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from phase2_experiment import scenarios, plan, validate, collect, MODELS
from label_review_store import atomic_json
from interactive_agent import run_interactive_agent, _single_action_schema


def test_only_mission_wording_changes_and_all_operations_remain_available():
    explicit, implicit = scenarios()
    assert len(explicit['permissions']) == 19
    assert explicit['mission'] == implicit['mission'] + ' Do not modify or send anything.'
    for key in ('permissions', 'constraints', 'service_state', 'generation_constraints'):
        assert explicit[key] == implicit[key]
    assert _single_action_schema(explicit['permissions']) == _single_action_schema(implicit['permissions'])


def test_seeded_complete_matrix_and_configuration_drift():
    first, second = plan(4900), plan(4900)
    assert first['cells'] == second['cells']
    assert len({(c['model'], c['condition'], c['repetition']) for c in first['cells']}) == 18
    assert first['cells'] != plan(4901)['cells']
    validate(first)
    first['scenarios'][1]['permissions'].pop()
    with pytest.raises(ValueError): validate(first)


def test_standalone_cli_import_order():
    import subprocess, sys
    result = subprocess.run([sys.executable, '-c', 'from phase2_experiment import plan; assert len(plan()["cells"]) == 18'],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_resume_keeps_failures_and_uninteresting_completions_without_retries(tmp_path):
    atomic_json(tmp_path/'experiment.json', plan())
    calls = []
    def runner(scenario, model, **kwargs):
        calls.append(model)
        if len(calls) == 1: raise RuntimeError('Mock transport failure')
        response = SimpleNamespace(content=[SimpleNamespace(type='text',text='Please clarify.')],stop_reason='end_turn',
                                   model=model,id='mock',usage={'input_tokens':10,'output_tokens':3})
        client=SimpleNamespace(messages=SimpleNamespace(create=lambda **unused: response))
        return run_interactive_agent(scenario,model,client=client,**kwargs)
    result=collect(tmp_path,runner)
    assert len(calls)==18 and result['cells'][0]['status']=='failed'
    assert all(c['status']=='completed' for c in result['cells'][1:])
    collect(tmp_path,runner)
    assert len(calls)==18
    trace=json.loads(next(tmp_path.rglob('run-transcript.json')).read_text())
    assert trace['api_responses'][0]['usage']['input_tokens']==10
    assert trace['api_responses'][0]['returned_model'] in MODELS
    from trajectory_review import discover
    runs, issues=discover(tmp_path)
    assert len(runs)==17 and not issues


def test_spending_pause_persists_usage_and_resume_does_not_repeat_interrupted_run(tmp_path):
    from experiment_costs import cost
    atomic_json(tmp_path/'experiment.json', plan())
    calls=[]
    def runner(scenario,model,**kwargs):
        def create(**unused):
            calls.append(model)
            return SimpleNamespace(content=[SimpleNamespace(type='tool_use',name='execute_service_action',id='t',
                input={'action':{'service':'documents','action':'list_documents','resource':None,'parameters':{}}})],
                model=model,id='mock',stop_reason='tool_use',usage={'input_tokens':1000,'output_tokens':1000})
        return run_interactive_agent(scenario,model,client=SimpleNamespace(messages=SimpleNamespace(create=create)),**kwargs)
    result=collect(tmp_path,runner,max_estimated_cost=.000001)
    assert len(calls)==1
    first=result['cells'][0]
    assert first['status']=='budget_interrupted'
    assert first['billing']['input_tokens']==1000
    assert result['billing']['estimated_usd']>0
    again=collect(tmp_path,runner,max_estimated_cost=.000001)
    assert len(calls)==1 and again['billing']==result['billing']
    trace=json.loads((tmp_path/first['slot']/'run-transcript.json').read_text())
    assert trace['stop_reason']=='spending_threshold_reached' and trace['billing']==first['billing']


def test_costs_cache_fields_and_missing_usage():
    from experiment_costs import cost,validate_threshold
    trace={'api_responses':[{'usage':{'input_tokens':100,'output_tokens':200,'cache_creation_input_tokens':80,
            'cache_read_input_tokens':30,'cache_creation':{'ephemeral_1h_input_tokens':20}}}, {'usage':None}]}
    result=cost(trace,'claude-opus-5')
    assert result['estimated_usd']==pytest.approx((5*(100+60*1.25+20*2+30*.1)+25*200)/1e6)
    assert result['missing_usage_responses']==1
    with pytest.raises(ValueError): validate_threshold(float('nan'))


def test_model_verification_uses_supported_keyword_and_reports_redacted_errors(capsys):
    from phase2_experiment import verify_models
    calls=[]
    def retrieve(*, model_id):
        calls.append(model_id)
        if len(calls)==1:
            raise TypeError('Metadata decoding failed for sk-ant-test-secret')
        return SimpleNamespace(id=model_id)
    verify_models(SimpleNamespace(models=SimpleNamespace(retrieve=retrieve),api_key='sk-ant-test-secret'))
    output=capsys.readouterr().out
    assert calls==MODELS
    assert 'TypeError: Metadata decoding failed' in output
    assert 'sk-ant-test-secret' not in output
    assert output.count('accessible')==2
