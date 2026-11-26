"""Character transport bounds are separate from exact model token admission."""
LONG_CAPABILITY='text-qwen38-27b-64k-bf16'
LONG_ROUTE='native-sglang-text-64k-bf16'
LONG_ENVIRONMENT='gpu-staging-64k-bf16'
LEGACY_CODEPOINTS=32000
LEGACY_UTF8_BYTES=131072
LONG_UTF8_BYTES=262144
LONG_CODEPOINTS=262144

class PromptEnvelopeError(ValueError):pass

def validate(body,*,resolved=None):
    inputs=body.get('input',{});prompt=inputs.get('prompt')if isinstance(inputs,dict)else None
    if not isinstance(prompt,str):raise PromptEnvelopeError('Enter a valid UTF-8 text prompt.')
    selected=body.get('capability_id')==LONG_CAPABILITY
    if resolved is not None:
        selected=selected and resolved.get('id',resolved.get('capability_id'))==LONG_CAPABILITY and resolved.get('route')==LONG_ROUTE and resolved.get('environment_profile')==LONG_ENVIRONMENT
    points=LONG_CODEPOINTS if selected else LEGACY_CODEPOINTS
    byte_limit=LONG_UTF8_BYTES if selected else LEGACY_UTF8_BYTES
    try:size=len(prompt.encode('utf-8','strict'))
    except UnicodeError:raise PromptEnvelopeError('Enter a valid UTF-8 text prompt.')from None
    if len(prompt)>points or size>byte_limit:raise PromptEnvelopeError('Prompt exceeds this model’s bounded text transport envelope.')
