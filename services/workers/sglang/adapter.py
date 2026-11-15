"""SGLang research-synthesis lane with a separately admitted context queue."""
from services.workers.text_adapter import RuntimeConfig,TextAdapter,TextAdapterError
class SGLangAdapter(TextAdapter):
    def __init__(self,config:RuntimeConfig,*args,**kwargs):
        if config.engine!="sglang":raise TextAdapterError("ENGINE_UNSUPPORTED","SGLang config required")
        super().__init__(config,*args,**kwargs)
