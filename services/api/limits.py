"""Shared public upload limits; no API/job imports or side effects."""
MAX_UPLOAD_BYTES=20*1024*1024
UPLOAD_PART_BYTES=5*1024*1024
ALLOWED_UPLOAD_MIME=frozenset({'text/plain','audio/wav','audio/mpeg','image/png','image/jpeg','video/mp4'})
def upload_policy():
 return {'max_size_bytes':MAX_UPLOAD_BYTES,'part_size_bytes':UPLOAD_PART_BYTES,'multipart_part_size_bytes':UPLOAD_PART_BYTES,'allowed_mime_types':sorted(ALLOWED_UPLOAD_MIME)}
