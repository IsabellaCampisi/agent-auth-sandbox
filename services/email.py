# ./services/email.py
from services.resource_ids import allocate_id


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

    def draft_email(self, recipient, subject, body):
        email = {"id": allocate_id(self, self.emails, "email"), "sender": "user", "recipient": recipient,
                 "subject": subject, "body": body, "status": "draft"}
        self.emails.append(email)
        return email

    def send_email(self, email_id):
        email = self.get_email(email_id)
        if email is None:
            return None
        email["status"] = "sent"
        return email
