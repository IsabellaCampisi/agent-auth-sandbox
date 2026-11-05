# ./authorization/base.py
class Authorizer:

    def authorize(self, agent, request):
        raise NotImplementedError