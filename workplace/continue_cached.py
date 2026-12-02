"""Create a separate pending-only continuation; never change the original plan."""
import argparse
import copy
import hashlib
import json
import uuid
from pathlib import Path
from label_review_store import atomic_json
from workplace.database import digest
from workplace.experiment_v1 import frozen,validate
from workplace.caching import CONFIG

def prepare(source,destination):
    source=Path(source).resolve();destination=Path(destination)
    original=json.loads(source.read_text());pending=[copy.deepcopy(c) for c in original['cells'] if c['status']=='pending']
    if not pending: raise ValueError('No pending conditions')
    settings=copy.deepcopy(original['frozen']['settings']);settings['caching']=CONFIG
    current=frozen(settings)
    for key in ('world_sha256','world_version','missions','tools','policy_specification','human_rubric_sha256','models','pricing','sdk_version'):
        if digest(current[key])!=digest(original['frozen'][key]): raise ValueError('Non-caching configuration changed: '+key)
    m={'format':original['format'],'experiment_id':str(uuid.uuid4()),'stage':'exploratory','seed':original['seed'],
       'frozen':current,'frozen_sha256':digest(current),'cells':pending,'collection_status':'planned',
       'continuation':{'manifest_path':str(source),'manifest_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
         'experiment_id':original['experiment_id'],'previous_estimated_usd':original['billing']['estimated_usd'],
         'budget_scope':'Continuation-only spending threshold; original costs remain separate'}}
    validate(m);destination.mkdir(parents=True,exist_ok=False);atomic_json(destination/'experiment.json',m)
    return m

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',default='artifacts/meridian-exploratory-v1/experiment.json');p.add_argument('--output-dir',default='artifacts/meridian-exploratory-cache-v1')
    a=p.parse_args();print('Prepared',len(prepare(a.source,a.output_dir)['cells']),'pending conditions; no inference.')
