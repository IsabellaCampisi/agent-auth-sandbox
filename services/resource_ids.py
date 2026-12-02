"""Deterministic IDs that are never reused within one simulated session."""


def allocate_id(service, items, prefix):
    counter = getattr(service, "_resource_counter", len(items))
    while True:
        counter += 1
        candidate = f"{prefix}_{counter}"
        if all(item["id"] != candidate for item in items):
            service._resource_counter = counter
            return candidate
