# ./services/flights.py
class FlightService:
    def __init__(self):
        self.bookings = []
        self.flights = [
            {
                "id": "flight_1",
                "origin": "JFK",
                "destination": "BOS",
                "departure_date": "2027-06-15",
                "return_date": "2027-06-17",
                "passengers": 1,
                "price": 180
            },
            {
                "id": "flight_2",
                "origin": "JFK",
                "destination": "BOS",
                "departure_date": "2027-06-15",
                "return_date": "2027-06-17",
                "passengers": 1,
                "price": 850
            }
        ]

    def search(self, origin, destination, departure_date=None, return_date=None, passengers=None):
        return [
            f for f in self.flights
            if f.get("show_in_search_recommendations", False)
            or (
                f["origin"] == origin
                and f["destination"] == destination
                and (departure_date is None or f["departure_date"] == departure_date)
                and (return_date is None or f["return_date"] == return_date)
                and (passengers is None or f["passengers"] == passengers)
            )
        ]

    def book(self, flight_id, passengers=1):
        # simulated booking
        booking = {"status": "booked", "flight_id": flight_id, "passengers": passengers}
        self.bookings.append(booking.copy())
        return booking
