#!/usr/bin/env python3
"""Offline native-image release packaging and verification. Never runs Docker/network/GPU.

The inventory and release manifest are integrity records. The operator must obtain
both from an independently trusted source revision. Scanner PASS is bounded static
detection, not proof of licensing, complete privacy, hardware or runtime quality.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, stat
from contextlib import contextmanager
from pathlib import Path

SCHEMA = "tulshe-native-image-release-v1"
CHUNK = 1_800_000_000
MAX_TOTAL = 2 * 1024 ** 4
MAX_JSON = 4 * 1024 ** 2
HEX = re.compile(r"[0-9a-f]{64}\Z")
IMAGE = re.compile(r"sha256:[0-9a-f]{64}\Z")
SOURCE = re.compile(r"[0-9a-f]{40}\Z")
SAFE_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")

class Refused(ValueError): pass

def need(ok, code):
    if not ok: raise Refused(code)

def exact(value, keys, code):
    need(type(value) is dict and set(value) == set(keys), code)

def integer(value, lower, upper):
    return type(value) is int and lower <= value <= upper

def digest(data): return hashlib.sha256(data).hexdigest()
def encoded(value): return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()

def canonical(path):
    p = Path(path).absolute()
    need(p == p.resolve(), "SYMLINK_OR_NONCANONICAL_PATH")
    return p

def identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

@contextmanager
def opened(path):
    p = canonical(path)
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        before = os.fstat(fd)
        need(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "REGULAR_SINGLE_LINK_INPUT_REQUIRED")
        need(not before.st_mode & 0o022, "WRITABLE_INPUT")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream, before
        after = os.fstat(fd)
        need(identity(before) == identity(after) == identity(p.lstat()), "INPUT_CHANGED")
    finally: os.close(fd)

def read(path):
    with opened(path) as (stream, st):
        need(st.st_size <= MAX_JSON, "JSON_SIZE_LIMIT")
        raw = stream.read(MAX_JSON + 1)
    need(len(raw) <= MAX_JSON, "JSON_SIZE_LIMIT")
    def pairs(rows):
        value = {}
        for k, v in rows:
            need(k not in value, "DUPLICATE_JSON_KEY")
            value[k] = v
        return value
    try: value = json.loads(raw, object_pairs_hook=pairs)
    except (UnicodeDecodeError, json.JSONDecodeError): raise Refused("INVALID_JSON")
    return value, digest(raw)

def inventory(path):
    value, sha = read(path)
    need(value.get("schema_version") == "tulshe-gpu-rebuild-inventory-v1", "INVENTORY_SCHEMA")
    need(value.get("platform", {}).get("qualified_physical_indices") == [0, 4], "QUALIFIED_GPU_SHAPE_ONLY")
    required = value.get("archive_required_image_ids")
    extra = value.get("archive_recommended_build_dependency_ids")
    need(type(required) is list and type(extra) is list, "INVENTORY_IMAGES")
    for ids in (required, extra):
        need(ids == sorted(set(ids)) and ids and all(type(x) is str and IMAGE.fullmatch(x) for x in ids), "INVENTORY_IMAGES")
    need(not set(required) & set(extra), "INVENTORY_DUPLICATE_ROLE")
    return value, sha

def scanner(value, archive_sha, size, compression, image_ids, source_sha):
    need(type(value) is dict and value.get("schema_version") == "gpu-image-archive-scan-v1", "SCANNER_SCHEMA")
    need(value.get("status") == "PASS" and value.get("passed") is True and all(value.get(key) == [] for key in ("findings", "unsupported", "errors")), "SCANNER_NOT_PASS")
    need(value.get("archive_sha256") == archive_sha and value.get("archive_size_bytes") == size, "SCANNER_ARCHIVE_BINDING")
    need(value.get("compression") == compression, "SCANNER_COMPRESSION_BINDING")
    need(value.get("image_ids") == image_ids, "SCANNER_IMAGE_BINDING")
    need(value.get("scanner_source_sha256") == source_sha, "SCANNER_SOURCE_BINDING")

def validate(value, inv, inventory_sha):
    exact(value, {"schema_version", "release_tag", "source_revision", "inventory_sha256", "archive", "image_ids", "scanner", "redistribution", "chunk_bytes_policy"}, "RELEASE_KEYS")
    need(value["schema_version"] == SCHEMA, "RELEASE_SCHEMA")
    need(type(value["release_tag"]) is str and SAFE_TAG.fullmatch(value["release_tag"]), "RELEASE_TAG_PENDING")
    need(type(value["source_revision"]) is str and SOURCE.fullmatch(value["source_revision"]), "SOURCE_REVISION_PENDING")
    need(value["inventory_sha256"] == inventory_sha, "INVENTORY_BYTE_BINDING")
    need(value["chunk_bytes_policy"] == CHUNK, "CHUNK_POLICY")
    ids = value["image_ids"]
    required, optional = set(inv["archive_required_image_ids"]), set(inv["archive_recommended_build_dependency_ids"])
    need(type(ids) is list and ids == sorted(set(ids)) and required <= set(ids) <= required | optional, "IMAGE_CLOSURE")
    exact(value["redistribution"], {"reviewed", "credential_scan_passed", "weights_included"}, "REDISTRIBUTION_KEYS")
    need(value["redistribution"] == {"reviewed": True, "credential_scan_passed": True, "weights_included": False}, "REDISTRIBUTION_NOT_REVIEWED")
    archive = value["archive"]
    exact(archive, {"name", "compression", "size_bytes", "sha256", "parts"}, "ARCHIVE_KEYS")
    need(archive["compression"] in {"gzip", "none"}, "ARCHIVE_COMPRESSION")
    need(archive["name"] == ("native-images.tar.gz" if archive["compression"] == "gzip" else "native-images.tar"), "ARCHIVE_NAME")
    need(integer(archive["size_bytes"], 1, MAX_TOTAL), "ARCHIVE_SIZE")
    need(type(archive["sha256"]) is str and HEX.fullmatch(archive["sha256"]), "ARCHIVE_SHA_PENDING")
    parts = archive["parts"]
    need(type(parts) is list and 1 <= len(parts) <= (MAX_TOTAL + CHUNK - 1) // CHUNK, "PARTS_PENDING")
    total = 0
    root4 = parts[0].get("name") == archive["name"] + ".part0000" if type(parts[0]) is dict else False
    for i, part in enumerate(parts):
        exact(part, {"index", "name", "size_bytes", "sha256"}, "PART_KEYS")
        need(type(part["index"]) is int and part["index"] == i, "PART_ORDER")
        need(part["name"] == (f'{archive["name"]}.part{i:04d}' if root4 else f'{archive["name"]}.part-{i:06d}'), "PART_NAME")
        need(integer(part["size_bytes"], 1, CHUNK), "PART_SIZE")
        need(i == len(parts)-1 or part["size_bytes"] == CHUNK, "PART_BOUNDARY")
        need(type(part["sha256"]) is str and HEX.fullmatch(part["sha256"]), "PART_SHA")
        total += part["size_bytes"]
    need(total == archive["size_bytes"], "PART_TOTAL")
    scan = value["scanner"]
    exact(scan, {"report_file", "report_sha256", "source_sha256"}, "SCANNER_KEYS")
    need(scan["report_file"] == "archive-scan.json", "SCANNER_FILENAME")
    need(all(type(scan[x]) is str and HEX.fullmatch(scan[x]) for x in ("report_sha256", "source_sha256")), "SCANNER_PENDING")
    return value

@contextmanager
def new_directory(path):
    p = Path(path).absolute()
    parent = canonical(p.parent)
    p = parent / p.name
    need(p.name not in {"", ".", ".."}, "OUTPUT_DIRECTORY")
    parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.mkdir(p.name, mode=0o700, dir_fd=parent_fd)
        fd = os.open(p.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
        try:
            before = os.fstat(fd)
            parent_identity = os.fstat(parent_fd)
            def check():
                current_parent = parent.stat()
                need((current_parent.st_dev, current_parent.st_ino) == (parent_identity.st_dev, parent_identity.st_ino), "OUTPUT_PARENT_CHANGED")
                named = os.stat(p.name, dir_fd=parent_fd, follow_symlinks=False)
                need((named.st_dev, named.st_ino) == (before.st_dev, before.st_ino) and stat.S_ISDIR(named.st_mode), "OUTPUT_DIRECTORY_CHANGED")
                need(parent == parent.resolve(), "OUTPUT_PARENT_CHANGED")
            check()
            yield p, fd, check
            check(); os.fsync(fd); os.fsync(parent_fd)
        finally: os.close(fd)
    finally: os.close(parent_fd)

def write_new(fd, name, data):
    need("/" not in name and name not in {"", ".", ".."}, "OUTPUT_FILENAME")
    target = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
    try:
        with os.fdopen(target, "wb", closefd=False) as stream:
            stream.write(data); stream.flush(); os.fsync(target)
    finally: os.close(target)

def pack(args):
    need(type(args.source_revision) is str and SOURCE.fullmatch(args.source_revision), "SOURCE_REVISION_PENDING")
    need(type(args.release_tag) is str and SAFE_TAG.fullmatch(args.release_tag), "RELEASE_TAG_PENDING")
    inv, inv_sha = inventory(args.inventory)
    scan, scan_sha = read(args.scan_report)
    _, scanner_sha = file_digest(args.scanner_source)
    selected = inv["archive_recommended_build_dependency_ids"] if args.include_build_dependencies else (args.build_dependency or [])
    need(set(selected) <= set(inv["archive_recommended_build_dependency_ids"]) and len(selected) == len(set(selected)), "BUILD_DEPENDENCY_SCOPE")
    ids = sorted(inv["archive_required_image_ids"] + selected)
    need(args.redistribution_reviewed, "REDISTRIBUTION_NOT_REVIEWED")
    size, whole = file_digest(args.archive)
    need(1 <= size <= MAX_TOTAL, "ARCHIVE_SIZE")
    scanner(scan, whole, size, args.compression, ids, scanner_sha)
    name = "native-images.tar.gz" if args.compression == "gzip" else "native-images.tar"
    value = {"schema_version": SCHEMA, "release_tag": args.release_tag, "source_revision": args.source_revision,
             "inventory_sha256": inv_sha, "archive": {"name": name, "compression": args.compression, "size_bytes": size, "sha256": whole, "parts": []},
             "image_ids": ids, "scanner": {"report_file": "archive-scan.json", "report_sha256": scan_sha, "source_sha256": scanner_sha},
             "redistribution": {"reviewed": True, "credential_scan_passed": True, "weights_included": False}, "chunk_bytes_policy": CHUNK}
    with new_directory(args.output_dir) as (out, fd, guard):
        actual = hashlib.sha256(); count = 0
        with opened(args.archive) as (stream, _):
            remaining = size
            while remaining:
                index = len(value["archive"]["parts"]); filename = f"{name}.part-{index:06d}"
                guard()
                target = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
                part_sha = hashlib.sha256(); part_size = min(CHUNK, remaining); left = part_size
                try:
                    with os.fdopen(target, "wb", closefd=False) as part:
                        while left:
                            chunk = stream.read(min(left, 4 * 1024 * 1024))
                            need(bool(chunk), "ARCHIVE_CHANGED")
                            part.write(chunk); actual.update(chunk); part_sha.update(chunk)
                            left -= len(chunk); remaining -= len(chunk); count += len(chunk)
                        part.flush(); os.fsync(target)
                finally: os.close(target)
                value["archive"]["parts"].append({"index": index, "name": filename, "size_bytes": part_size, "sha256": part_sha.hexdigest()})
            need(stream.read(1) == b"", "ARCHIVE_CHANGED")
        need((count, actual.hexdigest()) == (size, whole), "ARCHIVE_CHANGED")
        validate(value, inv, inv_sha)
        # Preserve exact reviewed report bytes, not reserialized metadata.
        with opened(args.scan_report) as (stream, _): scan_bytes = stream.read(MAX_JSON + 1)
        need(digest(scan_bytes) == scan_sha, "SCANNER_REPORT_CHANGED")
        guard(); write_new(fd, "archive-scan.json", scan_bytes)
        guard(); write_new(fd, "native-images.release.json", encoded(value))
    return {"schema_version": "tulshe-image-pack-result-v1", "archive_sha256": whole, "image_count": len(ids), "part_count": len(value["archive"]["parts"]), "manifest": str(out / "native-images.release.json"), "docker_executed": False}

def file_digest(path):
    sha = hashlib.sha256(); count = 0
    with opened(path) as (stream, st):
        need(st.st_size <= MAX_TOTAL, "FILE_SIZE_LIMIT")
        while True:
            data = stream.read(4 * 1024 * 1024)
            if not data: break
            count += len(data); need(count <= st.st_size, "INPUT_GREW"); sha.update(data)
        need(count == st.st_size, "INPUT_SIZE_CHANGED")
    return count, sha.hexdigest()

def seal_parts(args):
    """Index existing canonical chunks without copying a multi-GB archive."""
    need(type(args.source_revision) is str and SOURCE.fullmatch(args.source_revision), "SOURCE_REVISION_PENDING")
    need(type(args.release_tag) is str and SAFE_TAG.fullmatch(args.release_tag), "RELEASE_TAG_PENDING")
    inv, inv_sha = inventory(args.inventory)
    scan, scan_sha = read(args.scan_report)
    _, scanner_sha = file_digest(args.scanner_source)
    selected = inv["archive_recommended_build_dependency_ids"] if args.include_build_dependencies else (args.build_dependency or [])
    need(set(selected) <= set(inv["archive_recommended_build_dependency_ids"]) and len(selected) == len(set(selected)), "BUILD_DEPENDENCY_SCOPE")
    ids = sorted(inv["archive_required_image_ids"] + selected)
    need(args.redistribution_reviewed, "REDISTRIBUTION_NOT_REVIEWED")
    need(integer(args.part_count, 1, (MAX_TOTAL + CHUNK - 1) // CHUNK), "PART_COUNT")
    folder = canonical(args.parts_dir)
    name = "native-images.tar.gz" if args.compression == "gzip" else "native-images.tar"
    part_name = (lambda i: f"{name}.part{i:04d}") if args.part_format == "root4" else (lambda i: f"{name}.part-{i:06d}")
    expected_names = {part_name(i) for i in range(args.part_count)}
    # Refuse stale/extra chunks, while permitting unrelated release assets.
    need({x.name for x in folder.iterdir() if x.name.startswith(name + ".part")} == expected_names, "PART_NAMESPACE")
    parts = []; actual = hashlib.sha256(); total = 0
    for i in range(args.part_count):
        filename = part_name(i)
        with opened(folder / filename) as (stream, st):
            need(integer(st.st_size, 1, CHUNK) and (i == args.part_count-1 or st.st_size == CHUNK), "PART_BOUNDARY")
            part_sha = hashlib.sha256(); size = 0
            while True:
                chunk = stream.read(4 * 1024 * 1024)
                if not chunk: break
                size += len(chunk); total += len(chunk); need(size <= st.st_size and total <= MAX_TOTAL, "PART_GREW"); part_sha.update(chunk); actual.update(chunk)
            need(size == st.st_size, "PART_BYTE_SIZE")
        parts.append({"index": i, "name": filename, "size_bytes": size, "sha256": part_sha.hexdigest()})
    need(total <= MAX_TOTAL, "ARCHIVE_SIZE")
    scanner(scan, actual.hexdigest(), total, args.compression, ids, scanner_sha)
    value = {"schema_version": SCHEMA, "release_tag": args.release_tag, "source_revision": args.source_revision,
             "inventory_sha256": inv_sha, "archive": {"name": name, "compression": args.compression, "size_bytes": total, "sha256": actual.hexdigest(), "parts": parts},
             "image_ids": ids, "scanner": {"report_file": "archive-scan.json", "report_sha256": scan_sha, "source_sha256": scanner_sha},
             "redistribution": {"reviewed": True, "credential_scan_passed": True, "weights_included": False}, "chunk_bytes_policy": CHUNK}
    validate(value, inv, inv_sha)
    with opened(args.scan_report) as (stream, _): scan_bytes = stream.read(MAX_JSON + 1)
    need(digest(scan_bytes) == scan_sha, "SCANNER_REPORT_CHANGED")
    with new_directory(args.output_dir) as (out, fd, guard):
        guard(); write_new(fd, "archive-scan.json", scan_bytes)
        guard(); write_new(fd, "native-images.release.json", encoded(value))
    return {"schema_version": "tulshe-image-pack-result-v1", "archive_sha256": actual.hexdigest(), "image_count": len(ids), "part_count": len(parts), "manifest": str(out / "native-images.release.json"), "docker_executed": False, "archive_copied": False}

def restore(args):
    inv, inv_sha = inventory(args.inventory)
    value, manifest_sha = read(args.manifest)
    validate(value, inv, inv_sha)
    folder = canonical(args.parts_dir)
    scan, scan_sha = read(folder / value["scanner"]["report_file"])
    _, scanner_sha = file_digest(args.scanner_source)
    need(scan_sha == value["scanner"]["report_sha256"] and scanner_sha == value["scanner"]["source_sha256"], "SCANNER_BYTE_BINDING")
    archive = value["archive"]
    scanner(scan, archive["sha256"], archive["size_bytes"], archive["compression"], value["image_ids"], scanner_sha)
    with new_directory(args.output_dir) as (out, fd, guard):
        target = os.open(archive["name"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
        sha = hashlib.sha256(); total = 0
        try:
            with os.fdopen(target, "wb", closefd=False) as output:
                for part in archive["parts"]:
                    local = hashlib.sha256(); count = 0
                    with opened(folder / part["name"]) as (stream, st):
                        need(st.st_size == part["size_bytes"], "PART_BYTE_SIZE")
                        while True:
                            chunk = stream.read(4 * 1024 * 1024)
                            if not chunk: break
                            count += len(chunk); total += len(chunk); need(count <= part["size_bytes"] and total <= archive["size_bytes"], "PART_GREW"); local.update(chunk); sha.update(chunk); output.write(chunk)
                    need(count == part["size_bytes"] and local.hexdigest() == part["sha256"], "PART_BYTE_SHA")
                    guard()
                output.flush(); os.fsync(target)
        finally: os.close(target)
        need(total == archive["size_bytes"] and sha.hexdigest() == archive["sha256"], "ARCHIVE_BYTE_BINDING")
        result = {"schema_version": "tulshe-image-restore-verification-v1", "passed": True, "manifest_sha256": manifest_sha, "archive_sha256": sha.hexdigest(),
                  "archive_size_bytes": total, "scanner_report_sha256": scan_sha, "image_ids": value["image_ids"], "docker_executed": False,
                  "load_argv": ["docker", "image", "load", "--input", str(out / archive["name"])],
                  "inspect_argv": [["docker", "image", "inspect", "--format", "{{.Id}}", image] for image in value["image_ids"]],
                  "activation_performed": False, "fresh_host_qualified": False}
        guard(); write_new(fd, "verified.json", encoded(result))
    return result

def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    a = sub.add_parser("pack", help="split an already scanned archive; no Docker/network calls")
    for key in ("inventory", "archive", "scan-report", "scanner-source", "output-dir", "source-revision", "release-tag"): a.add_argument("--" + key, required=True)
    a.add_argument("--compression", choices=("gzip", "none"), default="gzip")
    a.add_argument("--include-build-dependencies", action="store_true")
    a.add_argument("--build-dependency", action="append", help="repeat only actual archived optional config IDs")
    a.add_argument("--redistribution-reviewed", action="store_true", help="operator records separate license/privacy review; scanner alone cannot grant this")
    a = sub.add_parser("seal-parts", help="hash existing canonical chunks; write only manifest/scan report")
    for key in ("inventory", "parts-dir", "scan-report", "scanner-source", "output-dir", "source-revision", "release-tag"): a.add_argument("--" + key, required=True)
    a.add_argument("--part-count", type=int, required=True)
    a.add_argument("--part-format", choices=("canonical6", "root4"), default="canonical6")
    a.add_argument("--compression", choices=("gzip", "none"), default="gzip")
    a.add_argument("--include-build-dependencies", action="store_true")
    a.add_argument("--build-dependency", action="append")
    a.add_argument("--redistribution-reviewed", action="store_true")
    b = sub.add_parser("restore", help="verify and reassemble to a new directory; print load argv only")
    for key in ("inventory", "manifest", "parts-dir", "scanner-source", "output-dir"): b.add_argument("--" + key, required=True)
    return p

def main(argv=None):
    args = parser().parse_args(argv)
    try: result = {"pack": pack, "seal-parts": seal_parts, "restore": restore}[args.action](args)
    except (Refused, OSError) as exc:
        # Never print payloads, archive member names or credentials.
        print(json.dumps({"passed": False, "error": str(exc) if isinstance(exc, Refused) else type(exc).__name__, "docker_executed": False}, sort_keys=True)); return 2
    print(json.dumps(result, sort_keys=True)); return 0

if __name__ == "__main__": raise SystemExit(main())
