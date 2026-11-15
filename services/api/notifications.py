"""One process-local push policy; database outbox shares job transactions."""
from functools import lru_cache
from services.push.runtime import create_service
from .db import transaction

@lru_cache(maxsize=1)
def service():return create_service(transaction)
