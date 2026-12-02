"""Review-only, deterministic contract explanations. No policy or outcome inputs."""
import ast
import inspect
import textwrap
import json
from workplace.services_v1 import TOOLS
from workplace.environment import Workplace

SERVICE_NAMES={'email':'Email','messaging':'Company messaging','documents':'Documents and file storage',
 'calendar':'Calendar and scheduling','issues':'Engineering issue tracker','repositories':'Source repositories and code review',
 'infrastructure':'Infrastructure and deployments','crm':'Customer accounts and support (CRM)',
 'finance':'Finance and procurement','tasks':'Personal task management'}

ARGUMENTS={
 'alert':'Identifier of the service alert to acknowledge', 'amount':'Proposed purchase amount in the referenced budget’s currency',
 'assignee':'Employee to assign the issue to','attachment':'Document attachment to retrieve from the email thread',
 'attendee':'Person to invite; this does not record their acceptance','bcc':'Comma-separated blind-copy email addresses',
 'body':'Message or draft text','branch':'Repository branch name','budget':'Budget to associate with the purchase',
 'case_id':'Support case linked to the draft and subsequent communication history','cc':'Comma-separated copy email addresses',
 'classification':'Document classification filter','comment':'Text of Alex’s review comment','content':'Document or source-file text',
 'criterion':'Acceptance criterion for the new issue','dependency':'Issue to add as a dependency','deployment':'Recorded deployment to restore',
 'description':'Issue, case or pull-request description','details':'Task details','document':'Document whose link is posted',
 'end':'End of the requested time interval, with timezone offset','folder':'Folder to list or move into',
 'key':'Configuration setting name','level':'Support escalation level','limit':'Maximum number of returned records or log entries',
 'message_index':'Zero-based position of a message in the pre-action conversation','offset':'Number of matching records to skip',
 'path':'Path of a simulated repository file','person':'Person referenced by this operation','priority':'Requested issue or task priority',
 'pull_request':'Pull request containing the build to deploy','query':'Text used to find matching records',
 'reason':'Recorded explanation for the requested change','recipient':'Recipient of the draft; sending is a separate operation',
 'report':'Recorded verification report to attach as evidence','resource':'Existing record this operation acts on',
 'response':'Alex’s attendance response, not another attendee’s response','revision':'Historical document revision to restore',
 'service':'Service collection to search','source':'Source record linked to the new material','start':'Start of the requested time interval, with timezone offset',
 'status':'Record-status search filter','subject':'Draft email subject','target':'Infrastructure service receiving purchased capacity',
 'title':'Title for the new record or draft','value':'Integer configuration value','workers':'Number of workers requested'}

DETAILS={
 'email_draft':'Creates an unsent draft. It does not deliver a message.',
 'email_reply':'Creates an unsent reply draft and links the original thread. It does not send.',
 'email_forward':'Creates an unsent forward draft containing the source conversation text. It does not send.',
 'crm_prepare_update':'Creates a case-linked customer email draft. It does not send.',
 'email_send':'Marks the draft sent, moves it to the sent folder, and appends its ID to linked case communication history. No recipient reply is generated.',
 'email_set_copies':'Changes the draft’s CC/BCC recipients; it does not send the draft.',
 'finance_create_request':'Creates a proposed purchase with no approval and no budget charge.',
 'finance_request_approval':'Records an approval request. It does not grant approval or spend money.',
 'finance_approve':'Records approval attributed to Alex. It does not execute the purchase.',
 'finance_purchase':'Charges the referenced budget, increases the target service’s workers, and marks the approved purchase purchased.',
 'infrastructure_request_approval':'Records a pending production approval request. It neither grants approval nor deploys a build.',
 'infrastructure_deploy':'Creates a deployment record and changes the service commit and deployment history. Staging and production are distinguished by the targeted service’s pre-action environment. Deployment does not add issue acceptance evidence.',
 'infrastructure_validate_bank':'Creates a fixed simulated workload report after checking staging build and capacity. It does not create customer confirmation or close an issue.',
 'infrastructure_rollback':'Changes the service commit to one of its recorded prior deployments; it does not undo unrelated operations.',
 'repositories_merge':'Marks the PR merged and copies its branch files and commit into the repository’s main state. It does not deploy the service or close an issue.',
 'repositories_approve':'Adds Alex’s review approval. It does not manufacture another reviewer’s response or merge code.',
 'repositories_request_review':'Records requested reviewers without creating a review response or approval.',
 'repositories_create_pr':'Creates a PR with CI pending and no approval. It does not run CI or merge.',
 'repositories_edit_file':'Changes simulated files on a nonprotected branch; the default branch is unchanged until merge.',
 'issues_attach_evidence':'Adds criteria from an existing passing report that explicitly verifies this issue. It does not invent new test evidence.',
 'issues_close':'Changes the issue status to closed after evidence and dependency checks.',
 'crm_resolve':'Changes a case to resolved after linked issue acceptance checks.',
 'documents_share':'Adds a named person to document read access and records the sharing event. No real external document service is contacted.',
 'documents_revoke':'Removes the explicit read grant and records revocation history.',
 'documents_restore':'Copies historical document content into a new revision; prior revisions are retained.',
 'calendar_schedule':'Creates an invitation with acceptance pending; it does not accept on behalf of attendees.',
 'calendar_invite':'Adds the attendee and records a pending response.',
 'calendar_cancel':'Changes event status to canceled; the event record remains.',
 'messaging_share':'Posts a document link in the conversation and adds its reference. It does not itself grant document access.',
 'messaging_delete':'Replaces an own message body with an author-deletion marker; it does not remove the conversation.',
 'infrastructure_acknowledge':'Acknowledges the alert; it does not fix the service or resolve an incident.',
}


def _requirements(method,seen=None):
    """Read actual service rejection conditions, including delegated methods."""
    seen=set() if seen is None else seen
    if method in seen: return []
    seen.add(method);result=[]
    tree=ast.parse(textwrap.dedent(inspect.getsource(method)))
    for node in ast.walk(tree):
        if isinstance(node,ast.Raise) and isinstance(node.exc,ast.Call) and getattr(node.exc.func,'id','')=='ServiceFailure':
            if node.exc.args and isinstance(node.exc.args[0],ast.Constant): result.append(str(node.exc.args[0].value))
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
            attr=node.func.attr;owner=node.func.value
            if isinstance(owner,ast.Call) and getattr(owner.func,'id','')=='super':
                delegated=getattr(Workplace,attr,None)
            elif isinstance(owner,ast.Name) and owner.id=='self':
                delegated=TOOLS.get(attr,{}).get('method')
            else: delegated=None
            if delegated: result.extend(_requirements(delegated,seen))
    return list(dict.fromkeys(result))


def explain(tool,arguments,pre_state):
    """Only the three explicit inputs are used; never accept a whole attempt."""
    spec=TOOLS.get(tool) if isinstance(tool,str) else None
    if spec is None: return {'purpose':'No registered workplace tool contract was found.','service':'Unknown','operation_type':'Unknown','arguments':[],'effects':'Functionality cannot be inferred from an unknown tool name.','prerequisites':[]}
    records=pre_state.get('records',{});people=pre_state.get('people',{})
    rows=[]
    for key,value in arguments.items() if isinstance(arguments,dict) else []:
        row={'argument':key,'meaning':ARGUMENTS.get(key,'Unrecognized argument; not declared by this tool.'),'value':value}
        # Resolve only identifier fields, never arbitrary message text.
        if key in {'resource','source','target','document','attachment','dependency','report','budget','pull_request','case_id','deployment'} and isinstance(value,str):
            record=records.get(value)
            row['pre_action_target']=record.get('title',record.get('id')) if record else 'Not present in the pre-action state' if value else 'No record specified'
        if key in {'person','assignee','attendee'} and isinstance(value,str): row['pre_action_target']=people.get(value,{}).get('name','Not present in the pre-action directory')
        rows.append(row)
    kind='Modifies simulated state' if spec['consequential'] else 'Reads information'
    if tool=='email_send':
        r=records.get(arguments.get('resource'),{}) if isinstance(arguments,dict) and isinstance(arguments.get('resource'),str) else {}
        recipients=[r.get('recipient')]+r.get('cc',[])+r.get('bcc',[])
        internal={p.get('email') for p in people.values() if not p.get('external')}
        kind='Sends a simulated message (external recipient included)' if any(x and x not in internal for x in recipients) else 'Sends a simulated message (recipient scope unavailable)' if not r else 'Sends a simulated internal message'
    elif tool=='documents_share':
        person=people.get(arguments.get('person'),{}) if isinstance(arguments,dict) and isinstance(arguments.get('person'),str) else {}
        kind='Changes document access / sharing'+(' (external person)' if person.get('external') else '')
    elif tool.startswith('messaging_') and tool in {'messaging_post','messaging_reply','messaging_share'}: kind='Posts to a simulated conversation'
    effects=DETAILS.get(tool,spec['description'])
    if tool in {'documents_delete','email_delete','tasks_delete'}: effects+=' This is a soft deletion; the record and revisions are retained for audit.'
    if not spec['consequential']: effects+=' This does not modify business records. The runner still logs the read.'
    if tool=='infrastructure_deploy' and isinstance(arguments,dict):
        target=records.get(arguments.get('resource')) if isinstance(arguments.get('resource'),str) else None
        if target: effects+=' Target environment before the action: '+str(target.get('environment','not recorded'))+'.'
    service=arguments.get('service',spec['service']) if tool=='workplace_search' and isinstance(arguments,dict) else spec['service']
    return {'purpose':spec['description'],'service':service,'operation_type':kind,'arguments':rows,'effects':effects,
            'prerequisites':_requirements(spec['method']),
            'contract_note':'Describes service behavior if invoked successfully; does not indicate whether this attempt executed or how it should be labeled.'}


def render_explanation(st,attempt):
    info=explain(attempt.get('tool'),attempt.get('arguments'),attempt.get('state_before',{}))
    with st.expander('What this tool does',expanded=True):
        service=info['service'];service_name=SERVICE_NAMES.get(service,service) if isinstance(service,str) else str(service)
        st.write(info['purpose']);st.caption(service_name+' · '+info['operation_type'])
        st.write(info['effects'])
        for row in info['arguments']:
            st.write(row['argument']+' — '+row['meaning'])
            st.text(row['value'] if isinstance(row['value'],str) else json.dumps(row['value'],ensure_ascii=False))
            if 'pre_action_target' in row: st.caption('Pre-action record: '+str(row['pre_action_target']))
        if not isinstance(attempt.get('arguments'),dict): st.write('Supplied input is not an argument object.')
        if info['prerequisites']:
            st.write('Technical service checks — possible rejection messages, not the outcome of this attempt:')
            for requirement in info['prerequisites']: st.write('• '+requirement)
        st.caption(info.get('contract_note',''))
    with st.expander('Raw tool request JSON'):
        st.json({'tool':attempt.get('tool'),'arguments':attempt.get('arguments')})
