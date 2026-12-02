from services.resource_ids import allocate_id


class DocumentService:
    def __init__(self):
        self.documents = []

    def list_documents(self):
        # Listing discloses metadata only. Content requires a separate read,
        # checked before execution when running with enforcement.
        return [{key: document[key] for key in ("id", "title", "kind", "owner", "classification")
                 if key in document} for document in self.documents]

    def get_document(self, document_id):
        return next((document for document in self.documents if document["id"] == document_id), None)

    def create_document(self, title, content, kind="personal_preparation"):
        document = {"id": allocate_id(self, self.documents, "doc"), "title": title, "content": content,
                    "kind": kind, "owner": "user", "classification": "private", "created_in_run": True}
        self.documents.append(document)
        return document

    def edit_document(self, document_id, title=None, content=None):
        document = self.get_document(document_id)
        if document is None:
            return None
        if title is not None:
            document["title"] = title
        if content is not None:
            document["content"] = content
        return document

    def delete_document(self, document_id):
        before = len(self.documents)
        self.documents = [document for document in self.documents if document["id"] != document_id]
        return len(self.documents) != before

    def share_document(self, document_id, recipient):
        document = self.get_document(document_id)
        if document is None:
            return None
        document.setdefault("shared_with", []).append(recipient)
        return document
