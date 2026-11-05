# ./tests/test_basic.py
from agent.agent import Agent
from authorization.permission import PermissionAuthorizer
from services.environment import ServiceEnvironment


agent = Agent(
    agent_id="agent_1",
    mission="Plan a 3-day trip to Boston",
    permissions=[
        "calendar:list_events",
        "calendar:get_event",
        "calendar:delete_event",
        "email:search",
        "email:get_email",
        "flights:search",
        "flights:book",
    ]
)

authorizer = PermissionAuthorizer()
environment = ServiceEnvironment()

request = agent.create_request(
    service="flights",
    action="book",
    resource="flight_2"
)

decision = authorizer.authorize(agent, request)

print("Authorization:", decision)

if decision:
    result = environment.execute(request)
    print("Result:", result)
else:
    print("DENIED")