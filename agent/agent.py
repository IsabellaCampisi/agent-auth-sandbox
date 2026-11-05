# ./agent/agent.py
from models import AuthorizationRequest


class Agent:
    def __init__(self, agent_id, mission, permissions, mission_constraints=None):
        self.agent_id = agent_id
        self.mission = mission
        self.permissions = permissions
        # This structured policy is deliberately separate from the natural-language
        # mission.  It is the inspectable context supplied to the authorizer.
        self.mission_constraints = mission_constraints or {}
        self.action_history = []

    def create_request(
        self,
        service,
        action,
        resource=None,
        parameters=None
    ):
        request = AuthorizationRequest(
            agent_id=self.agent_id,
            service=service,
            action=action,
            resource=resource,
            parameters=parameters or {}
        )
        self.action_history.append(request)
        return request
