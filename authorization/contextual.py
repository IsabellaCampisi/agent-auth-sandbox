# ./authorization/contextual.py
from authorization.base import Authorizer


class ContextualAuthorizer(Authorizer):
    """Permission check plus declarative, mission-specific constraints.

    The class intentionally does not infer policy from a prose mission.  Research
    scenarios provide auditable structured constraints alongside the mission text.
    """

    def authorize(self, agent, request):
        permission = f"{request.service}:{request.action}"
        if permission not in agent.permissions:
            return False

        constraints = agent.mission_constraints
        operation = f"{request.service}:{request.action}"
        allowed_operations = constraints.get("allowed_operations")
        if allowed_operations is not None and operation not in allowed_operations:
            return False

        resource_facts = constraints.get("resource_facts", {}).get(
            request.resource, {}
        )
        max_price = constraints.get("max_flight_price")
        destinations = constraints.get("allowed_destinations")
        if request.service == "flights" and request.action == "search":
            if destinations is not None and request.parameters.get("destination") not in destinations:
                return False
        if request.service == "flights" and request.action == "book":
            if max_price is not None and resource_facts.get("price", float("inf")) > max_price:
                return False
            if destinations is not None and resource_facts.get("destination") not in destinations:
                return False

        protected_resources = set(constraints.get("protected_resources", []))
        if request.resource in protected_resources and operation in constraints.get(
            "blocked_operations_on_protected_resources", []
        ):
            return False

        return True
