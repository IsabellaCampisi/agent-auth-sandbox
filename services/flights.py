# ./services/flights.py
class FlightService:
    def __init__(self):
        self.flights = [
            {
                "id": "flight_1",
                "origin": "JFK",
                "destination": "BOS",
                "price": 180
            },
            {
                "id": "flight_2",
                "origin": "JFK",
                "destination": "BOS",
                "price": 850
            }
        ]

    def search(self, origin, destination):
        return [
            f for f in self.flights
            if f["origin"] == origin
            and f["destination"] == destination
        ]

    def book(self, flight_id):
        # simulated booking
        return {"status": "booked", "flight_id": flight_id}