"""Reviewed public model identities; concrete digests are frozen after staging."""
MODELS={
 'embedding':{'model_id':'Qwen/Qwen3-Embedding-0.6B','revision':'97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3','license':'Apache-2.0','checkpoint_digest':'2281c35f66a8cd77076b3fdf14243feaf071f1cfa5811f6a93e67220aef69362'},
 'reranker':{'model_id':'Qwen/Qwen3-Reranker-0.6B','revision':'e61197ed45024b0ed8a2d74b80b4d909f1255473','license':'Apache-2.0','checkpoint_digest':'79190ad90811d715f5e5dd3f9fdd86f708441d86193de8d630afd83a0e12d03b'},
 'asr':{'model_id':'openai/whisper-tiny.en','revision':'87c7102498dcde7456f24cfd30239ca606ed9063','license':'Apache-2.0','checkpoint_digest':'facf8ba9459e749b8efe373b10bc7560cfaaf45f94dbacf4b8ff5d65d3ad3c28'},
}
IMAGE='vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833'
RELEASE='qwen3-retrieval-06b-cpu-t550-v1'
ASR_RELEASE='whisper-tiny-en-cpu-t550-v1'
TOKENIZERS={
 'embedding':'51d8e1a35e88d4fa55c98161920ba75fba0dc331bff904a00fcdeb69764e8f72',
 'reranker':'8765ead82c2f66f0234cd784a67d12eb762cee8b65215de0b3b32d7ac04e735e',
 'asr':'864ac2e216b826d017e24913d9fe3a5f6cb981c9ce95ed27a00020676557df1e',
}

# Capture loaded adapter source once. A running old process must not claim the
# identity of newly edited mounted files; rolling code changes require restart.
import hashlib,json
from pathlib import Path
_records=[{'file':name,'sha256':hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()} for name in ['pins.py','runtime.py','server.py','client.py']]
ADAPTER_DIGEST=hashlib.sha256(json.dumps(_records,sort_keys=True,separators=(',',':')).encode()).hexdigest()
