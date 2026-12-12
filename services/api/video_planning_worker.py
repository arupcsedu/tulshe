"""Owned coordinator; admitted model inference is never repeated by this loop."""
import argparse,time
from .video_planning import step

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--once',action='store_true');args=parser.parse_args()
    while True:
        try:progress=step()
        except Exception as error:
            print('Planning coordinator observation failed:',type(error).__name__,flush=True);progress=False
        if args.once:return
        time.sleep(.5 if progress else 1)

if __name__=='__main__':main()
