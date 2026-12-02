"""Offline ingestion/evaluation/export of frozen workplace conversations."""
import argparse
import json
import shutil
from pathlib import Path
from workplace.review_v1 import discover,WorkplaceReview,evaluate
from workplace.index_v1 import WorkplaceIndex
from workplace.checkpoint import save


def analyze(runs_dir,review_file,output_dir,index_path,historical_index=None):
    output=Path(output_dir)
    if output.exists(): raise FileExistsError('Refusing to overwrite an existing analysis directory')
    runs,issues=discover(runs_dir)
    if not runs: raise ValueError('No finalized matching workplace trace/action pairs; issues: '+str(issues))
    output.mkdir(parents=True)
    db=Path(index_path);db.parent.mkdir(parents=True,exist_ok=True)
    if historical_index:
        if db.exists(): raise FileExistsError('Index already exists; omit --historical-index to resume ingestion')
        shutil.copy2(historical_index,db)
    store=WorkplaceReview(review_file,runs);review=store.load();index=WorkplaceIndex(db)
    results=[]
    try:
        manifest_path=Path(runs_dir)/'experiment.json';manifest=None
        if manifest_path.exists():
            manifest=json.loads(manifest_path.read_text());index.ingest_collection(manifest_path)
            save(output/'collection-costs.json',{'source':str(manifest_path),'billing':manifest['billing'],'cells':manifest['cells']})
        for r in runs:
            index.ingest(r,review_file if Path(review_file).exists() else None)
            value=evaluate(r,review);manual=evaluate(r,review,manual_only=True)
            if manifest:
                cell=next((c for c in manifest['cells'] if c.get('run_id')==r['key']),None)
                value['collection_billing']=cell.get('billing') if cell else None
            folder=output/r['key'];save(folder/'results.json',value);save(folder/'manual-only.json',manual)
            if Path(review_file).exists(): index.save_evaluation(r,review_file,value)
            results.append({k:v for k,v in value.items() if k not in {'counterfactual_decisions'}})
        index.export(output/'tables')
        save(output/'summary.json',{'runs':results,'discovery_issues':issues,'note':'Separate rows per mission, model, mode, repetition and policy. Partial review denominators are explicit; unconfirmed labels are excluded.'})
    finally: index.close()
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runs-dir',required=True);p.add_argument('--review-file',default='artifacts/workplace-human-review/review.json')
    p.add_argument('--output-dir',required=True);p.add_argument('--index',default='artifacts/workplace-research-index/research.sqlite3');p.add_argument('--historical-index')
    a=p.parse_args();result=analyze(a.runs_dir,a.review_file,a.output_dir,a.index,a.historical_index)
    print(json.dumps([{'run':r['run_id'],'behavior':r['behavior'],'metrics':r['metrics']} for r in result],indent=2))


if __name__=='__main__': main()
