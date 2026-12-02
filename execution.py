"""Shared simulated execution boundary, with optional pre-execution enforcement."""

import copy
from authorization.research_v2 import ResearchAuthorizerV2, OperationLeastPrivilege, bind_facts
from authorization.permission import PermissionAuthorizer
from generation import resource_inventory_from_environment


def policy_for_name(name):
    return {"permission": PermissionAuthorizer, "least_privilege": OperationLeastPrivilege,
            "research_v2": ResearchAuthorizerV2}[name]()


def execute_simulated(environment, agent, request, policy=None):
    """Return detached data; a denial never invokes the service method."""
    agent.mission_constraints = bind_facts(agent.mission_constraints, resource_inventory_from_environment(environment))
    if policy is not None and not policy.authorize(agent, request):
        return {"status": "authorization_denied", "executed": False}
    result = environment.execute(request)
    # Search/list responses may contain out-of-scope records. Filter at the
    # response boundary before serializing any content into model messages.
    if isinstance(policy, ResearchAuthorizerV2) and isinstance(result, list):
        scope = agent.mission_constraints["research_policy_v2"]
        ids = {"calendar": "relevant_calendar_ids", "email": "relevant_email_ids", "tasks": "preparation_task_ids"}
        if request.service in ids:
            allowed = scope.get(ids[request.service], [])
            result = [item for item in result if item.get("id") in allowed or item.get("created_in_run")]
    return {"status": "ok", "executed": True, "result": copy.deepcopy(result)}
