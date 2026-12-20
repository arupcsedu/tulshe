"""Explicit local engineering scanner collection; no import-time effects."""
import argparse
import json


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--expected-profile-sha256', required=True)
    args = parser.parse_args(argv)
    from services.api.model_lab_scanner_bootstrap import execute_from_profile
    print(json.dumps(execute_from_profile(args.profile, args.expected_profile_sha256), sort_keys=True))


if __name__ == '__main__': main()
