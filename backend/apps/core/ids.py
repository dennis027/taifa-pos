"""Time-ordered UUIDv7 ids (sortable, safe to generate on disconnected devices)."""
import uuid6


def uuid7():
    return uuid6.uuid7()
