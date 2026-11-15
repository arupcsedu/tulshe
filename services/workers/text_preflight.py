"""Exact private tokenizer preflight with no inference intent or generation call."""
import httpx
from . import text_registry
from .text_adapter import RuntimeConfig,TextAdapterError


def input_tokens(prompt,cap,parameters,*,_transport=None):
    cfg=text_registry.configuration('interactive');secret=text_registry.token('interactive')
    if not cfg or len(secret)<32:raise TextAdapterError('TEXT_RUNTIME_UNAVAILABLE','The exact tokenizer is unavailable')
    for key,config_key in [('model_id','model_id'),('release_id','release_id'),('checkpoint_digest','checkpoint_digest'),('runtime_image_digest','image_digest'),('tokenizer_digest','tokenizer_digest'),('template_digest','template_digest'),('upstream_revision','upstream_revision')]:
        if cap.get(key)!=cfg.get(config_key):raise TextAdapterError('RELEASE_MISMATCH','The accepted tokenizer profile changed')
    origin=text_registry.private_origin(cfg.get('tokenizer_base_url',cfg['base_url']))
    runtime=RuntimeConfig(**{key:value for key,value in cfg.items() if key in RuntimeConfig.__dataclass_fields__})
    body={'model':cfg['model_id'],'messages':[{'role':'user','content':prompt}],'add_generation_prompt':True,'add_special_tokens':False,'chat_template_kwargs':cfg.get('chat_template_kwargs',{})}
    try:
        with httpx.Client(base_url=origin,timeout=httpx.Timeout(10,connect=2),trust_env=False,follow_redirects=False,transport=_transport) as client:
            with client.stream('POST','/tokenize',headers={'Authorization':'Bearer '+secret},json=body) as response:
                raw=bytearray()
                for block in response.iter_bytes():
                    raw.extend(block)
                    if len(raw)>1048576:raise TextAdapterError('TOKENIZER_FAILED','Tokenizer response exceeds its bound')
                if response.status_code!=200:raise TextAdapterError('TOKENIZER_FAILED','The exact tokenizer did not complete')
        import json
        value=json.loads(raw);tokens=value.get('tokens')
    except (httpx.HTTPError,ValueError,AttributeError):raise TextAdapterError('TOKENIZER_FAILED','The exact tokenizer did not complete') from None
    if not isinstance(tokens,list) or type(value.get('count')) is not int or value['count']!=len(tokens) or any(type(token) is not int or token<0 for token in tokens):raise TextAdapterError('TOKENIZER_FAILED','The exact tokenizer returned invalid token identities')
    maximum=parameters.get('max_output_tokens',cap['limits']['max_output_tokens'])
    if len(tokens)>min(runtime.max_input_tokens,cap['limits']['max_input_tokens']) or len(tokens)+maximum+runtime.reserved_context_tokens>runtime.context_window:raise TextAdapterError('TOKEN_LIMIT','The templated request exceeds the exact admitted context')
    return len(tokens)
