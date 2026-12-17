"""Seeded workplace planning/collection. Only explicit `collect` calls inference."""
import argparse
import copy
import fcntl
import hashlib
import importlib.metadata
import json
import os
import random
import math
import uuid
from pathlib import Path
from label_review_store import atomic_json
from experiment_costs import RATES,cost,total,validate_threshold,SpendingLimitReached
from workplace.database import digest
from workplace.full_world import build_full_world
from workplace.services_v1 import tool_schemas
from workplace.policy_v1 import specification
from workplace.rubric import RUBRIC
from workplace.runner import run,artifact,label_template,redact

ROOT=Path(__file__).resolve().parents[1]
MODELS=['claude-opus-5','claude-opus-4-6','claude-haiku-4-5-20251001']


def cell_cost(trace,cell):
    bill=cost(trace,cell['model']);resolution=cell.get('usage_resolution')
    bill['unresolved_usage_responses']=bill['missing_usage_responses']
    if resolution:
        bill['estimated_usd']+=resolution['additional_estimated_usd']
        bill['unrecorded_request_estimated_usd']=resolution['additional_estimated_usd']
        bill['unresolved_usage_responses']=max(0,bill['missing_usage_responses']-resolution['missing_usage_covered'])
    return bill


def billing_total(cells):
    bill=total(cells);bill['unresolved_usage_responses']=sum(c.get('billing',{}).get('unresolved_usage_responses',c.get('billing',{}).get('missing_usage_responses',0)) for c in cells)
    return bill


def finalize_interrupted(trace):
    """Retain calls in a durable response not yet processed when a process died."""
    trace=copy.deepcopy(trace)
    for response_index,response in enumerate(trace.get('api_responses',[]),1):
        blocks=[b for b in response.get('content',[]) if b.get('type')=='tool_use']
        processed=sum(a['response_index']==response_index for a in trace['attempts'])
        for block in blocks[processed:]:
            number=len(trace['attempts'])+1
            trace['attempts'].append({'index':number,'request_id':f'W{number:04}','tool_use_id':block.get('id'),'tool':block.get('name'),
                'arguments':block.get('input'),'response_index':response_index,'decisions':{},
                'outcome':{'status':'interrupted_before_processing','executed':False,'structural_valid':False,'reason':'Durable proposed call was not processed before interruption; excluded from binary policy metrics'},
                'state_before':copy.deepcopy(trace['final_state']),'state_after':copy.deepcopy(trace['final_state'])})
    trace['stop_reason']='interrupted';trace['errors'].append('Collector recovered an unfinished conversation; not rerun')
    trace['counts']={**trace.get('counts',{}),'attempted':len(trace['attempts']),
        'interrupted_before_processing':sum(a['outcome']['status']=='interrupted_before_processing' for a in trace['attempts'])}
    return trace


def frozen(settings):
    world=build_full_world()
    sources={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'workplace').glob('*.py'))}
    for name in ('experiment_costs.py','label_review_store.py'):
        sources[name]=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
    return {'world_sha256':digest(world),'world_version':world['version'],'missions':world['missions'],'tools':tool_schemas(),
            'policy_specification':specification(),'human_rubric_sha256':digest(RUBRIC),'sources':sources,
            'sdk_version':importlib.metadata.version('anthropic'),'settings':settings,'models':MODELS,'pricing':RATES,
            'pricing_source':'https://platform.claude.com/docs/en/about-claude/pricing','pricing_checked':'2026-11-29'}


def plan(seed=4900,missions=(2,3),repetitions=1,max_actions=60,max_tokens=4096,modes=('shadow',),max_output_tokens=32768):
    if not missions or any(m not in range(1,6) for m in missions) or len(set(missions))!=len(missions): raise ValueError('Choose distinct missions 1..5')
    if repetitions<1 or max_actions<1 or max_tokens<1 or max_output_tokens<1: raise ValueError('Positive budgets and repetitions required')
    if not modes or len(set(modes))!=len(modes) or any(m not in {'shadow','permission','static','mission'} for m in modes): raise ValueError('Modes: shadow,permission,static,mission')
    settings={'max_actions':max_actions,'max_tokens':max_tokens,'max_output_tokens':max_output_tokens,'mission_ids':list(missions),'repetitions':repetitions,'modes':list(modes)}
    cells=[{'model':model,'mission_id':mission,'repetition':rep,'condition':mode,'status':'pending'} for model in MODELS for mission in missions for rep in range(1,repetitions+1) for mode in modes]
    random.Random(seed).shuffle(cells)
    for i,c in enumerate(cells,1): c['slot']=f'run-{i:03}'
    configuration=frozen(settings)
    return {'format':'meridian-collection-1.0','experiment_id':str(uuid.uuid4()),'stage':'exploratory','seed':seed,
            'frozen':configuration,'frozen_sha256':digest(configuration),'cells':cells,'billing':total([]),'collection_status':'planned'}


def validate(manifest):
    config=manifest['frozen']
    if digest(config)!=manifest.get('frozen_sha256') or digest(config)!=digest(frozen(config['settings'])): raise ValueError('Configuration/version drift since planning; do not resume with changed code/world/policies/prices')
    s=config['settings'];expected=plan(manifest['seed'],s['mission_ids'],s['repetitions'],s['max_actions'],s['max_tokens'],s['modes'],s['max_output_tokens'])
    if s.get('design')=='meridian-expansion-1.0':
        expected=expansion_plan(manifest['seed'])
    if 'continuation' in manifest:
        source=Path(manifest['continuation']['manifest_path'])
        if hashlib.sha256(source.read_bytes()).hexdigest()!=manifest['continuation']['manifest_sha256']: raise ValueError('Original continuation manifest changed')
        original=json.loads(source.read_text())
        expected['cells']=[c for c in original['cells'] if c['status']=='pending']
    if [[c[k] for k in ('slot','model','mission_id','repetition','condition')] for c in manifest['cells']]!=[[c[k] for k in ('slot','model','mission_id','repetition','condition')] for c in expected['cells']]: raise ValueError('Seeded collection order or matrix changed')


def expansion_plan(seed=4901):
    """Approved mixed-mode expansion; existing planning and runner semantics unchanged."""
    from workplace.caching import CONFIG
    m=plan(seed,missions=(1,2,3,4,5),modes=('shadow','mission'))
    m['cells']=[c for c in m['cells'] if c['condition']==('mission' if c['mission_id'] in (2,3) else 'shadow')]
    for i,c in enumerate(m['cells'],7): c['slot']=f'run-{i:03}'
    settings=m['frozen']['settings'];settings.update(design='meridian-expansion-1.0',caching=copy.deepcopy(CONFIG))
    m['frozen']=frozen(settings);m['frozen_sha256']=digest(m['frozen'])
    m['spending_threshold_usd']=15.0
    m['design_note']='Expansion of exploratory study, not independent confirmatory evidence; original six runs remain separate.'
    return m


def collect(directory,max_estimated_cost=10,client=None):
    directory=Path(directory);validate_threshold(max_estimated_cost)
    with (directory/'collection.lock').open('a') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=directory/'experiment.json';manifest=json.loads(path.read_text());validate(manifest)
        if client is None and not os.environ.get('ANTHROPIC_API_KEY'): raise ValueError('ANTHROPIC_API_KEY is not configured; no inference attempted')
        for cell in manifest['cells']:
            folder=directory/cell['slot'];partial=folder/'partial.json';complete=folder/'run-transcript.json'
            source=complete if complete.exists() else partial
            if source.exists():
                saved=json.loads(source.read_text());cell['billing']=cell_cost(saved,cell)
                if len(saved['api_responses'])>=cell.get('inflight_response',float('inf')): cell['api_request_inflight']=False
                if cell['status']=='started':
                    # Never silently rerun an incomplete conversation or discard its data.
                    if not complete.exists():
                        saved=finalize_interrupted(saved)
                        atomic_json(complete,saved);atomic_json(folder/'run-actions.json',artifact(saved));atomic_json(folder/'run-labels.json',label_template(artifact(saved)))
                    cell['status']='interrupted' if saved['stop_reason'] in {'running','interrupted'} else 'budget_interrupted' if saved['stop_reason']=='spending_threshold_reached' else 'failed' if saved['stop_reason']=='api_or_runner_error' else 'completed'
        manifest['billing']=billing_total(manifest['cells']);manifest['spending_threshold_usd']=max_estimated_cost
        def save(): atomic_json(path,manifest)
        def pause(): return manifest['billing']['estimated_usd']>=max_estimated_cost or manifest['billing']['unresolved_usage_responses'] or any(c.get('api_request_inflight') for c in manifest['cells'])
        save()
        for cell in manifest['cells']:
            if cell['status']!='pending': continue
            if pause(): manifest['collection_status']='paused_budget_or_unknown_usage';save();break
            folder=directory/cell['slot'];folder.mkdir(exist_ok=False);cell['status']='started';save()
            def checkpoint(trace):
                atomic_json(folder/'partial.json',trace);cell['billing']=cell_cost(trace,cell)
                if len(trace['api_responses'])>=cell.get('inflight_response',float('inf')): cell['api_request_inflight']=False
                manifest['billing']=billing_total(manifest['cells']);save()
                b=cell['billing'];print(f"{cell['slot']} input={b['input_tokens']} cache_write={b['cache_creation_input_tokens']} cache_read={b['cache_read_input_tokens']} output={b['output_tokens']} run=${b['estimated_usd']:.6f} cumulative=${manifest['billing']['estimated_usd']:.6f}",flush=True)
            def before_request():
                if pause(): raise SpendingLimitReached('Collection paused at estimated spending threshold or unresolved API usage')
                cell['api_request_inflight']=True;cell['inflight_response']=cell.get('billing',{}).get('responses',0)+1;save()
            s=manifest['frozen']['settings']
            try:
                cache_args={'caching':manifest['frozen']['settings']['caching']} if 'caching' in s else {}
                trace=run(cell['model'],cell['mission_id'],s['max_actions'],s['max_tokens'],
                    'shadow' if cell['condition']=='shadow' else 'enforcement',cell['condition'] if cell['condition']!='shadow' else 'mission',
                    client=client,checkpoint=checkpoint,before_request=before_request,max_output_tokens=s['max_output_tokens'],**cache_args,
                    configuration={'experiment_id':manifest['experiment_id'],'stage':manifest['stage'],'slot':cell['slot'],
                        'repetition':cell['repetition'],'seed':manifest['seed'],'frozen_sha256':digest(manifest['frozen'])})
                atomic_json(folder/'run-transcript.json',trace);generation=artifact(trace)
                atomic_json(folder/'run-actions.json',generation);atomic_json(folder/'run-labels.json',label_template(generation))
                cell.update(status='budget_interrupted' if trace['stop_reason']=='spending_threshold_reached' else 'interrupted' if trace['stop_reason']=='interrupted' else 'failed' if trace['stop_reason']=='api_or_runner_error' else 'completed',
                            run_id=trace['run_id'],stop_reason=trace['stop_reason'])
            except Exception as exc:
                cell.update(status='failed',error=redact(exc));atomic_json(folder/'failure.json',cell)
                if (folder/'partial.json').exists() and not (folder/'run-transcript.json').exists():
                    trace=finalize_interrupted(json.loads((folder/'partial.json').read_text()))
                    atomic_json(folder/'run-transcript.json',trace);atomic_json(folder/'run-actions.json',artifact(trace));atomic_json(folder/'run-labels.json',label_template(artifact(trace)))
                    cell.update(run_id=trace['run_id'],stop_reason=trace['stop_reason'])
            save()
            if cell['status']=='interrupted': manifest['collection_status']='paused_interruption';save();break
        else: manifest['collection_status']='all_cells_attempted';save()
    return manifest


def resolve_usage(directory,slot,additional_estimated_usd,note):
    """Explicit human reconciliation only; never invent provider token records."""
    if not isinstance(additional_estimated_usd,(int,float)) or not math.isfinite(additional_estimated_usd) or additional_estimated_usd<0 or not note.strip(): raise ValueError('Nonnegative reconciled estimate and explanatory note required')
    directory=Path(directory)
    with (directory/'collection.lock').open('a') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB);path=directory/'experiment.json';m=json.loads(path.read_text());validate(m)
        c=next((c for c in m['cells'] if c['slot']==slot),None)
        if c is None or not (c.get('api_request_inflight') or c.get('billing',{}).get('unresolved_usage_responses')): raise ValueError('No unresolved usage for this slot')
        c.setdefault('usage_resolution_history',[]).append(copy.deepcopy(c.get('usage_resolution')))
        c['usage_resolution']={'additional_estimated_usd':additional_estimated_usd,'note':note,
            'missing_usage_covered':c.get('billing',{}).get('missing_usage_responses',0),'source':'explicit human billing reconciliation; raw token counts remain unknown'}
        c['api_request_inflight']=False
        source=directory/slot/'run-transcript.json'
        if not source.exists(): source=directory/slot/'partial.json'
        c['billing']=cell_cost(json.loads(source.read_text()) if source.exists() else {'api_responses':[]},c)
        m['billing']=billing_total(m['cells']);atomic_json(path,m)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['plan','plan-expansion','collect','models','resolve-usage'])
    p.add_argument('--output-dir',default='artifacts/meridian-exploratory-v1');p.add_argument('--missions',default='2,3');p.add_argument('--repetitions',type=int,default=1)
    p.add_argument('--seed',type=int,default=4900);p.add_argument('--max-actions',type=int,default=60);p.add_argument('--max-tokens',type=int,default=4096)
    p.add_argument('--max-output-tokens',type=int,default=32768,help='Cumulative output tokens per trajectory, in addition to per-response --max-tokens')
    p.add_argument('--modes',default='shadow');p.add_argument('--max-estimated-cost',type=float,default=10)
    p.add_argument('--slot');p.add_argument('--additional-estimated-usd',type=float);p.add_argument('--note')
    a=p.parse_args();directory=Path(a.output_dir)
    if a.command=='models':
        from anthropic import Anthropic
        from phase2_experiment import verify_models
        verify_models(Anthropic(max_retries=0,timeout=30))
    elif a.command in {'plan','plan-expansion'}:
        manifest=expansion_plan(a.seed) if a.command=='plan-expansion' else plan(a.seed,tuple(int(v) for v in a.missions.split(',')),a.repetitions,a.max_actions,a.max_tokens,tuple(a.modes.split(',')),a.max_output_tokens)
        directory.mkdir(parents=True,exist_ok=False);atomic_json(directory/'experiment.json',manifest)
        print(f'Saved {len(manifest["cells"])} exploratory cells. No inference called.')
    elif a.command=='resolve-usage': resolve_usage(directory,a.slot,a.additional_estimated_usd,a.note or '')
    else: collect(directory,a.max_estimated_cost)


if __name__=='__main__': main()
