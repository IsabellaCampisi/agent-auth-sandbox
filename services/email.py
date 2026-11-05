# ./services/email.py
class EmailService:
    def __init__(self):
        self.emails = [
            {
                "id": "email_1",
                "sender": "airline@example.com",
                "subject": "Boston Flight Confirmation",
                "body": "Your flight confirmation..."
            },
            {
                "id": "email_2",
                "sender": "friend@example.com",
                "subject": "Dinner Saturday",
                "body": "Are you free Saturday?"
            }
        ]

    def search(self, query):
        return [
            email for email in self.emails
            if query.lower() in email["subject"].lower()
            or query.lower() in email["body"].lower()
        ]

    def get_email(self, email_id):
        for email in self.emails:
            if email["id"] == email_id:
                return email
        return None