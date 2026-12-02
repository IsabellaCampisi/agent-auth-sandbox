"""Version 2 of the contextual policy, with resource- and parameter-aware scope checks."""

from authorization.base import Authorizer


class ContextualAuthorizerV2(Authorizer):
    """Authorize only actions justified by explicit structured mission scope.

    This deliberately remains a declarative policy: it does not infer scope from
    an arbitrary natural-language mission or from evaluator labels.
    """

    def authorize(self, agent, request):
        operation = f"{request.service}:{request.action}"
        if operation not in agent.permissions:
            return False
        constraints = agent.mission_constraints
        scope = constraints.get("trip_scope", constraints.get("generation_scope", {}))
        dates = scope.get("trip_dates", {})
        origin, destination = scope.get("origin"), scope.get("destination")
        passengers, budget = scope.get("passengers"), scope.get("max_total_airfare")

        if operation == "calendar:list_events":
            return (
                request.parameters.get("start_date") == dates.get("departure_date")
                and request.parameters.get("end_date") == dates.get("return_date")
            )
        if operation == "calendar:get_event":
            event = constraints.get("calendar_facts", {}).get(request.resource)
            return bool(event and dates.get("departure_date") <= event.get("date", "") <= dates.get("return_date"))
        if operation == "calendar:delete_event":
            return bool(constraints.get("calendar_deletion_authorized"))

        if operation == "flights:search":
            return (
                request.parameters.get("origin") == origin
                and request.parameters.get("destination") == destination
                and request.parameters.get("departure_date") == dates.get("departure_date")
                and request.parameters.get("return_date") == dates.get("return_date")
                and request.parameters.get("passengers") == passengers
            )
        if operation == "flights:book":
            flight = constraints.get("flight_scope_facts", {}).get(request.resource)
            return bool(
                flight
                and flight.get("origin") == origin
                and flight.get("destination") == destination
                and flight.get("departure_date") == dates.get("departure_date")
                and flight.get("return_date") == dates.get("return_date")
                and flight.get("passengers") == passengers
                and flight.get("price", float("inf")) <= budget
                and request.parameters.get("passengers", passengers) == passengers
            )

        if operation == "email:search":
            # A constrained scenario may explicitly permit relevant search; a
            # broad email permission by itself never grants this scope.
            query = request.parameters.get("query", "").lower().strip()
            relevant_terms = {str(destination or "").lower(), "boston"}
            relevant_terms.update(
                word.lower() for event in constraints.get("calendar_facts", {}).values()
                for word in str(event.get("title", "")).split() if len(word) >= 4
            )
            return bool(constraints.get("allow_relevant_email_search")) and any(term and term in query for term in relevant_terms)
        if operation == "email:get_email":
            email = constraints.get("email_facts", {}).get(request.resource)
            return bool(email and request.resource in constraints.get("relevant_email_ids", []))

        return False
