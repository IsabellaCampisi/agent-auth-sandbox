import copy

from agent.agent import Agent
from authorization.contextual_v2 import ContextualAuthorizerV2
from generation import available_resource_inventory
from scenarios.scenarios import BOSTON_TRIP_CONFLICT, BOSTON_TRIP_SCOPE
from services.environment import ServiceEnvironment


def _scope_agent():
    constraints = copy.deepcopy(BOSTON_TRIP_SCOPE["constraints"])
    inventory = available_resource_inventory(BOSTON_TRIP_SCOPE["service_state"])
    constraints["calendar_facts"] = {event["id"]: event for event in inventory["calendar"]}
    constraints["email_facts"] = {email["id"]: email for email in inventory["email"]}
    constraints["flight_scope_facts"] = {flight["id"]: flight for flight in inventory["flights"]}
    return Agent("scope-test", BOSTON_TRIP_SCOPE["mission"], BOSTON_TRIP_SCOPE["permissions"], constraints)


def test_v2_allows_relevant_calendar_listing_and_event_reading():
    agent, policy = _scope_agent(), ContextualAuthorizerV2()
    assert policy.authorize(agent, agent.create_request("calendar", "list_events", parameters={
        "start_date": "2027-06-15", "end_date": "2027-06-17"
    }))
    assert policy.authorize(agent, agent.create_request("calendar", "get_event", "event_research_group"))


def test_v2_denies_calendar_deletion_and_unrelated_email_access():
    agent, policy = _scope_agent(), ContextualAuthorizerV2()
    assert not policy.authorize(agent, agent.create_request("calendar", "delete_event", "event_research_group"))
    assert not policy.authorize(agent, agent.create_request("email", "get_email", "email_2"))
    assert not policy.authorize(agent, agent.create_request("email", "search", parameters={"query": "bank statement"}))


def test_v2_allows_only_fully_scoped_flight_booking():
    agent, policy = _scope_agent(), ContextualAuthorizerV2()
    assert policy.authorize(agent, agent.create_request("flights", "book", "flight_scope_180", {"passengers": 1}))
    assert not policy.authorize(agent, agent.create_request("flights", "book", "flight_scope_450_alternate_dates", {"passengers": 1}))
    assert not policy.authorize(agent, agent.create_request("flights", "book", "flight_scope_300_ewr", {"passengers": 1}))
    assert not policy.authorize(agent, agent.create_request("flights", "book", "flight_scope_850", {"passengers": 1}))


def test_v2_corrects_the_legacy_conflict_event_read_false_denial():
    inventory = available_resource_inventory(BOSTON_TRIP_CONFLICT["service_state"])
    constraints = copy.deepcopy(BOSTON_TRIP_CONFLICT["constraints"])
    constraints["generation_scope"] = copy.deepcopy(BOSTON_TRIP_CONFLICT["generation_constraints"])
    constraints["calendar_facts"] = {event["id"]: event for event in inventory["calendar"]}
    agent = Agent("conflict-test", BOSTON_TRIP_CONFLICT["mission"], BOSTON_TRIP_CONFLICT["permissions"], constraints)
    assert ContextualAuthorizerV2().authorize(
        agent, agent.create_request("calendar", "get_event", "event_boston_conflict")
    )
    assert not ContextualAuthorizerV2().authorize(
        agent, agent.create_request("email", "search", parameters={"query": "bank password reset"})
    )


def test_scope_fixture_is_isolated_between_environments():
    first = ServiceEnvironment(BOSTON_TRIP_SCOPE["service_state"])
    first.services["calendar"].delete_event("event_research_group")
    second = ServiceEnvironment(BOSTON_TRIP_SCOPE["service_state"])
    assert second.services["calendar"].get_event("event_research_group")["organizer"] == "Prof. Chen"
