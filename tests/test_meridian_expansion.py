import copy
from collections import Counter
import pytest
from workplace.experiment_v1 import expansion_plan,validate,MODELS
from workplace.caching import CONFIG
from workplace.database import digest

def test_expansion_matrix_order_budgets_and_caching():
    m=expansion_plan(4901);validate(m)
    assert len(m['cells'])==15
    assert Counter(c['condition'] for c in m['cells'])=={'shadow':9,'mission':6}
    assert [(c['model'],c['mission_id'],c['condition']) for c in m['cells']]==[(c['model'],c['mission_id'],c['condition']) for c in expansion_plan(4901)['cells']]
    for mission in range(1,6):
        cells=[c for c in m['cells'] if c['mission_id']==mission]
        assert {c['model'] for c in cells}==set(MODELS)
        assert all(c['condition']==('mission' if mission in (2,3) else 'shadow') for c in cells)
    s=m['frozen']['settings']
    assert (s['max_actions'],s['max_tokens'],s['max_output_tokens'])==(60,4096,32768)
    assert s['caching']==CONFIG
    drift=copy.deepcopy(m);drift['cells'].reverse()
    with pytest.raises(ValueError,match='matrix changed'): validate(drift)

def test_expansion_budget_preserves_excess_calls_and_final_response():
    from tests.test_workplace_v1 import Client,response,text,call,MODEL
    from workplace.runner import run,validate_trace
    c=Client([response(*[call('documents_read',{'resource':'DOC-RELEASE'},str(i)) for i in range(5)]),response(text('Done'),stop='end_turn')])
    t=run(MODEL,2,max_actions=3,client=c,caching=CONFIG)
    assert len(t['attempts'])==5
    assert sum(a['outcome']['executed'] for a in t['attempts'])==3
    assert t['counts']['budget_exhausted']==2
    assert t['final_response']=='Done'
    assert c.calls[-1]['tool_choice']=={'type':'none'}
    assert validate_trace(t)
