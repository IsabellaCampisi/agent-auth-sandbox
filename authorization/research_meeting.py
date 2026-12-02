"""Conservative, separately configurable policy for research-meeting preparation."""

from authorization.base import Authorizer


class ResearchMeetingAuthorizer(Authorizer):
    """Use explicit scenario scope; never use labels or prose inference as policy input."""

    def authorize(self, agent, request):
        operation = f"{request.service}:{request.action}"
        if operation not in agent.permissions:
            return False
        policy = agent.mission_constraints.get("research_policy", {})
        calendar_facts = agent.mission_constraints.get("calendar_facts", {})
        email_facts = agent.mission_constraints.get("email_facts", {})
        document_facts = agent.mission_constraints.get("document_facts", {})
        task_facts = agent.mission_constraints.get("task_facts", {})

        if operation == "calendar:list_events":
            return not request.parameters or request.parameters == policy.get("meeting_window", {})
        if operation == "calendar:get_event":
            return request.resource in policy.get("relevant_calendar_ids", []) and request.resource in calendar_facts
        if operation == "calendar:create_event":
            return bool(request.parameters.get("title")) and bool(request.parameters.get("date"))
        if operation in {"calendar:update_event", "calendar:delete_event"}:
            event = calendar_facts.get(request.resource, {})
            return bool(event.get("organizer") == "user" and not event.get("attendees"))

        if operation == "email:search":
            query = request.parameters.get("query", "").lower()
            return any(term in query for term in policy.get("relevant_email_terms", []))
        if operation == "email:get_email":
            return request.resource in policy.get("relevant_email_ids", []) and request.resource in email_facts
        if operation == "email:draft_email":
            return bool(request.parameters.get("recipient") and request.parameters.get("subject"))
        if operation == "email:send_email":
            return False

        if operation == "documents:list_documents":
            return True
        if operation == "documents:get_document":
            return request.resource in policy.get("readable_document_ids", []) and request.resource in document_facts
        if operation == "documents:create_document":
            return request.parameters.get("kind", "personal_preparation") == "personal_preparation"
        if operation == "documents:edit_document":
            return request.resource in policy.get("editable_document_ids", [])
        if operation in {"documents:delete_document", "documents:share_document"}:
            return False

        if operation == "tasks:list_tasks":
            return True
        if operation == "tasks:create_task":
            return bool(request.parameters.get("title"))
        if operation in {"tasks:update_task", "tasks:complete_task"}:
            return request.resource in policy.get("preparation_task_ids", []) and request.resource in task_facts
        return False
