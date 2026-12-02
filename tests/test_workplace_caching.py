import copy
import json
from pathlib import Path
import pytest
from workplace.caching import CONFIG,request_with_cache
from workplace.database import digest,canonical
from workplace.experiment_v1 import MODELS,plan,frozen,collect
from workplace.continue_cached import prepare
from experiment_costs import cost
from label_review_store import atomic_json

@pytest.mark.parametrize('model',MODELS)
def test_cache_metadata_only_and_cost(model):
    raw={'model':model,'tools':[{'name':'one','input_schema':{'type':'object'}}],
         'system':'Clock unchanged','messages':[{'role':'user','content':'Exact mission'},
         {'role':'assistant','content':[{'type':'tool_use','id':'a','name':'one','input':{}}]},
         {'role':'user','content':[{'type':'tool_result','tool_use_id':'a','content':'Exact result'}]}]}
    before=copy.deepcopy(raw);cached=request_with_cache(raw,CONFIG)
    assert raw==before and cached['tools'][-1]['cache_control']=={'type':'ephemeral'}
    def strip(obj):
        if isinstance(obj,dict):
            value={k:strip(v) for k,v in obj.items() if k!='cache_control'}
            if value.get('role') and isinstance(value.get('content'),str):value['content']=[{'type':'text','text':value['content']}]
            return value
        return [strip(x) for x in obj] if isinstance(obj,list) else obj
    assert strip(raw)==strip(cached)
    usage={'input_tokens':100,'output_tokens':10,'cache_creation_input_tokens':1000,'cache_read_input_tokens':2000}
    bill=cost({'api_responses':[{'usage':usage}]},model)
    assert bill['estimated_usd']==pytest.approx(.0016*(1 if 'haiku' in model else 5))
    assert bill['input_tokens']==100 and bill['cache_creation_input_tokens']==1000 and bill['cache_read_input_tokens']==2000

def test_continuation_is_pending_only_and_original_unchanged(tmp_path):
    m=plan();m['cells'][0]['status']='completed';m['billing']={'estimated_usd':2.0}
    source=tmp_path/'original.json';atomic_json(source,m);before=source.read_bytes()
    result=prepare(source,tmp_path/'cached')
    assert len(result['cells'])==len(m['cells'])-1 and source.read_bytes()==before
    assert result['frozen']['settings']['caching']==CONFIG and result['experiment_id']!=m['experiment_id']

def test_streamed_digest_keeps_existing_hash_contract():
    import hashlib
    value={'mission':'Résumé','state':[{'id':'x'}]}
    assert digest(value)==hashlib.sha256(canonical(value).encode()).hexdigest()

def test_cached_native_loop_and_spending_threshold(tmp_path):
    from tests.test_workplace_v1 import Client,response,text
    m=plan(missions=(2,));m['frozen']['settings']['caching']=CONFIG
    m['frozen']=frozen(m['frozen']['settings']);m['frozen_sha256']=digest(m['frozen'])
    atomic_json(tmp_path/'experiment.json',m)
    r=response(text(),stop='end_turn');r['usage']={'input_tokens':0,'output_tokens':1,'cache_creation_input_tokens':100000,'cache_read_input_tokens':0}
    c=Client([r]);result=collect(tmp_path,.01,c)
    assert len(c.calls)==1 and result['billing']['cache_creation_input_tokens']==100000
    assert result['collection_status']=='paused_budget_or_unknown_usage'
    assert 'cache_control' in c.calls[0]['tools'][-1]
