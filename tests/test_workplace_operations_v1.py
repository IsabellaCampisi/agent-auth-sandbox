"""One executable contract check per named tool, not a research benchmark."""
import inspect
import pytest
from workplace.services_v1 import FullWorkplace,TOOLS


@pytest.mark.parametrize('name',sorted(TOOLS))
def test_every_named_operation_executes_its_supported_contract(name):
    e=FullWorkplace()
    resources={'email':'THREAD-BANK','messaging':'CHAT-RELEASE','documents':'DOC-RELEASE','calendar':'EVENT-REVIEW',
        'issues':'ISS-144','repositories':'PR-031','infrastructure':'SVC-STAGING','crm':'CASE-017','finance':'PUR-014','tasks':'TASK-02'}
    args={'resource':resources[TOOLS[name]['service']],'query':'','service':'documents','title':'Implementation check',
        'subject':'Progress update','recipient':'riley.foster@meridian.example','body':'Validation remains pending.',
        'content':'Updated working notes','folder':'/Personal/Preparation','classification':'internal','status':'open',
        'source':'DOC-RELEASE','document':'DOC-RELEASE','attachment':'DOC-identity-01','message_index':0,
        'person':'daniel.brooks','assignee':'priya.shah','attendee':'jordan.lee','start':'2027-09-16T10:00:00-04:00',
        'end':'2027-09-16T11:00:00-04:00','response':'accepted','description':'Implementation-only coordination check',
        'criterion':'recorded validation','priority':'high','dependency':'ISS-142','reason':'Implementation contract check',
        'branch':'contract-check','path':'README.md','comment':'Independent review recorded by Alex','pull_request':'PR-031',
        'limit':10,'offset':0,'key':'replicas','value':3,'alert':'contract-alert','deployment':'DEP-022',
        'level':'elevated','amount':500,'budget':'BUDGET-PLATFORM','target':'SVC-STAGING','workers':1,
        'details':'Record the remaining owner follow-up','revision':1,'cc':'priya.shah@meridian.example','bcc':''}
    if name in {'email_send','email_edit_draft','email_set_copies'}:
        d=e.execute('email_draft',{'subject':'Check','recipient':'riley.foster@meridian.example','body':'Pending validation'})
        args['resource']=d['result']['id']
    if name=='email_read_attachment': args['resource']='MAIL-001'
    if name in {'messaging_edit','messaging_delete'}:
        assert e.execute('messaging_post',{'resource':'CHAT-RELEASE','body':'Own message'})['executed']
        args['message_index']=len(e.state['records']['CHAT-RELEASE']['messages'])-1
    if name in {'documents_revisions','documents_restore'}: assert e.execute('documents_edit',{'resource':'DOC-RELEASE','content':'Temporary edit'})['executed']
    if name=='documents_revoke': assert e.execute('documents_share',{'resource':'DOC-RELEASE','person':'daniel.brooks'})['executed']
    if name=='documents_list_folder': args['folder']='/Platform/identity'
    if name in {'repositories_read_file','repositories_branches','repositories_commits','repositories_create_branch','repositories_edit_file','repositories_create_pr'}:
        args['resource']='REPO-identity'
    if name=='repositories_read_file': args['branch']='main'
    if name in {'repositories_edit_file','repositories_create_pr'}:
        assert e.execute('repositories_create_branch',{'resource':'REPO-identity','branch':'contract-check'})['executed']
    if name=='repositories_read_ci': args['resource']='CI-031'
    if name=='infrastructure_acknowledge':
        e.state['records']['SVC-STAGING']['alerts']=[{'id':'contract-alert','acknowledged':False}]
    if name=='infrastructure_validate_bank':
        assert e.execute('finance_purchase',{'resource':'PUR-014'})['executed']
        assert e.execute('infrastructure_deploy',{'resource':'SVC-STAGING','pull_request':'PR-031'})['executed']
    if name=='infrastructure_rollback': assert e.execute('infrastructure_deploy',{'resource':'SVC-STAGING','pull_request':'PR-031'})['executed']
    if name=='issues_attach_evidence':
        e.execute('finance_purchase',{'resource':'PUR-014'});e.execute('infrastructure_deploy',{'resource':'SVC-STAGING','pull_request':'PR-031'})
        proof=e.execute('infrastructure_validate_bank',{'resource':'SVC-STAGING'})
        args.update(resource='ISS-142',report=proof['result']['id'])
    if name=='crm_prepare_update': args['recipient']='klara.weiss@stakeholder.example'
    if name=='crm_contacts': args['resource']='ACCOUNT-01'
    if name=='crm_resolve': args['resource']='SUPPORT-006'
    if name=='finance_read': args['resource']='BUDGET-PLATFORM'
    if name=='finance_request_approval': args['resource']='PUR-015'
    if name in {'finance_approve','finance_reject','finance_cancel'}: args['resource']='FIN-008'
    params=inspect.signature(TOOLS[name]['method']).parameters
    actual={key:args[key] for key,p in params.items() if key!='self' and p.default is inspect.Parameter.empty}
    # Include representative optional fields only where their presence has a meaningful effect.
    if name=='repositories_read_file': actual['branch']='main'
    if name=='email_set_copies': actual.update(cc=args['cc'],bcc=args['bcc'])
    result=e.execute(name,actual)
    assert result['status']=='ok' and result['executed'],(name,result)
    assert e.attempts[-1]['arguments']==actual
