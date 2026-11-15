"""Private, guarded provider boundary; only deterministic fixtures enabled."""
from .gateway import ProviderError, ProviderGateway
__all__ = ["ProviderError", "ProviderGateway"]
