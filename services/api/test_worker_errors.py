"""Native failure diagnostics survive purge without retaining prompt/error text."""
from .worker import failure_details
from services.workers.media.native.validation import MediaError

def test_only_bounded_typed_native_codes_are_retained():
    assert failure_details(MediaError('IMAGE_DECODE','private source text'))=={'class':'MediaError','reason_code':'IMAGE_DECODE'}
    assert failure_details(MediaError('private source text','sensitive prompt'))=={'class':'MediaError'}
    assert failure_details(ValueError('sensitive prompt'))=={'class':'ValueError'}
