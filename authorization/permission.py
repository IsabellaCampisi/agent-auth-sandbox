# ./authorization/permission.py
from authorization.base import Authorizer
class PermissionAuthorizer(Authorizer):

    def authorize(self, agent, request):
        permission = f"{request.service}:{request.action}"

        return permission in agent.permissions