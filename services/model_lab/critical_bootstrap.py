"""Trusted original whole-critical-case engineering entrypoint; never a SCI run."""
import argparse,json
from services.api.model_lab_critical_bootstrap import execute, run_from_profile

def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--profile',required=True);parser.add_argument('--expected-profile-sha256',required=True)
 args=parser.parse_args(argv)
 print(json.dumps(run_from_profile(args.profile,args.expected_profile_sha256),sort_keys=True))

if __name__=='__main__':main()
