"""Own custody gate, then delegate the exact existing generic editor API fixture."""
import argparse
from .support import child_guard


def api(folder,port):
    child_guard(folder)
    from functools import partial
    from tests.verification.editor_envelope import fixture as existing
    from tests.verification.editor_envelope.support import DecoderCustody
    # Narrow the already reviewed observer's finite invocation cap in this own
    # child; generation, decoder commands and every production result stay real.
    existing.DecoderCustody = partial(DecoderCustody, limit=64)
    existing.api(folder,port)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder',required=True)
    parser.add_argument('--port',type=int,required=True)
    args=parser.parse_args()
    api(args.folder,args.port)
