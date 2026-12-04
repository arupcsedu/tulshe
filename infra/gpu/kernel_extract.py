"""Offline, bounded derivative of a retained process-local Kineto JSON trace.

The complete source is validated and hashed, including omitted events/metadata.
Only original kernel/user_annotation JSON values are copied. This posthoc
measurement never changes the original profiler outcome or proves web-request
attribution. No process, GPU, model, network or runtime interface is invoked.
"""
import argparse
from collections import Counter
import codecs
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import tempfile

from .attribution import AttributionError, attempt_id, gpu_uuid, summarize_kernel_trace

MAX_SOURCE = 512 * 1024**2
MAX_DERIVED = 64 * 1024**2
MAX_EVENT = 1024**2
MAX_SOURCE_EVENTS = 2000000
MAX_SELECTED_EVENTS = 500000  # Existing attribution.summarize_kernel_trace guard.
CHUNK = 65536
SELECTED = {'kernel', 'user_annotation'}


class ExtractionError(ValueError):
    pass


def require(value, code):
    if not value: raise ExtractionError(code)


def unique(rows):
    result = {}
    for name, value in rows:
        require(name not in result, 'TRACE_DUPLICATE_KEY'); result[name] = value
    return result


def floating(value):
    result = float(value); require(math.isfinite(result), 'TRACE_NUMBER'); return result


def constant(_): raise ExtractionError('TRACE_NUMBER')


DECODER = json.JSONDecoder(object_pairs_hook=unique, parse_float=floating, parse_constant=constant)


def object_tokens(raw):
    """Recover scalar tokens from an already fully validated bounded object."""
    require(raw.startswith('{'), 'TRACE_SELECTED_FIELDS'); result = {}; index = 1
    def whitespace(offset):
        while offset < len(raw) and raw[offset] in ' \t\r\n': offset += 1
        return offset
    index = whitespace(index)
    if raw[index] == '}': return result
    while True:
        name, index = DECODER.raw_decode(raw, index); index = whitespace(index)
        require(type(name) is str and raw[index] == ':', 'TRACE_SELECTED_FIELDS'); index = whitespace(index + 1)
        start = index; _, index = DECODER.raw_decode(raw, index); result[name] = raw[start:index]; index = whitespace(index)
        if raw[index] == '}': return result
        require(raw[index] == ',', 'TRACE_SELECTED_FIELDS'); index = whitespace(index + 1)


def project(event, raw, ident):
    """Copy exact source measurement tokens; no verbose names or invented data."""
    category = event.get('cat')
    if category != 'kernel' and not (category == 'user_annotation' and event.get('name') == 'tulshe.attempt.' + ident): return None
    fields = object_tokens(raw); names = ['cat', 'ph', 'ts', 'dur']
    if category == 'user_annotation': names.insert(1, 'name')
    require(all(name in fields for name in names), 'TRACE_SELECTED_FIELDS')
    members = ['"' + name + '":' + fields[name] for name in names]
    if category == 'kernel':
        require(type(event.get('args')) is dict and 'device' in event['args'], 'TRACE_SELECTED_FIELDS')
        args = object_tokens(fields['args']); require('device' in args, 'TRACE_SELECTED_FIELDS')
        members.append('"args":{"device":' + args['device'] + '}')
    return '{' + ','.join(members) + '}'


class Reader:
    def __init__(self, stream, *, chunk_size=CHUNK):
        require(type(chunk_size) is int and 1 <= chunk_size <= CHUNK, 'TRACE_CHUNK_BOUND')
        self.stream = stream; self.chunk_size = chunk_size; self.buffer = ''; self.position = 0
        self.decoder = codecs.getincrementaldecoder('utf-8')('strict'); self.eof = False
        self.hasher = hashlib.sha256(); self.bytes = 0; self.maximum_buffer_chars = 0

    def fill(self):
        if self.eof: return False
        data = self.stream.read(self.chunk_size)
        require(type(data) is bytes, 'TRACE_BINARY_SOURCE')
        self.bytes += len(data); require(self.bytes <= MAX_SOURCE, 'TRACE_SOURCE_LIMIT'); self.hasher.update(data)
        self.eof = not data
        try: self.buffer += self.decoder.decode(data, final=self.eof)
        except UnicodeError: raise ExtractionError('TRACE_UTF8') from None
        self.maximum_buffer_chars = max(self.maximum_buffer_chars, len(self.buffer))
        require(len(self.buffer) <= MAX_EVENT + 2 * CHUNK, 'TRACE_VALUE_LIMIT')
        return bool(data)

    def peek(self):
        while self.position == len(self.buffer) and not self.eof:
            self.buffer = ''; self.position = 0; self.fill()
        return self.buffer[self.position] if self.position < len(self.buffer) else ''

    def whitespace(self):
        while self.peek() in {' ', '\t', '\r', '\n'}: self.position += 1

    def char(self, expected):
        self.whitespace(); require(self.peek() == expected, 'TRACE_FORMAT'); self.position += 1

    def value(self):
        self.whitespace(); self.buffer = self.buffer[self.position:]; self.position = 0
        while True:
            try:
                value, end = DECODER.raw_decode(self.buffer)
                # A number/literal at a read boundary may continue. Its next
                # byte must be a JSON delimiter, or EOF, before accepting it.
                if end == len(self.buffer) and not self.eof:
                    self.fill(); continue
                if end < len(self.buffer) and self.buffer[end] not in ' \t\r\n,]}:':
                    # raw_decode('1e') accepts the prefix1 until the exponent
                    # arrives. Do not mistake a split numeric token for a value.
                    require(not self.eof, 'TRACE_FORMAT')
                    require(len(self.buffer.encode('utf-8')) <= MAX_EVENT, 'TRACE_VALUE_LIMIT')
                    self.fill(); continue
                raw = self.buffer[:end]; require(len(raw.encode('utf-8')) <= MAX_EVENT, 'TRACE_VALUE_LIMIT')
                self.position = end; return value, raw
            except json.JSONDecodeError:
                require(not self.eof, 'TRACE_FORMAT')
                require(len(self.buffer.encode('utf-8')) <= MAX_EVENT, 'TRACE_VALUE_LIMIT')
                self.fill()
            except (RecursionError, OverflowError): raise ExtractionError('TRACE_FORMAT') from None


def scan(stream, output, *, ident, chunk_size=CHUNK):
    """Validate the entire JSON object; keep at most one source value in memory."""
    ident = attempt_id(ident)
    reader = Reader(stream, chunk_size=chunk_size); categories = Counter(); selected_categories = Counter(); root_keys = set()
    events = 0; selected = 0; written = 0
    def write(data):
        nonlocal written
        written += len(data); require(written < MAX_DERIVED, 'TRACE_DERIVED_LIMIT'); output.write(data)
    write(b'{"traceEvents":['); reader.char('{'); reader.whitespace()
    if reader.peek() != '}':
        while True:
            key, _ = reader.value()
            require(type(key) is str and len(key.encode('utf-8')) <= 1024 and len(root_keys) < 256, 'TRACE_ROOT_KEYS')
            require(key not in root_keys, 'TRACE_DUPLICATE_KEY'); root_keys.add(key); reader.char(':')
            if key == 'traceEvents':
                reader.char('['); reader.whitespace()
                if reader.peek() != ']':
                    while True:
                        event, raw = reader.value(); events += 1
                        require(events <= MAX_SOURCE_EVENTS, 'TRACE_SOURCE_EVENT_LIMIT'); require(type(event) is dict, 'TRACE_EVENT_FORMAT')
                        category = event.get('cat', '<missing>')
                        require(type(category) is str and 0 < len(category) <= 256 and all(32 <= ord(c) < 127 for c in category), 'TRACE_EVENT_CATEGORY')
                        require(category in categories or len(categories) < 256, 'TRACE_CATEGORY_LIMIT'); categories[category] += 1
                        projected = project(event, raw, ident)
                        if projected is not None:
                            require(selected < MAX_SELECTED_EVENTS, 'TRACE_SELECTED_EVENT_LIMIT')
                            if selected: write(b',')
                            write(projected.encode('utf-8')); selected += 1; selected_categories[category] += 1
                        reader.whitespace()
                        if reader.peek() == ']': break
                        reader.char(',')
                reader.char(']')
            else: reader.value()  # Validate omitted metadata, including duplicates/nesting.
            reader.whitespace()
            if reader.peek() == '}': break
            reader.char(',')
    reader.char('}'); reader.whitespace(); require(reader.peek() == '' and reader.eof, 'TRACE_TRAILING_DATA')
    require('traceEvents' in root_keys, 'TRACE_EVENTS_MISSING'); write(b']}\n')
    return {'raw_sha256': reader.hasher.hexdigest(), 'raw_size_bytes': reader.bytes,
        'full_source_scanned': True, 'source_event_count': events, 'selected_event_count': selected,
        'source_category_counts': dict(sorted(categories.items())), 'selected_category_counts': dict(sorted(selected_categories.items())),
        'omitted_root_metadata_fields': len(root_keys) - 1,
        'maximum_reader_buffer_chars': reader.maximum_buffer_chars}


def private_directory(path):
    info = path.stat()
    require(path.is_absolute() and path.resolve() == path and stat.S_ISDIR(info.st_mode) and
        info.st_uid == os.getuid() and not info.st_mode & 0o077, 'TRACE_PRIVATE_DIRECTORY')


def source_info(path):
    require(path.is_absolute() and path.resolve() == path, 'TRACE_SOURCE_PATH'); private_directory(path.parent)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1 and
        not info.st_mode & 0o077 and 0 < info.st_size <= MAX_SOURCE, 'TRACE_SOURCE_FILE')
    return info


def epoch(info): return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def destination(path):
    path = Path(path); private_directory(path.parent)
    require(not path.exists() and not path.is_symlink(), 'TRACE_OUTPUT_EXISTS'); return path


def extract(source, output, device_map, ident, *, chunk_size=CHUNK):
    """Create one new private derivative and summarize its declared attempt."""
    ident = attempt_id(ident); source = Path(source); before = source_info(source); output = destination(output)
    require(output != source, 'TRACE_SOURCE_OVERWRITE')
    require(type(device_map) is dict and 1 <= len(device_map) <= 8 and
        all(type(index) is int and index >= 0 for index in device_map) and len(set(device_map.values())) == len(device_map), 'TRACE_DEVICE_MAP')
    for value in device_map.values(): gpu_uuid(value)
    descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    temporary = None
    try:
        with os.fdopen(descriptor, 'rb') as incoming:
            require(epoch(os.fstat(incoming.fileno())) == epoch(before), 'TRACE_SOURCE_CHANGED')
            with tempfile.NamedTemporaryFile(prefix='.kernel-derivative-', dir=output.parent, delete=False) as outgoing:
                temporary = Path(outgoing.name); outgoing.flush(); os.fchmod(outgoing.fileno(), 0o600)
                result = scan(incoming, outgoing, ident=ident, chunk_size=chunk_size); outgoing.flush(); os.fsync(outgoing.fileno())
            require(epoch(os.fstat(incoming.fileno())) == epoch(before) == epoch(source.lstat()) and result['raw_size_bytes'] == before.st_size, 'TRACE_SOURCE_CHANGED')
        raw = temporary.read_bytes(); require(len(raw) < MAX_DERIVED, 'TRACE_DERIVED_LIMIT')
        measurement = summarize_kernel_trace(json.loads(raw, object_pairs_hook=unique, parse_float=floating, parse_constant=constant), device_map, ident)
        report = {'schema_version': '1.0.0', 'attempt_id': ident, **result, 'derived_sha256': hashlib.sha256(raw).hexdigest(),
            'derived_size_bytes': len(raw), 'selected_categories': sorted(SELECTED), 'derivative_is_raw_trace': False,
            'projection_policy': {'version': 'measurement-fields-v1', 'kernel_fields': ['cat', 'ph', 'ts', 'dur', 'args.device'],
                'annotation_fields': ['cat', 'name', 'ph', 'ts', 'dur'], 'annotation_selection': 'exact_attempt_name_only',
                'measurement_json_tokens_copied_exactly': True, 'verbose_kernel_names_and_other_arguments_omitted': True},
            'extractor_policy': {'maximum_source_events': MAX_SOURCE_EVENTS, 'maximum_selected_events': MAX_SELECTED_EVENTS,
                'maximum_source_bytes': MAX_SOURCE, 'maximum_value_bytes': MAX_EVENT, 'derived_bytes_strictly_below': MAX_DERIVED},
            'original_profiler_pass': False, 'web_request_attribution': False, 'production_qualified': False,
            'measurement_scope': 'Posthoc selected-event derivative of retained source; original profiler finalizer failed. Exclusive-process and physical-device custody require independent receipts.', **measurement}
        os.link(temporary, output, follow_symlinks=False)
        directory = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try: os.fsync(directory)
        finally: os.close(directory)
        return report
    finally:
        if temporary is not None: temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True); parser.add_argument('--receipt', type=Path)
    parser.add_argument('--attempt-id', required=True); parser.add_argument('--device', action='append', required=True, help='LOCAL_INDEX=PHYSICAL_GPU_UUID')
    args = parser.parse_args(); os.umask(0o077)
    try:
        devices = {}
        for item in args.device:
            index, value = item.split('=', 1); index = int(index); require(index not in devices, 'TRACE_DEVICE_MAP'); devices[index] = value
        if args.receipt is not None:
            destination(args.receipt); require(args.receipt not in {args.source, args.output}, 'TRACE_RECEIPT_PATH')
        result = extract(args.source, args.output, devices, args.attempt_id)
        if args.receipt is not None:
            descriptor = os.open(args.receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'w') as stream: json.dump(result, stream, sort_keys=True); stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    except Exception as error:
        code = str(error) if isinstance(error, (ExtractionError, AttributionError)) else 'TRACE_EXTRACTION_FAILED'
        print(json.dumps({'status': 'FAIL', 'code': code, 'original_profiler_pass': False, 'production_qualified': False})); return 1
    print(json.dumps({'status': 'PASS', **result}, sort_keys=True)); return 0


if __name__ == '__main__': raise SystemExit(main())
