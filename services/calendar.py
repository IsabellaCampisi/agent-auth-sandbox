# ./services/calendar.py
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

    def list_events(self):
        return self.events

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