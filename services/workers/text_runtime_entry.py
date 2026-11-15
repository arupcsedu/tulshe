"""Private engine bootstrap: service credential from file, redacted logs."""
import io,os,runpy,sys
from pathlib import Path
class Redacted(io.TextIOBase):
 def __init__(self,stream,secret):self.stream=stream;self.secret=secret
 def write(self,value):return self.stream.write(value.replace(self.secret,'[REDACTED]'))
 def flush(self):return self.stream.flush()
 def isatty(self):return False
 @property
 def encoding(self):return self.stream.encoding

def main():
 secret=Path(os.environ['TULSHE_ENGINE_TOKEN_FILE']).read_text().strip()
 if len(secret)<32:raise ValueError('Private engine identity is missing')
 sys.stdout=Redacted(sys.stdout,secret);sys.stderr=Redacted(sys.stderr,secret)
 flags=sys.argv[1:];sys.argv=['sglang.launch_server',*flags,'--api-key',secret]
 runpy.run_module('sglang.launch_server',run_name='__main__')
if __name__=='__main__':main()
