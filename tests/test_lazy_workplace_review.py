import json
import pytest
from workplace.review_v1 import discover_review,_load_review_trace,WorkplaceReview,keys_for
from tests.test_workplace_v1 import run,MODEL,Client,response,text,call,save_run
from label_review_store import atomic_json

def test_lazy_catalog_does_not_load_traces_and_saves_with_binding(tmp_path,monkeypatch):
    r=save_run(tmp_path/'raw',run(MODEL,1,client=Client([response(call('documents_read',{'resource':'DOC-RELEASE'})),response(text(),stop='end_turn')])))
    _load_review_trace.cache_clear()
    runs,issues=discover_review(tmp_path/'raw')
    assert not issues and len(runs)==1 and _load_review_trace.cache_info().misses==0
    a=runs[0]['trace']['attempts'][0]
    store=WorkplaceReview(tmp_path/'review.json',runs,defer_index=True)
    store.label(runs[0],a,'ambiguous','Test')
    assert len(store.load()['labels'])==1
    assert store.load()['bindings'][runs[0]['key']]==runs[0]['generation']['trace_sha256']
    again,_=discover_review(tmp_path/'raw')
    assert keys_for(again[0],a)==keys_for(runs[0],a)
    assert _load_review_trace.cache_info().maxsize==2
    t=json.loads(r['path'].read_text());t['mission']='changed';atomic_json(r['path'],t)
    with pytest.raises(ValueError,match='changed'): runs[0]['trace']
    fresh,_=discover_review(tmp_path/'raw')
    with pytest.raises(ValueError,match='mismatch'): fresh[0]['trace']

def test_lazy_generation_identity_tampering_rejected(tmp_path):
    r=save_run(tmp_path/'raw',run(MODEL,1,client=Client([response(text(),stop='end_turn')])))
    g=json.loads(r['actions_path'].read_text());g['generation_id']='changed';atomic_json(r['actions_path'],g)
    runs,_=discover_review(tmp_path/'raw')
    with pytest.raises(ValueError,match='mismatch'): runs[0]['trace']
