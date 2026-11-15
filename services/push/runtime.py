from .config import PushPolicy
from .crypto import TokenVault
from .providers import configured_transports
from .service import PushService
from .store import PostgresStore

def create_service(transaction,*,with_transports=False):
    vault=TokenVault.from_env();policy=PushPolicy.from_env(token_vault_ready=vault is not None)
    return PushService(transaction,PostgresStore(),policy,vault,configured_transports(policy) if with_transports else {})
