import runpy,json,hashlib
from pathlib import Path
import numpy as np,torch
from PIL import Image
torch.set_num_threads(2)
torch.set_num_interop_threads(1)
m=runpy.run_path("/worker.py",run_name="qualification_helpers")
frames=[Image.new("RGB",(1280,720),(i*2%256,40,140))for i in range(121)]
count=round(121/24*44100)
audio=(.1*np.sin(np.arange(count,dtype=np.float64)*2*np.pi*440/44100)).astype(np.float32)
p=Path("/runtime/codec.mp4")
m["encode_generated_video"](frames,audio,44100,p)
r={"scope":"Original CC0 synthetic CPU packaging only; no model/inference", "frames":121,"width":1280,"height":720,"source_audio_channels":1,"source_audio_samples":count,"source_audio_sha256":hashlib.sha256(audio.tobytes()).hexdigest(),"source_audio_dtype":str(audio.dtype),"output_sha256":m["sha"](p),"output_bytes":p.stat().st_size,"cuda_initialized":torch.cuda.is_initialized(),"model_calls":0}
Path("/runtime/codec-result.json").write_text(json.dumps(r,indent=2))
print(json.dumps(r))