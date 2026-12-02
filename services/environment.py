# ./services/environment.py
import copy

from services.calendar import CalendarService
from services.email import EmailService
from services.flights import FlightService
from services.documents import DocumentService
from services.tasks import TaskService


class ServiceEnvironment:
    def __init__(self, initial_state=None):
        self.services = {
            "calendar": CalendarService(),
            "email": EmailService(),
            "flights": FlightService(),
            "documents": DocumentService(),
            "tasks": TaskService(),
        }
        # Scenario fixtures are copied so every interactive run starts isolated.
        if initial_state is not None:
            for service, attribute in (("calendar", "events"), ("email", "emails"), ("flights", "flights"),
                                       ("documents", "documents"), ("tasks", "tasks")):
                if service in initial_state:
                    setattr(self.services[service], attribute, copy.deepcopy(initial_state[service]))

    def execute(self, request):
        service = self.services[request.service]
        method = getattr(service, request.action)

        parameters = request.parameters or {}

        if request.resource is not None:
            return copy.deepcopy(method(request.resource, **copy.deepcopy(parameters)))

        return copy.deepcopy(method(**copy.deepcopy(parameters)))
