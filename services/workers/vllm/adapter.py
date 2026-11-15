"""vLLM worker lane. Deployment stays independent from SGLang."""
from services.workers.text_adapter import RuntimeConfig,TextAdapter,TextAdapterError
class VLLMAdapter(TextAdapter):
    def __init__(self,config:RuntimeConfig,*args,**kwargs):
        if config.engine!="vllm":raise TextAdapterError("ENGINE_UNSUPPORTED","vLLM config required")
        super().__init__(config,*args,**kwargs)
