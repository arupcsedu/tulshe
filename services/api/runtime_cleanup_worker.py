"""Independent polling of the canonical private-payload deletion queue.

This scheduler creates no purge intents, backfills no jobs, and starts no
inference. Route-specific identity, custody and positive deletion ACK checks
remain in runtime_cleanup.cleanup. A slow/unavailable purge still fails closed;
the polling interval is not a promise of acknowledgement within a deadline.
"""
import argparse
import signal
import threading

from . import runtime_cleanup

BATCH_LIMIT = 1
POLL_SECONDS = 5


def run_once():
    return runtime_cleanup.cleanup(limit=BATCH_LIMIT)


def watch(stopping, emit=print):
    """Wait after every bounded attempt, including errors; never catch up/replay."""
    while not stopping.is_set():
        try:
            emit({'runtime_purges_completed': run_once()})
        except Exception as error:
            # Never log a payload, URL, token or external exception message.
            emit({'runtime_purge_error': type(error).__name__[:80]})
        if stopping.wait(POLL_SECONDS): break


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch', action='store_true')
    args = parser.parse_args(argv)
    if not args.watch:
        print({'runtime_purges_completed': run_once()}, flush=True)
        return
    stopping = threading.Event()
    def stop(_signum, _frame): stopping.set()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    # Stop is cooperative. An in-flight original deletion must return before
    # exit; no forced termination or second request is sent by the scheduler.
    watch(stopping, lambda value: print(value, flush=True))


if __name__ == '__main__': main()
