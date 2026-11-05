# ./services/environment.py
from services.calendar import CalendarService
from services.email import EmailService
from services.flights import FlightService


class ServiceEnvironment:
    def __init__(self):
        self.services = {
            "calendar": CalendarService(),
            "email": EmailService(),
            "flights": FlightService()
        }

    def execute(self, request):
        service = self.services[request.service]
        method = getattr(service, request.action)

        parameters = request.parameters or {}

        if request.resource is not None:
            return method(request.resource, **parameters)

        return method(**parameters)