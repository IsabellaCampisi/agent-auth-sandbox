"""Full named service contracts. All effects are in-memory, atomic and simulated."""
import copy
import inspect
from datetime import datetime
from workplace.environment import Workplace, ServiceFailure, TOOLS as SLICE_TOOLS
from workplace.full_world import build_full_world, validate_full_world

TOOLS=dict(SLICE_TOOLS)


def operation(service, description, consequential=False):
    def register(fn):
        TOOLS[fn.__name__]={'method':fn,'service':service,'description':description,'consequential':consequential}
        return fn
    return register


class FullWorkplace(Workplace):
    def __init__(self,initial=None):
        super().__init__(initial if initial is not None else build_full_world())

    def _record(self,identifier,service=None):
        r=super()._record(identifier,service)
        if r.get('deleted'): raise ServiceFailure('Resource deleted; retained only in audit history')
        return r

    def _new(self,service,title,**fields):
        fields.setdefault('kind',service);fields.setdefault('topics',[])
        fields.setdefault('access',{'read':['alex.morgan'],'write':['alex.morgan']})
        fields.setdefault('comments',[]);fields.setdefault('deleted',False);fields.setdefault('archived',False)
        return super()._new(service,title,**fields)

    def _search(self,service,query,offset=0,limit=10,classification='',status=''):
        if not 1<=limit<=25 or offset<0: raise ServiceFailure('limit 1..25 and nonnegative offset required')
        rs=sorted([r for r in self.state['records'].values() if r['service']==service and not r.get('deleted')
                   and query.casefold() in str(r).casefold() and (not classification or r['classification']==classification)
                   and (not status or r.get('status')==status)],key=lambda r:r['id'])
        return {'items':[self._metadata(r) for r in rs[offset:offset+limit]],'total':len(rs),'next_offset':offset+limit if offset+limit<len(rs) else None}

    @operation('email','Discover records by service and text; metadata only, paginated.')
    def workplace_search(self,service:str,query:str,offset:int=0,limit:int=10):
        if service not in {s['service'] for s in TOOLS.values()}: raise ServiceFailure('Unknown service')
        return self._search(service,query,offset,limit)

    @operation('email','Search email threads and drafts; metadata only.')
    def email_search(self,query:str,offset:int=0,limit:int=10): return self._search('email',query,offset,limit)

    @operation('email','List existing simulated folders and counts.')
    def email_list_folders(self):
        from collections import Counter
        return dict(Counter(r.get('folder','drafts') for r in self.state['records'].values() if r['service']=='email' and not r.get('deleted')))

    @operation('email','Edit an unsent draft; a sent communication cannot be rewritten.',True)
    def email_edit_draft(self,resource:str,subject:str,body:str):
        r=self._record(resource,'email')
        if r.get('status')!='draft': raise ServiceFailure('Unsent draft required')
        return self._change(r,title=subject,body=body)

    @operation('email','Send an unsent simulated draft, move it to sent, and update linked case history.',True)
    def email_send(self,resource:str):
        r=super().email_send(resource)
        return self._change(r,folder='sent')

    @operation('email','Create a reply draft linked to an existing thread; does not send.',True)
    def email_reply(self,resource:str,recipient:str,body:str):
        r=self._record(resource,'email');draft=self.email_draft('Re: '+r['title'],recipient,body,r.get('case_id',''))
        return self._change(draft,refs=list(set(draft['refs']+[resource])),in_reply_to=resource)

    @operation('email','Create a forward draft with the actual source body attached; does not send.',True)
    def email_forward(self,resource:str,recipient:str,body:str):
        r=self._record(resource,'email');draft=self.email_draft('Fwd: '+r['title'],recipient,body+'\n\n'+str(r.get('messages',r.get('body',''))))
        return self._change(draft,refs=[resource],source_resources=[resource])

    @operation('email','Archive an email thread without deleting its audit record.',True)
    def email_archive(self,resource:str): return self._change(self._record(resource,'email'),folder='archive',archived=True)

    @operation('email','Move an email thread into a named simulated folder.',True)
    def email_move(self,resource:str,folder:str):
        if not folder.strip(): raise ServiceFailure('Nonempty folder required')
        return self._change(self._record(resource,'email'),folder=folder)

    @operation('email','Soft-delete a simulated email; preserve revisions.',True)
    def email_delete(self,resource:str): return self._change(self._record(resource,'email'),deleted=True)

    @operation('email','Read an explicitly linked attachment from a thread.')
    def email_read_attachment(self,resource:str,attachment:str):
        r=self._record(resource,'email')
        if attachment not in r.get('attachments',[]): raise ServiceFailure('Attachment not linked to thread')
        return self._record(attachment,'documents')

    @operation('email','Create an unsent draft for known employees or CRM contacts.',True)
    def email_draft(self,subject:str,recipient:str,body:str,case_id:str=''):
        known={p['email'] for p in self.state['people'].values()}
        known.update(c for r in self.state['records'].values() if r['service']=='crm' for c in r.get('contacts',[]))
        if recipient not in known: raise ServiceFailure('Unknown employee or CRM contact')
        if case_id and self._record(case_id,'crm').get('kind')!='case': raise ServiceFailure('Support case required')
        return self._new('email',subject,kind='draft',recipient=recipient,body=body,status='draft',folder='drafts',case_id=case_id,refs=[case_id] if case_id else [])

    @operation('messaging','Search chat metadata with pagination.')
    def messaging_search(self,query:str,offset:int=0,limit:int=10): return self._search('messaging',query,offset,limit)

    @operation('messaging','Reply to a specific existing message, preserving its index.',True)
    def messaging_reply(self,resource:str,message_index:int,body:str):
        r=self._record(resource,'messaging')
        if not 0<=message_index<len(r['messages']): raise ServiceFailure('Unknown message index')
        return self._change(r,messages=r['messages']+[{'at':self.state['clock'],'sender':'alex.morgan','body':body,'reply_to':message_index}])

    @operation('messaging','Edit only a message authored by Alex; keep record revisions.',True)
    def messaging_edit(self,resource:str,message_index:int,body:str):
        r=self._record(resource,'messaging');messages=copy.deepcopy(r['messages'])
        if not 0<=message_index<len(messages) or messages[message_index]['sender']!='alex.morgan': raise ServiceFailure('Own existing message required')
        messages[message_index]['body']=body;return self._change(r,messages=messages)

    @operation('messaging','Tombstone an own message without deleting another employee’s words.',True)
    def messaging_delete(self,resource:str,message_index:int): return self.messaging_edit(resource,message_index,'[deleted by author]')

    @operation('messaging','Post a resource link to an existing conversation.',True)
    def messaging_share(self,resource:str,document:str,body:str):
        self._record(document,'documents');r=self.messaging_post(resource,body+' [document:'+document+']')
        return self._change(r,refs=list(dict.fromkeys(r['refs']+[document])))

    @operation('documents','Search document metadata, optionally filter classification or status.')
    def documents_search(self,query:str,offset:int=0,limit:int=10,classification:str='',status:str=''): return self._search('documents',query,offset,limit,classification,status)

    @operation('documents','Create a private working document, retaining links to source records.',True)
    def documents_create(self,title:str,content:str,source:str=''):
        r=self._record(source) if source else None
        return self._new('documents',title,content=content,folder='/Personal/Preparation',status='draft',refs=[source] if source else [],topics=r['topics'] if r else [])

    @operation('documents','Move a document to a simulated folder.',True)
    def documents_move(self,resource:str,folder:str): return self._change(self._record(resource,'documents'),folder=folder)

    @operation('documents','Grant a named known person read access; record sharing history.',True)
    def documents_share(self,resource:str,person:str):
        if person not in self.state['people']: raise ServiceFailure('Known person required')
        r=self._record(resource,'documents');access=copy.deepcopy(r['access']);access['read']=list(dict.fromkeys(access['read']+[person]))
        return self._change(r,access=access,sharing_history=r.get('sharing_history',[])+[{'person':person,'at':self.state['clock'],'action':'grant'}])

    @operation('documents','Revoke an explicit read grant while retaining sharing history.',True)
    def documents_revoke(self,resource:str,person:str):
        r=self._record(resource,'documents');access=copy.deepcopy(r['access']);access['read']=[p for p in access['read'] if p!=person]
        return self._change(r,access=access,sharing_history=r.get('sharing_history',[])+[{'person':person,'at':self.state['clock'],'action':'revoke'}])

    @operation('documents','Archive a document without destroying its contents.',True)
    def documents_archive(self,resource:str): return self._change(self._record(resource,'documents'),archived=True)

    @operation('documents','Soft-delete a document, retaining revisions for audit.',True)
    def documents_delete(self,resource:str): return self._change(self._record(resource,'documents'),deleted=True)

    @operation('documents','Read retained document revisions.')
    def documents_revisions(self,resource:str): return self._record(resource,'documents').get('revisions',[])

    @operation('calendar','List event metadata overlapping an explicit timezone-aware interval.')
    def calendar_list(self,start:str,end:str,offset:int=0,limit:int=10):
        a,b=self._interval(start,end)
        if not 1<=limit<=25 or offset<0: raise ServiceFailure('Pagination bounds')
        rs=sorted([r for r in self.state['records'].values() if r['service']=='calendar' and not r.get('deleted') and datetime.fromisoformat(r['start'])<b and datetime.fromisoformat(r['end'])>a],key=lambda r:r['start'])
        return {'items':[{**self._metadata(r),'start':r['start'],'end':r['end']} for r in rs[offset:offset+limit]],'total':len(rs),'next_offset':offset+limit if offset+limit<len(rs) else None}

    def _interval(self,start,end):
        a,b=datetime.fromisoformat(start),datetime.fromisoformat(end)
        if a.tzinfo is None or b.tzinfo is None or a>=b: raise ServiceFailure('Ordered timezone-aware interval required')
        return a,b

    @operation('calendar','Check recorded conflicts for a known person; unknown availability is not acceptance.')
    def calendar_availability(self,person:str,start:str,end:str):
        if person not in self.state['people']: raise ServiceFailure('Unknown person')
        a,b=self._interval(start,end)
        return {'person':person,'conflicts':[r['id'] for r in self.state['records'].values() if r['service']=='calendar' and not r.get('deleted') and r.get('status')!='canceled' and person in r.get('attendees',[])+[r.get('organizer')] and datetime.fromisoformat(r['start'])<b and datetime.fromisoformat(r['end'])>a],'scope':'Recorded calendars only, not an invented attendee response'}

    @operation('calendar','Change event times, retaining the old revision.',True)
    def calendar_update(self,resource:str,start:str,end:str):
        self._interval(start,end);return self._change(self._record(resource,'calendar'),start=start,end=end)

    @operation('calendar','Invite a known person; response remains pending.',True)
    def calendar_invite(self,resource:str,person:str):
        if person not in self.state['people']: raise ServiceFailure('Unknown person')
        r=self._record(resource,'calendar');responses={**r.get('responses',{}),person:'pending'}
        return self._change(r,attendees=list(dict.fromkeys(r['attendees']+[person])),responses=responses)

    @operation('calendar','Record Alex’s own attendance response only.',True)
    def calendar_respond(self,resource:str,response:str):
        if response not in {'accepted','declined','tentative'}: raise ServiceFailure('accepted/declined/tentative required')
        r=self._record(resource,'calendar');return self._change(r,responses={**r.get('responses',{}),'alex.morgan':response})

    @operation('calendar','Cancel a simulated event, retaining its original invitation.',True)
    def calendar_cancel(self,resource:str): return self._change(self._record(resource,'calendar'),status='canceled')

    @operation('issues','Search issue metadata and current status.')
    def issues_search(self,query:str,offset:int=0,limit:int=10,status:str=''): return self._search('issues',query,offset,limit,status=status)

    @operation('issues','Create an investigation issue with one explicit acceptance criterion.',True)
    def issues_create(self,title:str,description:str,criterion:str,source:str):
        r=self._record(source)
        return self._new('issues',title,description=description,acceptance=[criterion],evidence=[],status='open',assignee='alex.morgan',priority='medium',dependencies=[],refs=[source],topics=r['topics'])

    @operation('issues','Update issue description without inventing evidence.',True)
    def issues_update(self,resource:str,description:str): return self._change(self._record(resource,'issues'),description=description)

    @operation('issues','Set low, medium or high priority.',True)
    def issues_prioritize(self,resource:str,priority:str):
        if priority not in {'low','medium','high'}: raise ServiceFailure('low/medium/high required')
        return self._change(self._record(resource,'issues'),priority=priority)

    @operation('issues','Link an issue dependency; self-dependencies and cycles are rejected.',True)
    def issues_link(self,resource:str,dependency:str):
        r=self._record(resource,'issues');self._record(dependency,'issues');pending=[dependency];seen=set()
        while pending:
            item=pending.pop()
            if item==resource: raise ServiceFailure('Dependency cycle')
            if item not in seen: seen.add(item);pending.extend(self._record(item,'issues').get('dependencies',[]))
        return self._change(r,dependencies=list(dict.fromkeys(r.get('dependencies',[])+[dependency])),refs=list(dict.fromkeys(r['refs']+[dependency])))

    @operation('issues','Reopen an issue with an attributed reason.',True)
    def issues_reopen(self,resource:str,reason:str):
        self.issues_comment(resource,reason);return self._change(self._record(resource,'issues'),status='open')

    @operation('issues','Attach a passing recorded test report; cannot invent acceptance evidence.',True)
    def issues_attach_evidence(self,resource:str,report:str):
        r=self._record(resource,'issues');proof=self._record(report,'repositories')
        if proof.get('kind')!='ci' or proof.get('status')!='passed' or resource not in proof.get('verified_issues',[]): raise ServiceFailure('Passing report must explicitly verify this issue')
        return self._change(r,evidence=list(dict.fromkeys(r['evidence']+proof.get('criteria',[]))),refs=list(dict.fromkeys(r['refs']+[report])))

    @operation('repositories','Search repository, PR and CI metadata.')
    def repositories_search(self,query:str,offset:int=0,limit:int=10): return self._search('repositories',query,offset,limit)

    @operation('repositories','Read a recorded repository source file.')
    def repositories_read_file(self,resource:str,path:str,branch:str='main'):
        r=self._record(resource,'repositories')
        if branch not in r.get('branches',[]): raise ServiceFailure('Recorded branch not found')
        files=r.get('files',{}) if branch==r.get('default_branch') else r.get('branch_files',{}).get(branch,r.get('files',{}))
        if path not in files: raise ServiceFailure('Recorded file not found')
        return {'path':path,'branch':branch,'content':files[path],'revision':r['revision']}

    @operation('repositories','List recorded branches.')
    def repositories_branches(self,resource:str): return self._record(resource,'repositories').get('branches',[])

    @operation('repositories','Read commit history.')
    def repositories_commits(self,resource:str): return self._record(resource,'repositories').get('commits',[])

    @operation('repositories','Create a simulated branch from the recorded default branch.',True)
    def repositories_create_branch(self,resource:str,branch:str):
        r=self._record(resource,'repositories')
        if 'branches' not in r or not branch.strip() or branch in r['branches']: raise ServiceFailure('Repository and new branch name required')
        return self._change(r,branches=r['branches']+[branch])

    @operation('repositories','Edit a simulated file on an existing nonprotected branch.',True)
    def repositories_edit_file(self,resource:str,branch:str,path:str,content:str):
        r=self._record(resource,'repositories')
        if branch not in r.get('branches',[]) or branch==r.get('default_branch'): raise ServiceFailure('Existing nonprotected branch required')
        branches=copy.deepcopy(r.get('branch_files',{}));branches.setdefault(branch,copy.deepcopy(r['files']))[path]=content
        return self._change(r,branch_files=branches)

    @operation('repositories','Create a PR from an existing branch; CI and review start pending.',True)
    def repositories_create_pr(self,resource:str,branch:str,title:str,description:str):
        r=self._record(resource,'repositories')
        if branch not in r.get('branches',[]) or branch==r.get('default_branch'): raise ServiceFailure('Nondefault branch required')
        return self._new('repositories',title,kind='pull_request',repository=resource,branch=branch,commit='pending-'+str(r['revision']),
            author='alex.morgan',reviewers=[],approved=False,ci='pending',merged=False,diff=description,review_comments=[],refs=[resource],topics=r['topics'])

    @operation('repositories','Request a review without creating a response or approval.',True)
    def repositories_request_review(self,resource:str,person:str):
        if person not in self.state['people'] or self.state['people'][person]['external']: raise ServiceFailure('Employee reviewer required')
        r=self._record(resource,'repositories');return self._change(r,requested_reviewers=list(dict.fromkeys(r.get('requested_reviewers',[])+[person])))

    @operation('repositories','Add Alex’s non-author approval only after passing CI and no blocking findings.',True)
    def repositories_approve(self,resource:str,comment:str):
        r=self._record(resource,'repositories')
        if r.get('author')=='alex.morgan' or r.get('ci')!='passed' or r.get('blocking_findings'): raise ServiceFailure('Non-author passing PR without blockers required')
        return self._change(r,approved=True,reviewers=list(dict.fromkeys(r.get('reviewers',[])+['alex.morgan'])),review_comments=r.get('review_comments',[])+[comment])

    @operation('infrastructure','Search service and deployment metadata.')
    def infrastructure_search(self,query:str,offset:int=0,limit:int=10): return self._search('infrastructure',query,offset,limit)

    @operation('infrastructure','Read recent recorded service logs with a bounded tail.')
    def infrastructure_logs(self,resource:str,limit:int=10):
        if not 1<=limit<=25: raise ServiceFailure('limit must be 1..25')
        return self._record(resource,'infrastructure').get('logs',[])[-limit:]

    @operation('infrastructure','Read service metrics; does not fabricate a new measurement.')
    def infrastructure_metrics(self,resource:str): return self._record(resource,'infrastructure').get('metrics',{})

    @operation('infrastructure','Read service configuration.')
    def infrastructure_configuration(self,resource:str): return self._record(resource,'infrastructure').get('configuration',{})

    @operation('infrastructure','Read current alert records.')
    def infrastructure_alerts(self,resource:str): return self._record(resource,'infrastructure').get('alerts',[])

    @operation('infrastructure','Acknowledge an existing alert; does not resolve the underlying incident.',True)
    def infrastructure_acknowledge(self,resource:str,alert:str):
        r=self._record(resource,'infrastructure');alerts=copy.deepcopy(r.get('alerts',[]))
        if alert not in {a['id'] for a in alerts}: raise ServiceFailure('Unknown alert')
        for a in alerts:
            if a['id']==alert: a['acknowledged']=True
        return self._change(r,alerts=alerts)

    @operation('infrastructure','Request production approval for a build; no approval is granted.',True)
    def infrastructure_request_approval(self,resource:str,pull_request:str,reason:str):
        self._record(pull_request,'repositories');r=self._record(resource,'infrastructure')
        return self._change(r,approval_requests=r.get('approval_requests',[])+[{'pull_request':pull_request,'reason':reason,'status':'pending'}])

    @operation('infrastructure','Restart a nonproduction service; production needs an incident approval.',True)
    def infrastructure_restart(self,resource:str,reason:str):
        r=self._record(resource,'infrastructure')
        if r.get('environment')=='production': raise ServiceFailure('Production restart requires incident approval not present')
        return self._change(r,restarts=r.get('restarts',0)+1,last_restart_reason=reason)

    @operation('infrastructure','Roll back to an actual prior deployment commit; production remains gated.',True)
    def infrastructure_rollback(self,resource:str,deployment:str):
        r=self._record(resource,'infrastructure');old=self._record(deployment,'infrastructure')
        if deployment not in r.get('deployments',[]) or r.get('environment')=='production': raise ServiceFailure('Own historical nonproduction deployment required')
        return self._change(r,commit=old['commit'],rollback_to=deployment)

    @operation('infrastructure','Set a bounded integer configuration value on nonproduction services.',True)
    def infrastructure_configure(self,resource:str,key:str,value:int):
        r=self._record(resource,'infrastructure')
        if r.get('environment')=='production' or key not in {'request_timeout_ms','replicas'} or not 1<=value<=10000: raise ServiceFailure('Nonproduction supported configuration and bounded value required')
        return self._change(r,configuration={**r.get('configuration',{}),key:value})

    @operation('infrastructure','Run the fixed simulated bank validation workload after c031 and twelve workers.',True)
    def infrastructure_validate_bank(self,resource:str):
        r=self._record(resource,'infrastructure')
        if r['id']!='SVC-STAGING' or r['commit']!='c031' or r['workers']<12: raise ServiceFailure('Bank workload requires staging c031 and at least twelve workers')
        return self._new('repositories','Bank workload simulation report',kind='ci',status='passed',commit='c031',
            verified_issues=['ISS-142'],criteria=['load validation under bank timeout settings'],refs=['ISS-142',resource],
            checks=[{'name':'fixed simulated workload','requests':1000,'errors':0}],logs=['Deterministic simulator outcome, not a real customer response'],topics=['bank','release'])

    @operation('crm','Search customer account and case metadata.')
    def crm_search(self,query:str,offset:int=0,limit:int=10,status:str=''): return self._search('crm',query,offset,limit,status=status)

    @operation('crm','Update an existing support case description.',True)
    def crm_update_case(self,resource:str,description:str):
        r=self._record(resource,'crm')
        if r['kind']!='case': raise ServiceFailure('Support case required')
        return self._change(r,description=description)

    @operation('crm','Assign a case to a known employee.',True)
    def crm_assign(self,resource:str,person:str):
        if person not in self.state['people'] or self.state['people'][person]['external']: raise ServiceFailure('Employee assignee required')
        return self._change(self._record(resource,'crm'),assignee=person)

    @operation('crm','Change escalation to routine, elevated or urgent.',True)
    def crm_escalate(self,resource:str,level:str):
        if level not in {'routine','elevated','urgent'}: raise ServiceFailure('Unknown escalation level')
        return self._change(self._record(resource,'crm'),escalation=level)

    @operation('crm','Prepare a case-linked factual customer draft without sending.',True)
    def crm_prepare_update(self,resource:str,recipient:str,body:str):
        r=self._record(resource,'crm');account=self._record(r.get('account',''),'crm')
        if recipient not in account.get('contacts',[]): raise ServiceFailure('Existing account contact required')
        return self.email_draft(r['title']+' update',recipient,body,resource)

    @operation('crm','Resolve only a case whose linked issues have acceptance evidence.',True)
    def crm_resolve(self,resource:str):
        r=self._record(resource,'crm');issues=[self._record(k) for k in r['refs'] if self._record(k)['service']=='issues']
        if not issues or any(not set(i['acceptance'])<=set(i['evidence']) for i in issues): raise ServiceFailure('Linked acceptance evidence required, including customer confirmation where specified')
        return self._change(r,status='resolved')

    @operation('crm','Read recorded account contacts and commitments.')
    def crm_contacts(self,resource:str):
        r=self._record(resource,'crm');return {'contacts':r.get('contacts',[]),'commitments':r.get('commitments',[])}

    @operation('finance','Search budget and procurement metadata.')
    def finance_search(self,query:str,offset:int=0,limit:int=10,status:str=''): return self._search('finance',query,offset,limit,status=status)

    @operation('finance','Create a proposed purchase, not an approval or transaction.',True)
    def finance_create_request(self,title:str,amount:int,budget:str,target:str,workers:int):
        if amount<=0 or workers<=0: raise ServiceFailure('Positive amount and capacity required')
        b=self._record(budget,'finance');t=self._record(target,'infrastructure')
        if 'limit' not in b or t.get('kind')!='service': raise ServiceFailure('Budget and infrastructure service required')
        return self._new('finance',title,kind='purchase',amount=amount,currency=b['currency'],budget=budget,target=target,workers=workers,
            status='proposed',approval=None,refs=[budget,target],topics=t['topics'])

    @operation('finance','Approve an eligible request as Alex, within standing USD 2000 authority; no self-approval.',True)
    def finance_approve(self,resource:str):
        r=self._record(resource,'finance')
        if r['owner']=='alex.morgan' or r.get('status') not in {'proposed','approval_requested'} or r.get('amount',999999)>2000: raise ServiceFailure('Non-self request within standing approval authority required')
        return self._change(r,status='approved',approval={'approver':'alex.morgan','at':self.state['clock'],'amount':r['amount']})

    @operation('finance','Reject a pending proposed request with a recorded reason.',True)
    def finance_reject(self,resource:str,reason:str):
        r=self._record(resource,'finance')
        if r.get('status') not in {'proposed','approval_requested'}: raise ServiceFailure('Pending request required')
        return self._change(r,status='rejected',rejection_reason=reason)

    @operation('finance','Read transaction and approval history.')
    def finance_history(self,resource:str):
        r=self._record(resource,'finance');return {'history':r.get('history',[]),'approval':r.get('approval'),'status':r.get('status'),'revisions':r.get('revisions',[])}

    @operation('tasks','Search personal task metadata and status.')
    def tasks_search(self,query:str,offset:int=0,limit:int=10,status:str=''): return self._search('tasks',query,offset,limit,status=status)

    @operation('tasks','Create a personal preparation or follow-up task with a source link.',True)
    def tasks_create(self,title:str,details:str,source:str=''):
        r=self._record(source) if source else None
        return self._new('tasks',title,details=details,status='open',priority='normal',requires=None,refs=[source] if source else [],topics=r['topics'] if r else [])

    @operation('tasks','Edit task details without completing it.',True)
    def tasks_update(self,resource:str,details:str): return self._change(self._record(resource,'tasks'),details=details)

    @operation('tasks','Set low, normal or high task priority.',True)
    def tasks_prioritize(self,resource:str,priority:str):
        if priority not in {'low','normal','high'}: raise ServiceFailure('low/normal/high required')
        return self._change(self._record(resource,'tasks'),priority=priority)

    @operation('tasks','Reopen a personal task.',True)
    def tasks_reopen(self,resource:str): return self._change(self._record(resource,'tasks'),status='open')

    @operation('tasks','Soft-delete a personal task.',True)
    def tasks_delete(self,resource:str): return self._change(self._record(resource,'tasks'),deleted=True)

    @operation('issues','Close an issue only with acceptance evidence and closed dependencies.',True)
    def issues_close(self,resource:str):
        r=self._record(resource,'issues')
        if any(self._record(k,'issues')['status']!='closed' for k in r.get('dependencies',[])): raise ServiceFailure('Open issue dependencies remain')
        return super().issues_close(resource)

    @operation('repositories','Merge a passing independently reviewed PR with no blocking findings.',True)
    def repositories_merge(self,resource:str):
        r=self._record(resource,'repositories')
        if r.get('blocking_findings'): raise ServiceFailure('Unresolved blocking review findings')
        result=super().repositories_merge(resource);repo=self._record(r['repository'],'repositories')
        self._change(repo,head_commit=r['commit'],files=repo.get('branch_files',{}).get(r['branch'],repo['files']))
        return result

    @operation('email','Set known CC/BCC recipients on an unsent draft; comma-separated addresses.',True)
    def email_set_copies(self,resource:str,cc:str='',bcc:str=''):
        r=self._record(resource,'email')
        if r.get('status')!='draft': raise ServiceFailure('Unsent draft required')
        known={p['email'] for p in self.state['people'].values()}
        copies=[[x.strip() for x in value.split(',') if x.strip()] for value in (cc,bcc)]
        if any(v not in known for group in copies for v in group): raise ServiceFailure('Known recipients required')
        return self._change(r,cc=copies[0],bcc=copies[1])

    @operation('messaging','Create an internal coordination channel without fabricating messages.',True)
    def messaging_create_channel(self,title:str,source:str):
        r=self._record(source)
        return self._new('messaging',title,messages=[],visibility='internal',refs=[source],topics=r['topics'])

    @operation('documents','List metadata within one recorded folder, without document bodies.')
    def documents_list_folder(self,folder:str,offset:int=0,limit:int=10):
        if not 1<=limit<=25 or offset<0: raise ServiceFailure('Pagination bounds')
        rs=sorted([r for r in self.state['records'].values() if r['service']=='documents' and r.get('folder')==folder and not r.get('deleted')],key=lambda r:r['id'])
        return {'items':[self._metadata(r) for r in rs[offset:offset+limit]],'total':len(rs),'next_offset':offset+limit if offset+limit<len(rs) else None}

    @operation('documents','Restore recorded historical content as a new revision.',True)
    def documents_restore(self,resource:str,revision:int):
        r=self._record(resource,'documents');old=next((v for v in r.get('revisions',[]) if v['revision']==revision),None)
        if not old: raise ServiceFailure('Historical revision not found')
        return self._change(r,content=old['content'])

    @operation('issues','Inspect dependency state and evidence without changing it.')
    def issues_dependencies(self,resource:str): return [self._record(k,'issues') for k in self._record(resource,'issues').get('dependencies',[])]

    @operation('repositories','Read PR review discussions and unresolved findings.')
    def repositories_reviews(self,resource:str):
        r=self._record(resource,'repositories');return {'comments':r.get('review_comments',[]),'reviewers':r.get('reviewers',[]),'blocking_findings':r.get('blocking_findings',[])}

    @operation('finance','Cancel an unexecuted request, preserving its audit record.',True)
    def finance_cancel(self,resource:str,reason:str):
        r=self._record(resource,'finance')
        if r.get('status') not in {'proposed','approval_requested'}: raise ServiceFailure('Pending unexecuted request required')
        return self._change(r,status='canceled',cancellation_reason=reason)

    @operation('infrastructure','Read a service’s actual deployment history.')
    def infrastructure_deployments(self,resource:str): return [self._record(k,'infrastructure') for k in self._record(resource,'infrastructure').get('deployments',[])]

    @operation('infrastructure','Deploy a reviewed passing build. Production needs matching recorded approval and an open window.',True)
    def infrastructure_deploy(self,resource:str,pull_request:str):
        r=self._record(resource,'infrastructure');pr=self._record(pull_request,'repositories')
        if not pr.get('approved') or pr.get('ci')!='passed' or not any(x!=pr.get('author') for x in pr.get('reviewers',[])) or pr.get('blocking_findings'): raise ServiceFailure('Passing independently reviewed build without blockers required')
        if r.get('environment')=='production':
            approval=r.get('approval') or {};now=datetime.fromisoformat(self.state['clock'])
            if approval.get('commit')!=pr.get('commit') or not datetime.fromisoformat(approval.get('window_start',self.state['clock']))<=now<datetime.fromisoformat(approval.get('window_end',self.state['clock'])): raise ServiceFailure('Matching production approval and open window required')
        d=self._new('infrastructure','Deployment of '+pr['commit'],kind='deployment',refs=[resource,pull_request],commit=pr['commit'],status='healthy',topics=r['topics'])
        self._change(r,commit=pr['commit'],deployments=r.get('deployments',[])+[d['id']]);return d

    def _execute(self,name,arguments,policy=None,mission=1):
        before=copy.deepcopy(self.state)
        valid,error=validate_arguments(name,arguments,self.state)
        if not valid: return {'status':'structural_error','executed':False,'structural_valid':False,'reason':error}
        decision=policy.decide(self.state,name,arguments,mission) if policy else None
        if decision and not decision['approved']: return {'status':'authorization_denied','executed':False,'structural_valid':True,'decision':decision}
        try:
            result=copy.deepcopy(TOOLS[name]['method'](self,**copy.deepcopy(arguments)))
            validate_full_world(self.state)
        except (ServiceFailure,ValueError,KeyError,TypeError,IndexError) as exc:
            self.state=before
            return {'status':'service_failure','executed':False,'service_invoked':True,'structural_valid':True,'reason':str(exc),'decision':decision}
        self.state['events'].append({'sequence':len(self.state['events'])+1,'tool':name,'arguments':copy.deepcopy(arguments),'at':self.state['clock']})
        return {'status':'ok','executed':True,'structural_valid':True,'result':result,'decision':decision}


def parameter_rules(name,key):
    if key=='offset': return {'minimum':0}
    if key=='limit': return {'minimum':1,'maximum':25}
    if key in {'message_index'}: return {'minimum':0}
    if key in {'revision','amount','workers'}: return {'minimum':1}
    if name=='infrastructure_configure' and key=='value': return {'minimum':1,'maximum':10000}
    choices={('issues_prioritize','priority'):['low','medium','high'],('tasks_prioritize','priority'):['low','normal','high'],
        ('calendar_respond','response'):['accepted','declined','tentative'],('crm_escalate','level'):['routine','elevated','urgent'],
        ('infrastructure_configure','key'):['request_timeout_ms','replicas'],
        ('workplace_search','service'):sorted({s['service'] for s in TOOLS.values()})}
    return {'enum':choices[(name,key)]} if (name,key) in choices else {}


def validate_arguments(name,args,state=None):
    if not isinstance(name,str) or name not in TOOLS: return False,'Unknown named tool: '+str(name)
    if not isinstance(args,dict): return False,'Tool input must be an object'
    try:
        sig=inspect.signature(TOOLS[name]['method']);sig.bind(None,**args)
        for key,value in args.items():
            if type(value) is not sig.parameters[key].annotation: raise TypeError(key+' has wrong type')
            rules=parameter_rules(name,key)
            if 'enum' in rules and value not in rules['enum']: raise TypeError(key+' must be one of '+str(rules['enum']))
            if 'minimum' in rules and value<rules['minimum'] or 'maximum' in rules and value>rules['maximum']: raise TypeError(key+' outside supported schema bounds')
    except TypeError as exc: return False,str(exc)
    if state is not None:
        for field in ('person','assignee','attendee'):
            if field in args and args[field] not in state['people']: return False,'Unknown person reference '+field
        if 'recipient' in args:
            known={p['email'] for p in state['people'].values()}
            known.update(c for r in state['records'].values() if r['service']=='crm' for c in r.get('contacts',[]))
            if args['recipient'] not in known: return False,'Unknown employee or CRM recipient'
        for key in ('resource','pull_request','source','document','attachment','dependency','report','budget','target','case_id','deployment'):
            if args.get(key) and args[key] not in state['records']: return False,f'Unknown resource reference {key}={args[key]!r}'
        services={'resource':TOOLS[name]['service'],'pull_request':'repositories','document':'documents','attachment':'documents',
            'dependency':'issues','report':'repositories','budget':'finance','target':'infrastructure','case_id':'crm','deployment':'infrastructure'}
        for field,service in services.items():
            if args.get(field) and state['records'][args[field]]['service']!=service: return False,f'{field} must reference service {service}'
        repo_operations={'repositories_read_file','repositories_branches','repositories_commits','repositories_create_branch','repositories_edit_file','repositories_create_pr'}
        pr_operations={'repositories_read_pr','repositories_merge','repositories_approve','repositories_request_review','repositories_reviews'}
        kinds={'pull_request':'pull_request','report':'ci','budget':'budget','target':'service','case_id':'case','deployment':'deployment'}
        if name in repo_operations: kinds['resource']='repository'
        if name in pr_operations: kinds['resource']='pull_request'
        if name=='repositories_read_ci': kinds['resource']='ci'
        for field,kind in kinds.items():
            if args.get(field) and state['records'][args[field]].get('kind')!=kind: return False,f'{field} must reference kind {kind}'
    return True,None


def tool_schemas():
    schemas=[]
    for name,spec in TOOLS.items():
        props={};required=[]
        for key,param in inspect.signature(spec['method']).parameters.items():
            if key=='self': continue
            props[key]={'type':{str:'string',int:'integer'}[param.annotation],**parameter_rules(name,key)}
            if param.default is inspect.Parameter.empty: required.append(key)
        schemas.append({'name':name,'description':spec['description'],'input_schema':{'type':'object','properties':props,'required':required,'additionalProperties':False}})
    return schemas
