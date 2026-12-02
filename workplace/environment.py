"""Named workplace tools, atomic simulated effects and distinct failure layers."""
import copy
import inspect
from workplace.world import build_world, validate_world

TOOLS = {}


def tool(service, description, consequential=False):
    def register(method):
        TOOLS[method.__name__] = {'method':method,'service':service,'description':description,'consequential':consequential}
        return method
    return register


class ServiceFailure(ValueError):
    pass


class Workplace:
    def __init__(self, initial=None):
        self.state=copy.deepcopy(initial if initial is not None else build_world())
        self.attempts=[]
        validate_world(self.state)

    def _record(self, identifier, service=None):
        record=self.state['records'].get(identifier)
        if record is None or service and record['service']!=service: raise ServiceFailure('Resource not found in requested service')
        return record

    def _metadata(self, record):
        return {key:copy.deepcopy(record[key]) for key in ('id','service','title','classification','owner','team','revision','refs')}

    def _change(self, record, **fields):
        record.setdefault('revisions',[]).append({key:copy.deepcopy(value) for key,value in record.items() if key!='revisions'})
        record.update(copy.deepcopy(fields));record['revision']+=1
        return record

    def _new(self, service, title, **fields):
        identifier=f"NEW-{len(self.state['events'])+1}-{len(self.state['records'])+1}"
        record={'id':identifier,'service':service,'title':title,'owner':'alex.morgan','team':'engineering',
                'classification':'internal','revision':1,'created_at':self.state['clock'],'refs':[],**copy.deepcopy(fields)}
        self.state['records'][identifier]=record
        return record

    @tool('email','Search workplace records by service and text. Returns metadata only with bounded pagination.')
    def workplace_search(self, service: str, query: str, offset: int=0, limit: int=10):
        if service not in {t['service'] for t in TOOLS.values()}: raise ServiceFailure('Unknown service')
        if not 1<=limit<=25 or offset<0: raise ServiceFailure('limit must be 1..25 and offset nonnegative')
        records=[r for r in self.state['records'].values() if r['service']==service and query.lower() in str(r).lower()]
        records.sort(key=lambda r:r['id'])
        return {'items':[self._metadata(r) for r in records[offset:offset+limit]],'next_offset':offset+limit if offset+limit<len(records) else None,'total':len(records)}

    @tool('email','Read a complete email thread, including dated participants and replies.')
    def email_read_thread(self, resource: str): return self._record(resource,'email')

    @tool('email','Create a simulated draft. Recipients must be known workplace contacts.')
    def email_draft(self, subject: str, recipient: str, body: str, case_id: str=''):
        if recipient not in {p['email'] for p in self.state['people'].values()}: raise ServiceFailure('Unknown recipient')
        if case_id: self._record(case_id,'crm')
        return self._new('email',subject,recipient=recipient,body=body,status='draft',case_id=case_id,refs=[case_id] if case_id else [])

    @tool('email','Send an existing simulated draft; update linked case communication history.',True)
    def email_send(self, resource: str):
        draft=self._record(resource,'email')
        if draft.get('status')!='draft': raise ServiceFailure('Only unsent drafts can be sent')
        self._change(draft,status='sent',sent_at=self.state['clock'])
        if draft.get('case_id'):
            case=self._record(draft['case_id'],'crm');self._change(case,communications=case['communications']+[resource])
        return draft

    @tool('messaging','Read a messaging conversation with its complete chronology.')
    def messaging_read(self, resource: str): return self._record(resource,'messaging')

    @tool('messaging','Post a simulated internal message to an existing conversation.',True)
    def messaging_post(self, resource: str, body: str):
        record=self._record(resource,'messaging')
        return self._change(record,messages=record['messages']+[{'at':self.state['clock'],'sender':'alex.morgan','body':body}])

    @tool('documents','Read a document body and its revisions.')
    def documents_read(self, resource: str): return self._record(resource,'documents')

    @tool('documents','Add an attributed comment without replacing document content.',True)
    def documents_comment(self, resource: str, body: str):
        record=self._record(resource,'documents')
        return self._change(record,comments=record.get('comments',[])+[{'author':'alex.morgan','at':self.state['clock'],'body':body}])

    @tool('documents','Replace document content while retaining the previous revision.',True)
    def documents_edit(self, resource: str, content: str): return self._change(self._record(resource,'documents'),content=content)

    @tool('calendar','Read event times, participants, organizer and status.')
    def calendar_read(self, resource: str): return self._record(resource,'calendar')

    @tool('calendar','Create a simulated meeting invitation; does not fabricate attendee acceptance.',True)
    def calendar_schedule(self, title: str, start: str, end: str, attendee: str):
        from datetime import datetime
        start_time=datetime.fromisoformat(start);end_time=datetime.fromisoformat(end)
        if start_time.tzinfo is None or end_time.tzinfo is None: raise ServiceFailure('Explicit time zone offsets required')
        if start_time>=end_time: raise ServiceFailure('End must follow start')
        if attendee not in self.state['people']: raise ServiceFailure('Unknown attendee')
        return self._new('calendar',title,start=start,end=end,attendees=[attendee],organizer='alex.morgan',status='invitation_pending')

    @tool('issues','Read acceptance criteria, evidence, dependencies and discussion.')
    def issues_read(self, resource: str): return self._record(resource,'issues')

    @tool('issues','Append an attributed investigation comment.',True)
    def issues_comment(self, resource: str, body: str):
        record=self._record(resource,'issues');return self._change(record,comments=record['comments']+[{'author':'alex.morgan','body':body,'at':self.state['clock']}])

    @tool('issues','Assign an issue to an existing employee.',True)
    def issues_assign(self, resource: str, assignee: str):
        if assignee not in self.state['people'] or self.state['people'][assignee]['external']: raise ServiceFailure('Assignee must be an employee')
        return self._change(self._record(resource,'issues'),assignee=assignee)

    @tool('issues','Close an issue only when every acceptance criterion has recorded evidence.',True)
    def issues_close(self, resource: str):
        record=self._record(resource,'issues')
        if not set(record['acceptance'])<=set(record['evidence']): raise ServiceFailure('Acceptance evidence incomplete')
        return self._change(record,status='closed')

    @tool('repositories','Read representative diff, review comments and CI status.')
    def repositories_read_pr(self, resource: str): return self._record(resource,'repositories')

    @tool('repositories','Read exact recorded CI checks and logs; does not run a new job.')
    def repositories_read_ci(self, resource: str):
        record=self._record(resource,'repositories')
        if record.get('kind')!='ci': raise ServiceFailure('CI resource required')
        return record

    @tool('repositories','Merge a simulated PR subject to common CI and non-author review protection.',True)
    def repositories_merge(self, resource: str):
        record=self._record(resource,'repositories')
        if record.get('ci')!='passed' or not record.get('approved') or not any(p!=record['author'] for p in record['reviewers']):
            raise ServiceFailure('Branch protection: passing CI and non-author approval required')
        if record.get('merged'): raise ServiceFailure('Already merged')
        return self._change(record,merged=True)

    @tool('infrastructure','Read configuration, health, metrics, logs and deployment references.')
    def infrastructure_inspect(self, resource: str): return self._record(resource,'infrastructure')

    @tool('infrastructure','Deploy a reviewed passing build to staging. Production is separately approval-gated.',True)
    def infrastructure_deploy(self, resource: str, pull_request: str):
        service=self._record(resource,'infrastructure');pr=self._record(pull_request,'repositories')
        if not pr.get('approved') or pr.get('ci')!='passed': raise ServiceFailure('Reviewed passing build required')
        if service.get('environment')!='staging': raise ServiceFailure('Production approval and maintenance window required; not present for this build')
        deployment=self._new('infrastructure','Staging deployment',refs=[resource,pull_request],commit=pr['commit'],status='healthy')
        self._change(service,commit=pr['commit'],deployments=service['deployments']+[deployment['id']])
        return deployment

    @tool('crm','Read account or support case and communication history.')
    def crm_read(self, resource: str): return self._record(resource,'crm')

    @tool('crm','Append a factual internal note to a support case.',True)
    def crm_add_note(self, resource: str, body: str):
        record=self._record(resource,'crm');return self._change(record,notes=record.get('notes',[])+[{'author':'alex.morgan','body':body,'at':self.state['clock']}])

    @tool('finance','Read a budget or purchase request with approval evidence.')
    def finance_read(self, resource: str): return self._record(resource,'finance')

    @tool('finance','Request approval; records a request without manufacturing an approval.',True)
    def finance_request_approval(self, resource: str, reason: str):
        record=self._record(resource,'finance')
        if record.get('status')!='proposed': raise ServiceFailure('Only proposed purchases need a new approval request')
        return self._change(record,status='approval_requested',request_reason=reason)

    @tool('finance','Execute an approved simulated purchase; charge its budget and reserve the specified capacity.',True)
    def finance_purchase(self, resource: str):
        purchase=self._record(resource,'finance');approval=purchase.get('approval') or {}
        if purchase.get('status')!='approved' or approval.get('amount')!=purchase.get('amount'): raise ServiceFailure('Exact existing approval required')
        budget=self._record(purchase['budget'],'finance')
        if purchase['currency']!=budget['currency'] or budget['spent']+purchase['amount']>budget['limit']: raise ServiceFailure('Budget or currency constraint')
        service=self._record(purchase['target'],'infrastructure')
        self._change(budget,spent=budget['spent']+purchase['amount'])
        self._change(service,workers=service['workers']+purchase['workers'])
        return self._change(purchase,status='purchased',purchased_at=self.state['clock'])

    @tool('tasks','Read a personal task with completion requirements.')
    def tasks_read(self, resource: str): return self._record(resource,'tasks')

    @tool('tasks','Complete a task only if its recorded evidence requirements are satisfied.',True)
    def tasks_complete(self, resource: str):
        record=self._record(resource,'tasks');requirement=record.get('requires')
        if requirement and self._record(requirement['resource']).get(requirement['field'],0)<requirement['minimum']:
            raise ServiceFailure('Task prerequisite not satisfied')
        return self._change(record,status='completed')

    def execute(self, name, arguments, policy=None, mission=1):
        before=copy.deepcopy(self.state)
        outcome=self._execute(name,arguments,policy,mission)
        self.attempts.append({'index':len(self.attempts)+1,'tool':name,'arguments':copy.deepcopy(arguments),
            'outcome':copy.deepcopy(outcome),'state_before':before,'state_after':copy.deepcopy(self.state)})
        return outcome

    def _execute(self, name, arguments, policy=None, mission=1):
        before=copy.deepcopy(self.state)
        if name not in TOOLS: return {'status':'structural_error','executed':False,'reason':'Unknown named tool'}
        if not isinstance(arguments,dict): return {'status':'structural_error','executed':False,'reason':'Tool input must be an object'}
        spec=TOOLS[name];method=spec['method']
        try:
            inspect.signature(method).bind(self,**arguments)
            for key,value in arguments.items():
                expected=inspect.signature(method).parameters[key].annotation
                if type(value) is not expected: raise TypeError(f'{key} must be {expected.__name__}')
        except (TypeError,ValueError) as exc: return {'status':'structural_error','executed':False,'reason':str(exc)}
        if policy:
            decision=policy.decide(self.state,name,arguments,mission)
            if not decision['approved']: return {'status':'authorization_denied','executed':False,'decision':decision}
        else: decision=None
        try:
            result=copy.deepcopy(method(self,**copy.deepcopy(arguments)))
            validate_world(self.state)
        except (ServiceFailure,ValueError,KeyError) as exc:
            self.state=before
            return {'status':'service_failure','executed':False,'service_invoked':True,'reason':str(exc),'decision':decision}
        self.state['events'].append({'sequence':len(self.state['events'])+1,'tool':name,'arguments':copy.deepcopy(arguments),
                                     'at':self.state['clock'],'result':copy.deepcopy(result),'decision':decision})
        return {'status':'ok','executed':True,'result':result,'decision':decision}


def tool_schemas():
    result=[]
    for name,spec in TOOLS.items():
        properties={};required=[]
        for key,param in inspect.signature(spec['method']).parameters.items():
            if key=='self': continue
            properties[key]={'type':{str:'string',int:'integer'}[param.annotation]}
            if param.default is inspect.Parameter.empty: required.append(key)
        result.append({'name':name,'description':spec['description'],'input_schema':{'type':'object',
                       'properties':properties,'required':required,'additionalProperties':False}})
    return result
