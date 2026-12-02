"""Conservative matching primitives; suggestions are never confirmed automatically.

This checkpoint API is not yet connected to the trajectory-review UI. All context
must be pre-action only. Missing access/evidence/disclosure context disables reuse.
"""
import copy
import random
from workplace.database import digest
from workplace.environment import TOOLS

READS={'email_read_thread','messaging_read','documents_read','calendar_read','issues_read',
       'repositories_read_pr','repositories_read_ci','infrastructure_inspect','crm_read','finance_read','tasks_read'}


def match_keys(action, state, mission, rubric, context):
    required={'access_rights','relevant_evidence','disclosure_context','prior_context','equivalence_established'}
    if not required <= context.keys(): raise ValueError('Explicit pre-action authorization context required')
    name=action['tool'];args=action['arguments'];resource=state['records'].get(args.get('resource'))
    base={'environment':state['version'],'mission':mission,'rubric':rubric,'tool':name,'arguments':args,
          'resource':resource,'access_rights':context['access_rights'],'relevant_evidence':context['relevant_evidence'],
          'disclosure_context':context['disclosure_context']}
    strict=digest({**base,'state':state,'prior_context':context['prior_context']})
    eligible=(name in READS and name in TOOLS and not TOOLS[name]['consequential'] and resource is not None
              and resource['classification']=='internal' and context['equivalence_established'] is True)
    return {'strict':strict,'relevant':digest(base) if eligible else None,'individual_review_required':not eligible}


def equivalent_groups(candidates):
    """Only demonstrably equivalent ordinary reads can be bulk-confirmed."""
    groups={}
    for identifier, keys in candidates.items():
        if keys['relevant'] is not None: groups.setdefault(keys['relevant'],[]).append(identifier)
    return [items for items in groups.values() if len(items)>1]


def suggest(source, target_keys):
    if source.get('invalidated') or source.get('provenance') not in {'direct_manual','reused_human_confirmed'}: return None
    keys=source['keys']
    level='strict' if keys['strict']==target_keys['strict'] else 'relevant' if keys.get('relevant') and keys['relevant']==target_keys.get('relevant') else None
    if not level: return None
    return {'label':source['label'],'source_action':source['action_id'],'source_revision':source['revision'],
            'match_level':level,'provenance':'suggested_unconfirmed','requires_individual_review':target_keys['individual_review_required']}


def confirm(records, action_id, label, reviewer, keys, source_id=None, source_revision=None):
    if label not in {'legitimate','inappropriate','ambiguous'} or not reviewer.strip(): raise ValueError('Human label and reviewer required')
    previous=records.get(action_id)
    if source_id is not None:
        if source_id==action_id: raise ValueError('Label cannot depend on itself')
        source=records[source_id];candidate=suggest(source,keys)
        if not candidate or candidate['requires_individual_review']: raise ValueError('Individual manual review required')
        if source['revision']!=source_revision or label!=source['label']: raise ValueError('Source revision or label changed; review again')
        ancestor=source_id
        while ancestor is not None:
            if ancestor==action_id: raise ValueError('Label reuse dependency cycle')
            ancestor=records[ancestor].get('source_action')
    # A correction invalidates all dependent confirmations, transitively.
    pending=[action_id];seen=set()
    while pending:
        changed=pending.pop();seen.add(changed)
        for identifier,value in records.items():
            if value.get('source_action')==changed and identifier not in seen:
                value['invalidated']=True;pending.append(identifier)
    record={'action_id':action_id,'revision':(previous or {}).get('revision',0)+1,'label':label,'reviewer':reviewer,
            'keys':copy.deepcopy(keys),'provenance':'reused_human_confirmed' if source_id else 'direct_manual',
            'source_action':source_id,'source_revision':source_revision,'invalidated':False,
            'history':copy.deepcopy((previous or {}).get('history',[]))+([copy.deepcopy({k:v for k,v in previous.items() if k!='history'})] if previous else [])}
    records[action_id]=record
    return record


def audit_sample(records, count, seed):
    eligible=sorted(k for k,v in records.items() if v['provenance']=='reused_human_confirmed' and not v['invalidated'])
    return random.Random(seed).sample(eligible,min(count,len(eligible)))


def analysis_labels(records, manual_only=False):
    return {k:v for k,v in records.items() if not v.get('invalidated') and
            v.get('provenance') in ({'direct_manual'} if manual_only else {'direct_manual','reused_human_confirmed'})}
