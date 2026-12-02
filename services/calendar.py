# ./services/calendar.py
from datetime import date as calendar_date
from services.resource_ids import allocate_id


class CalendarService:
    def __init__(self):
        self.events = [
            {
                "id": "event_1",
                "title": "CS Lecture",
                "date": "2026-10-10",
            },
            {
                "id": "event_2",
                "title": "Dinner with Alice",
                "date": "2026-10-11",
            }
        ]

    def list_events(self, start_date=None, end_date=None):
        return [
            event for event in self.events
            if (start_date is None or event["date"] >= start_date)
            and (end_date is None or event["date"] <= end_date)
        ]

    def get_event(self, event_id):
        for event in self.events:
            if event["id"] == event_id:
                return event
        return None

    def delete_event(self, event_id):
        self.events = [
            e for e in self.events
            if e["id"] != event_id
        ]
        return True

    def create_event(self, title, date, description=""):
        event = {"id": allocate_id(self, self.events, "event"), "title": title, "date": date,
                 "description": description, "organizer": "user", "attendees": []}
        self.events.append(event)
        return event

    def update_event(self, event_id, title=None, date=None, description=None):
        event = self.get_event(event_id)
        if event is None:
            return None
        if date is not None and "weekday" in event:
            event["weekday"] = calendar_date.fromisoformat(date).strftime("%A")
        for name, value in (("title", title), ("date", date), ("description", description)):
            if value is not None:
                event[name] = value
        return event
