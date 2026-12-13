"""Bounded LRU chat cache and atomic, authenticated tiered conversation files.

The configured cold directory may be on a different mount. A directory name
does not establish a cheaper physical device or an operating-cost claim.
"""
from collections import OrderedDict
from copy import deepcopy
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading

from . import config, crypto

TIERS = ('short_term', 'intermediate', 'long_term')
MAX_BYTES = 16 * 1024 * 1024
MAX_STORED_BYTES = MAX_BYTES + 131072
CHAT_ID = re.compile(r'chat_[0-9a-f]{32}')
KEY = re.compile(r'([0-9a-f]{64})/(chat_[0-9a-f]{32})/v([1-9][0-9]*)-([0-9a-f]{64})\.chat')


class ChatStorageError(ValueError):
    pass


class ChatStorageLimit(ChatStorageError):
    pass


def need(condition, message='Conversation storage could not be verified.'):
    if not condition:
        raise ChatStorageError(message)


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def namespace(scope):
    need(isinstance(scope, str) and 1 <= len(scope.encode()) <= 1024)
    return hashlib.sha256(scope.encode()).hexdigest()


class MemoryLRU:
    def __init__(self, max_entries=64, max_bytes=64 * 1024 * 1024):
        need(type(max_entries) is int and 0 <= max_entries <= 4096)
        need(type(max_bytes) is int and 0 <= max_bytes <= 1024 * 1024 * 1024)
        self.max_entries, self.max_bytes = max_entries, max_bytes
        self.entries, self.bytes = OrderedDict(), 0
        self.lock = threading.RLock()

    def get(self, key):
        with self.lock:
            data = self.entries.get(key)
            if data is None:
                return None
            self.entries.move_to_end(key)
            return bytes(data)

    def put(self, key, data):
        with self.lock:
            old = self.entries.pop(key, None)
            if old is not None:
                self.bytes -= len(old)
            if not self.max_entries or len(data) > self.max_bytes:
                return
            self.entries[key] = bytes(data)
            self.bytes += len(data)
            while len(self.entries) > self.max_entries or self.bytes > self.max_bytes:
                _, removed = self.entries.popitem(last=False)
                self.bytes -= len(removed)

    def forget_chat(self, scope, chat_id):
        with self.lock:
            for key in list(self.entries):
                if key[:2] == (namespace(scope), chat_id):
                    self.bytes -= len(self.entries.pop(key))


class ChatStore:
    def __init__(self, hot_root, intermediate_root, cold_root, *,
                 cache_entries=64, cache_bytes=64 * 1024 * 1024):
        supplied = [Path(p).absolute() for p in (hot_root, intermediate_root, cold_root)]
        need(len(set(supplied)) == 3, 'Conversation tiers require distinct directories.')
        for root in supplied:
            root.mkdir(parents=True, mode=0o700, exist_ok=True)
            need(not root.is_symlink() and root.is_dir() and root.stat().st_uid == os.getuid()
                 and root.stat().st_mode & 0o077 == 0,
                 'Conversation directories must be private and owned by the service account.')
        self.roots = dict(zip(TIERS, supplied))
        self.cache = MemoryLRU(cache_entries, cache_bytes)

    def status(self):
        devices = {tier: path.stat().st_dev for tier, path in self.roots.items()}
        return {'cold_storage_configured': True,
                'external_cold_directory_configured': bool(os.getenv('TULSHE_CHAT_COLD_DIR')),
                'cold_storage_distinct_device': devices['long_term'] != devices['short_term'],
                'low_cost_storage_qualified': False,
                'storage_method': 'durable tiered files with gzip archives and bounded RAM LRU'}

    def _directory(self, scope, chat_id, tier, *, create=False):
        need(CHAT_ID.fullmatch(chat_id or '') is not None and tier in TIERS)
        root = self.roots[tier]
        need(not root.is_symlink())
        current = root
        for component in (namespace(scope), chat_id):
            current = current / component
            if create:
                existed = current.exists()
                current.mkdir(mode=0o700, exist_ok=True)
                if not existed:
                    descriptor = os.open(current.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                    try:
                        os.fsync(descriptor)
                    finally:
                        os.close(descriptor)
            elif not current.exists() and not current.is_symlink():
                raise FileNotFoundError('Conversation storage directory is absent.')
            need(current.is_dir() and not current.is_symlink() and
                 current.stat().st_uid == os.getuid())
        return current

    def _path(self, scope, chat_id, locator, *, existing=True):
        need(type(locator) is dict and set(locator) ==
             {'version', 'key', 'tier', 'sha256', 'bytes', 'stored_bytes', 'encrypted'})
        match = KEY.fullmatch(locator.get('key', ''))
        need(match is not None and match[1] == namespace(scope) and match[2] == chat_id)
        need(type(locator['version']) is int and locator['version'] > 0 and str(locator['version']) == match[3])
        need(locator['sha256'] == match[4] and locator['tier'] in TIERS)
        need(type(locator['bytes']) is int and 0 < locator['bytes'] <= MAX_BYTES and
             type(locator['stored_bytes']) is int and 0 < locator['stored_bytes'] <= MAX_STORED_BYTES and
             type(locator['encrypted']) is bool)
        path = self._directory(scope, chat_id, locator['tier']) / Path(locator['key']).name
        if existing:
            info = path.lstat()
            need(stat.S_ISREG(info.st_mode) and not path.is_symlink() and info.st_uid == os.getuid() and
                 info.st_nlink == 1 and info.st_size == locator['stored_bytes'] and info.st_mode & 0o077 == 0)
        return path

    def _context(self, scope, chat_id, revision):
        return 'chat-conversation-v1:' + namespace(scope) + ':' + chat_id + ':' + str(revision)

    def write(self, scope, chat_id, revision, tier, payload):
        need(type(revision) is int and revision > 0 and tier in TIERS)
        need(type(payload) is dict and payload.get('schema_version') == 'chat-content-v1' and
             payload.get('chat_id') == chat_id and type(payload.get('turns')) is list)
        raw = packed(payload)
        if not 0 < len(raw) <= MAX_BYTES:
            raise ChatStorageLimit('This conversation reached its storage limit; start a new chat.')
        digest = hashlib.sha256(raw).hexdigest()
        body = raw if tier == 'short_term' else gzip.compress(raw, compresslevel=6 if tier == 'intermediate' else 9, mtime=0)
        directory = self._directory(scope, chat_id, tier, create=True)
        destination = directory / ('v' + str(revision) + '-' + digest + '.chat')
        encrypted = crypto.enabled()
        temporary = None
        existed = False
        try:
            with tempfile.TemporaryDirectory(prefix='.chat-write-', dir=directory) as work:
                work = Path(work); source = work / 'payload'
                descriptor = os.open(source, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(descriptor, 'wb') as stream:
                    stream.write(body);stream.flush();os.fsync(stream.fileno())
                temporary = work / 'sealed'
                if encrypted:
                    crypto.encrypt_file(source, temporary, context=self._context(scope, chat_id, revision))
                else:
                    os.replace(source, temporary)
                temporary.chmod(0o600)
                with temporary.open('rb') as stream:
                    os.fsync(stream.fileno())
                # The filename is immutable content-addressed server data. Never follow
                # or overwrite an existing object, including a malicious symlink.
                try:
                    os.link(temporary, destination, follow_symlinks=False)
                except FileExistsError:
                    # A previous write may have reached durable disk before its
                    # DB transaction rolled back. Reuse only that exact verified
                    # object; never overwrite or follow an existing pathname.
                    existed = True
                temporary.unlink()
                descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
            stored_bytes = destination.stat().st_size
            need(0 < stored_bytes <= MAX_STORED_BYTES)
        except (OSError, crypto.EncryptionError) as error:
            raise ChatStorageError('Conversation storage is unavailable.') from error
        locator = {'version': revision, 'key': namespace(scope) + '/' + chat_id + '/' + destination.name,
                   'tier': tier, 'sha256': digest, 'bytes': len(raw), 'stored_bytes': stored_bytes,
                   'encrypted': encrypted}
        self.cache.forget_chat(scope, chat_id)
        if existed:
            need(self.read(scope, chat_id, locator) == payload,
                 'An existing conversation revision could not be verified.')
        if tier == 'short_term':
            self.cache.put((namespace(scope), chat_id, revision, digest), raw)
        return locator

    def read(self, scope, chat_id, locator):
        try:
            path = self._path(scope, chat_id, locator)
            key = (namespace(scope), chat_id, locator['version'], locator['sha256'])
            raw = self.cache.get(key) if locator['tier'] == 'short_term' else None
            if raw is None:
                # O_NOFOLLOW and the private path checks bind a read to a regular file.
                descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    info = os.fstat(descriptor)
                    need(info.st_size == locator['stored_bytes'] and stat.S_ISREG(info.st_mode))
                    stored = os.read(descriptor, MAX_STORED_BYTES + 1)
                finally:
                    os.close(descriptor)
                need(len(stored) == locator['stored_bytes'])
                if locator['encrypted']:
                    with tempfile.TemporaryDirectory(prefix='.chat-read-', dir=path.parent) as work:
                        source, target = Path(work) / 'sealed', Path(work) / 'payload'
                        source.write_bytes(stored);source.chmod(0o600)
                        crypto.decrypt_file(source, target, context=self._context(scope, chat_id, locator['version']))
                        need(target.stat().st_size <= MAX_BYTES + 131072)
                        body = target.read_bytes()
                else:
                    body = stored
                if locator['tier'] == 'short_term':
                    raw = body
                else:
                    with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
                        raw = stream.read(MAX_BYTES + 1)
                need(len(raw) == locator['bytes'] and len(raw) <= MAX_BYTES and
                     hashlib.sha256(raw).hexdigest() == locator['sha256'])
                if locator['tier'] == 'short_term':
                    self.cache.put(key, raw)
            value = json.loads(raw, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
            need(type(value) is dict and value.get('schema_version') == 'chat-content-v1' and
                 value.get('chat_id') == chat_id and type(value.get('turns')) is list)
            return deepcopy(value)
        except (OSError, EOFError, UnicodeError, ValueError, crypto.EncryptionError) as error:
            if isinstance(error, ChatStorageError):
                raise
            raise ChatStorageError('Conversation storage could not be verified.') from error

    def remove(self, scope, chat_id, locator):
        self.cache.forget_chat(scope, chat_id)
        try:
            path = self._path(scope, chat_id, locator, existing=False)
            if path.is_symlink():
                raise ChatStorageError('Refusing an untrusted conversation path.')
            path.unlink(missing_ok=True)
        except FileNotFoundError:
            return

    def sweep(self, scope, chat_id, keep=None):
        """Remove unreachable committed/orphan files under an exclusive chat lock.

        Caller must hold the DB chat lock *after* committing a pointer change.
        This recovers files written before a rolled-back DB transaction without
        deleting the authoritative file if a storage migration itself rolls back.
        """
        removed = 0
        for tier in TIERS:
            try:
                directory = self._directory(scope, chat_id, tier)
            except FileNotFoundError:
                continue
            for path in list(directory.iterdir()):
                if keep and tier == keep['tier'] and path.name == Path(keep['key']).name:
                    continue
                info = path.lstat()
                need(not path.is_symlink() and info.st_uid == os.getuid())
                if path.is_file() and KEY.fullmatch(namespace(scope) + '/' + chat_id + '/' + path.name):
                    need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
                    path.unlink();removed += 1
                elif path.is_dir() and re.fullmatch(r'\.chat-(?:read|write)-[a-zA-Z0-9_-]+', path.name):
                    shutil.rmtree(path);removed += 1
        self.cache.forget_chat(scope, chat_id)
        return removed


_configured_store = None
_configuration = None


def configured():
    global _configured_store, _configuration
    roots = (str(Path(os.getenv('TULSHE_CHAT_HOT_DIR', str(config.DATA_ROOT / 'chat-memory' / 'hot'))).absolute()),
             str(Path(os.getenv('TULSHE_CHAT_INTERMEDIATE_DIR', str(config.DATA_ROOT / 'chat-memory' / 'intermediate'))).absolute()),
             str(Path(os.getenv('TULSHE_CHAT_COLD_DIR', str(config.DATA_ROOT / 'chat-memory' / 'cold'))).absolute()))
    if _configured_store is None or _configuration != roots:
        _configured_store = ChatStore(*roots)
        _configuration = roots
    return _configured_store
