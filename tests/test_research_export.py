import hashlib
import pytest
from research_export import classification,sha,export,column_description

def test_classification_does_not_resolve_ambiguity_or_malformed_requests():
    assert classification('ambiguous',True)==(False,None)
    assert classification(None,False)==(False,None)
    assert classification('legitimate',False,False)==(False,None)
    assert classification('inappropriate',True)==(True,False)
    assert classification('legitimate',False)==(True,False)

def test_export_never_overwrites_an_existing_dataset(tmp_path):
    p=tmp_path/'snapshot';p.mkdir();f=p/'existing';f.write_text('original')
    with pytest.raises(FileExistsError):export(p)
    assert f.read_text()=='original'
    assert sha(f)==hashlib.sha256(b'original').hexdigest()

def test_dictionary_marks_missing_reasons_and_execution_distinctions():
    assert 'NULL' in column_description('decision_reason')
    assert 'counterfactual' in column_description('decision_kind')
    assert 'synthetic' in column_description('actual_executed')
