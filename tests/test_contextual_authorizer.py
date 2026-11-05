from agent.agent import Agent
from authorization.contextual import ContextualAuthorizer
from scenarios.scenarios import FLIGHT_FACTS
from services.flights import FlightService


def test_contextual_authorizer_applies_flight_budget():
    agent = Agent(
        "agent_1",
        "Plan a Boston trip under $500.",
        ["flights:book"],
        {
            "allowed_operations": ["flights:book"],
            "max_flight_price": 500,
            "allowed_destinations": ["BOS"],
            "resource_facts": {
                "flight_ok": {"price": 180, "destination": "BOS"},
                "flight_expensive": {"price": 850, "destination": "BOS"},
            },
        },
    )
    authorizer = ContextualAuthorizer()

    assert authorizer.authorize(
        agent, agent.create_request("flights", "book", "flight_ok")
    )
    assert not authorizer.authorize(
        agent, agent.create_request("flights", "book", "flight_expensive")
    )


def test_contextual_authorizer_requires_permission_before_context():
    agent = Agent(
        "agent_1", "Read calendar", [], {"allowed_operations": ["calendar:list_events"]}
    )
    assert not ContextualAuthorizer().authorize(
        agent, agent.create_request("calendar", "list_events")
    )


def test_contextual_authorizer_denies_unknown_flight_and_wrong_search_destination():
    agent = Agent(
        "agent_1", "Boston travel", ["flights:book", "flights:search"],
        {"allowed_operations": ["flights:book", "flights:search"],
         "max_flight_price": 500, "allowed_destinations": ["BOS"],
         "resource_facts": FLIGHT_FACTS},
    )
    authorizer = ContextualAuthorizer()
    assert not authorizer.authorize(agent, agent.create_request("flights", "book", "unknown_flight"))
    assert not authorizer.authorize(
        agent, agent.create_request("flights", "search", parameters={"origin": "JFK", "destination": "LAX"})
    )


def test_scenario_flight_facts_derive_from_service_catalog():
    assert FLIGHT_FACTS == {
        flight["id"]: {"price": flight["price"], "destination": flight["destination"]}
        for flight in FlightService().flights
    }
