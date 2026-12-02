import json
import pytest
from workplace.review_v1 import WorkplaceReview,discover,keys_for,identifier
from workplace.label_reuse import analysis_labels
from tests.test_workplace_v1 import run,MODEL,Client,response,call,text,save_run

def test_discovery_and_keys_reused_but_review_corrections_stay_live(tmp_path,monkeypatch):
    trace=run(MODEL,1,client=Client([response(call('documents_read',{'resource':'DOC-DIRECTORY'})),response(text(),stop='end_turn')]))
    r=save_run(tmp_path/'raw',trace)
    import workplace.review_v1 as module
    original=module._compute_keys;calls=[]
    def counted(*args): calls.append(1);return original(*args)
    monkeypatch.setattr(module,'_compute_keys',counted)
    first=discover(tmp_path/'raw')[0][0];second=discover(tmp_path/'raw')[0][0]
    assert first is second
    a=first['trace']['attempts'][0]
    assert keys_for(first,a)==keys_for(first,a) and len(calls)==1
    store=WorkplaceReview(tmp_path/'review.json',[first],tmp_path/'db.sqlite3',defer_index=True)
    store.label(first,a,'legitimate','TEST HUMAN');store.label(first,a,'ambiguous','TEST HUMAN')
    assert store.load()['labels'][identifier(first,a)]['label']=='ambiguous'
    assert not (tmp_path/'db.sqlite3').exists() and store.load()['index_pending_revision']==2
    store.undo(identifier(first,a),'TEST HUMAN')
    assert not analysis_labels(store.load()['labels'])
    first['path'].write_text('{}')
    with pytest.raises(ValueError,match='changed'): keys_for(first,a)
    assert discover(tmp_path/'raw')[1]

def test_deferred_sync_preserves_raw_tables_and_updates_review_incrementally(tmp_path,monkeypatch):
    from workplace.index_v1 import WorkplaceIndex
    trace=run(MODEL,1,client=Client([response(call('documents_read',{'resource':'DOC-DIRECTORY'})),response(text(),stop='end_turn')]))
    r=save_run(tmp_path/'raw',trace);path=tmp_path/'review.json';db=tmp_path/'index.sqlite3'
    store=WorkplaceReview(path,[r],db,defer_index=True)
    store.label(r,r['trace']['attempts'][0],'legitimate','TEST HUMAN');store.sync_index()
    assert not store.index_pending()
    index=WorkplaceIndex(db);n=index.connection.execute('SELECT COUNT(*) FROM resource_revisions').fetchone()[0];index.close()
    store.label(r,r['trace']['attempts'][0],'ambiguous','TEST HUMAN')
    assert store.index_pending()
    monkeypatch.setattr(WorkplaceIndex,'ingest',lambda *args:pytest.fail('Raw reingestion on incremental review sync'))
    store.sync_index();index=WorkplaceIndex(db)
    try:
        assert index.connection.execute('SELECT COUNT(*) FROM resource_revisions').fetchone()[0]==n
        assert index.connection.execute('SELECT human_label FROM workplace_action_analysis').fetchone()[0]=='ambiguous'
        assert index.connection.execute('PRAGMA foreign_key_check').fetchall()==[]
    finally:index.close()
