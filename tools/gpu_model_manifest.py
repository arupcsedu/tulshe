#!/usr/bin/env python3
"""Validate published public snapshot metadata; plan downloads or verify local files.

No network, extraction, model loading, credential access or controller mutation.
The root publisher must first provide exact sanitized original manifest bytes.
"""
import argparse, hashlib, json, re
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from gpu_rebuild_assets import Refused, need, exact, read, canonical, file_digest, integer, HEX, SOURCE

ENTRY_KEYS = {"profile","model_id","upstream_revision","license","manifest_file","manifest_sha256","manifest_size_bytes","checkpoint_digest","model_bytes","format","fetch_origin","relative_path","target_manifest_filename"}

def safe_relative(name):
    need(type(name) is str and 0 < len(name) <= 1024, "FILE_PATH")
    path=PurePosixPath(name)
    need(name not in {".",".."} and str(path)==name and not path.is_absolute() and all(x not in {".","..",""} for x in path.parts) and "\\" not in name and not any(ord(c)<32 or ord(c)==127 for c in name), "FILE_PATH")
    return name

def plan(args):
    pins,_=read(args.pins)
    need(pins.get("schema_version")=="tulshe-public-model-pins-v1", "MODEL_PINS_SCHEMA")
    need(args.profile in pins.get("profiles",{}), "MODEL_PROFILE_NOT_APPROVED")
    pin=pins["profiles"][args.profile]
    index,index_sha=read(args.index)
    exact(index,{"schema_version","source_revision","metadata_only","weights_included","entries"},"MODEL_INDEX_KEYS")
    need(index["schema_version"]=="tulshe-public-model-metadata-release-v1" and index["metadata_only"] is True and index["weights_included"] is False,"MODEL_INDEX_SCHEMA")
    need(type(index["source_revision"]) is str and SOURCE.fullmatch(index["source_revision"]),"MODEL_INDEX_PENDING")
    need(type(index["entries"]) is list and 0<len(index["entries"])<=64,"MODEL_INDEX_LIMIT")
    seen=set();selected=None
    for entry in index["entries"]:
        exact(entry,ENTRY_KEYS,"MODEL_ENTRY_KEYS")
        need(type(entry["profile"]) is str and entry["profile"] not in seen,"MODEL_DUPLICATE_PROFILE");seen.add(entry["profile"])
        if entry["profile"]==args.profile:selected=entry
    need(selected is not None,"MODEL_METADATA_NOT_PUBLISHED")
    entry=selected
    need((entry["model_id"],entry["upstream_revision"],entry["license"])==(pin["model_id"],pin["upstream_revision"],pin["license_recorded_in_source"]),"MODEL_IDENTITY")
    need(type(entry["manifest_sha256"]) is str and HEX.fullmatch(entry["manifest_sha256"]) and integer(entry["manifest_size_bytes"],1,4*1024*1024),"MODEL_METADATA_PENDING")
    need(type(entry["checkpoint_digest"]) is str and HEX.fullmatch(entry["checkpoint_digest"]),"CHECKPOINT_PENDING")
    if pin["checkpoint_digest"] is not None:need(entry["checkpoint_digest"]==pin["checkpoint_digest"],"CHECKPOINT_IDENTITY")
    filename=safe_relative(entry["manifest_file"])
    relative=safe_relative(entry["relative_path"])
    need(entry["upstream_revision"] in Path(relative).parts,"REVISION_PATH_BINDING")
    target_manifest=entry["target_manifest_filename"]
    if args.profile.startswith("maya-"):need(target_manifest is None,"MAYA_EXACT_INVENTORY")
    else:need(target_manifest in {"snapshot-manifest.json","tulshe-snapshot.json"},"TARGET_MANIFEST_FILENAME")
    folder=canonical(args.metadata_dir);manifest_path=folder/filename
    value,raw_sha=read(manifest_path)
    need(manifest_path.stat().st_size==entry["manifest_size_bytes"] and raw_sha==entry["manifest_sha256"],"METADATA_BYTE_BINDING")
    kind=entry["format"]
    if kind=="files":
        need(value.get("model_id")==entry["model_id"] and value.get("upstream_revision")==entry["upstream_revision"] and value.get("gated") is False,"SNAPSHOT_IDENTITY")
        need(value.get("checkpoint_digest")==entry["checkpoint_digest"],"SNAPSHOT_CHECKPOINT")
        rows=value.get("files")
    elif kind in {"maya-assets:model","maya-assets:mimi","maya-assets:code"}:
        need(value.get("schema_version")=="maya-assets-v1" and value.get("approved") is True,"MAYA_METADATA_SCHEMA")
        component=value.get(kind.split(":")[1],{})
        need((component.get("id"),component.get("revision"),component.get("license"),component.get("digest"))==(entry["model_id"],entry["upstream_revision"],entry["license"],entry["checkpoint_digest"]),"MAYA_COMPONENT_IDENTITY")
        rows=component.get("files")
    else:raise Refused("UNKNOWN_MANIFEST_FORMAT")
    need(type(rows) is list and 0<len(rows)<=3000,"SNAPSHOT_FILES")
    packed=json.dumps(rows,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
    need(hashlib.sha256(packed).hexdigest()==entry["checkpoint_digest"],"ORIGINAL_RECORD_DIGEST")
    total=0;names=set();files=[]
    # Origin is explicit; do not infer a GitHub source tree to be a HF repo.
    origin=entry["fetch_origin"]
    need(origin==("https://raw.githubusercontent.com" if args.profile=="maya-code" else "https://huggingface.co"),"FETCH_ORIGIN_UNCONFIRMED")
    for row in rows:
        need(type(row) is dict and (("file" in row) ^ ("path" in row)),"FILE_RECORD_FORMAT")
        name=safe_relative(row.get("file",row.get("path")))
        need(name not in names,"DUPLICATE_FILE");names.add(name)
        size=row.get("size_bytes");checksum=row.get("sha256")
        need(integer(size,0,200_000_000_000) and type(checksum) is str and HEX.fullmatch(checksum),"FILE_RECORD")
        total+=size
        encoded_name=quote(name,safe="/")
        url=(f'{origin}/{entry["model_id"]}/{entry["upstream_revision"]}/{encoded_name}' if origin.endswith("githubusercontent.com") else f'{origin}/{entry["model_id"]}/resolve/{entry["upstream_revision"]}/{encoded_name}')
        files.append({"relative_path":name,"size_bytes":size,"sha256":checksum,"public_url":url})
    need(integer(entry["model_bytes"],1,200_000_000_000) and total==entry["model_bytes"],"MODEL_TOTAL_BYTES")
    cap=pin["maximum_download_bytes"]
    if cap is not None:need(total<=cap,"MODEL_DOWNLOAD_BUDGET")
    result={"schema_version":"tulshe-public-model-plan-v1","profile":args.profile,"metadata_index_sha256":index_sha,"manifest_sha256":raw_sha,"checkpoint_digest":entry["checkpoint_digest"],"model_bytes":total,"files":files,"network_executed":False,"controller_mutated":False,"access_reverified":False,"weights_verified":False,"verification_scope":"declared_public_file_bytes_only","target_relative_path":relative,"target_manifest_filename":target_manifest}
    if args.action=="verify":
        model_root=canonical(args.model_root)
        for row in files:
            target=model_root/row["relative_path"]
            need(canonical(target).is_relative_to(model_root),"MODEL_ROOT_ESCAPE")
            size,checksum=file_digest(target)
            need((size,checksum)==(row["size_bytes"],row["sha256"]),"MODEL_LOCAL_BYTES")
        result["weights_verified"]=True
    return result

def parser():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("action",choices=("plan","verify","download"))
    for name in ("pins","index","metadata-dir","profile"):p.add_argument("--"+name,required=True)
    p.add_argument("--model-root");p.add_argument("--cache-root");p.add_argument("--state-root");p.add_argument("--deadline-seconds",type=int,default=21600);return p

def main(argv=None):
    args=parser().parse_args(argv)
    try:
        need(args.action!="verify" or args.model_root is not None,"MODEL_ROOT_REQUIRED")
        if args.action=="download":
            from gpu_model_download import download
            result=download(args)
        else:result=plan(args)
    except (Refused,OSError) as exc:
        print(json.dumps({"passed":False,"error":str(exc) if isinstance(exc,Refused) else type(exc).__name__,"network_executed":False},sort_keys=True));return 2
    print(json.dumps(result,sort_keys=True));return 0

if __name__=="__main__":raise SystemExit(main())
