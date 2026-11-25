#!/usr/bin/env python3
"""Compile/run the same corpus in real TS, Kotlin/JVM and Linux Swift lanes.

No model calls, Apple SDK assertions, remote toolchain downloads or production
database writes. Logs/output stay ignored under .data; the small evidence JSON
records exact input/toolchain hashes and the comparison scope.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import jsonschema

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/".data/contract-checks"
SWIFT_IMAGE="swift@sha256:9096456b6dd5f3dcb1f64152601de3d96f40e48ac98354fefa9ffa9abf2dd6bf"


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def command(name,args,*,cwd=ROOT,env=None,timeout=300):
    started=time.monotonic()
    result=subprocess.run(args,cwd=cwd,env=env,capture_output=True,text=True,timeout=timeout)
    (WORK/f"{name}.log").write_text(result.stdout+result.stderr)
    if result.returncode:
        raise RuntimeError(f"{name} exit {result.returncode}:\n"+(result.stdout+result.stderr)[-7000:])
    return {"command":args,"cwd":str(cwd.relative_to(ROOT) or "."),"exit_code":result.returncode,"seconds":round(time.monotonic()-started,3)}


def lane(language):
    env=dict(os.environ,TULSHE_CONTRACT_OUTPUT=str(WORK/f"{language}.json"),TULSHE_CONTRACT_LEGACY_OUTPUT=str(WORK/f"legacy-{language}.json"))
    commands=[]
    if language=="typescript":
        node=ROOT/".tools/node-v22.23.5-linux-x64/bin"
        env["PATH"]=str(node)+os.pathsep+env["PATH"]
        commands.append(command("typescript-compile",[str(node/"node"),"apps/web/node_modules/typescript/bin/tsc","--noEmit","--strict","--target","ES2022","--module","ESNext","--moduleResolution","Bundler","--skipLibCheck","--resolveJsonModule","contracts/checks/node-test-types.d.ts","apps/web/tests/contracts.test.ts"],env=env))
        commands.append(command("typescript",[str(node/"npm"),"test","--","tests/contracts.test.ts"],cwd=ROOT/"apps/web",env=env,timeout=120))
        version=subprocess.check_output([str(node/"node"),"--version"],text=True).strip()
        detail={"runtime":version,"typescript":json.loads((ROOT/"apps/web/node_modules/typescript/package.json").read_text())["version"],"codec":"JSON.parse/stringify; TypeScript interfaces erase at runtime. Independent schema validation below enforces required fields and primitive types."}
    elif language=="kotlin":
        app=ROOT/"apps/android"
        env["JAVA_HOME"]=str(app/".tools/jdk-17.0.21+9")
        env["ANDROID_HOME"]=str(app/".tools/android-sdk")
        commands.append(command("kotlin",["./gradlew","--offline","--no-daemon",":app:testDebugUnitTest","--tests","com.tulshe.app.ContractVectorsTest","--rerun-tasks"],cwd=app,env=env,timeout=420))
        runtime=subprocess.check_output([str(Path(env["JAVA_HOME"])/"bin/java"),"-version"],stderr=subprocess.STDOUT,text=True).splitlines()[0]
        detail={"runtime":runtime,"compiler":"Kotlin 2.1.20 serialization plugin","codec":"kotlinx.serialization 1.8.1 Json(ignoreUnknownKeys=true)","android_device_execution":False}
    else:
        source=(ROOT/"apps/ios/Sources/Tulshe/API.swift").read_text()
        fragment=re.search(r"^struct DraftIdentity \{.*?^\}",source,re.M|re.S)
        assert fragment,"Review Foundation helper extraction after app refactor"
        fragment_path=WORK/"DraftIdentity.swift"
        fragment_path.write_text("import Foundation\n"+fragment.group()+"\n")
        script="swift --version; swiftc sdk/swift/TulsheModels.swift .data/contract-checks/DraftIdentity.swift contracts/checks/swift/ContractVectors.swift -o /work/current && /work/current contracts/fixtures /work/swift.json && swiftc contracts/checks/legacy/swift/TulsheModels.swift contracts/checks/legacy/swift/ContractVectors.swift -o /work/previous && /work/previous contracts/fixtures /work/legacy-swift.json && swiftc sdk/swift/TulsheModels.swift apps/ios/Sources/Tulshe/CreateRules.swift apps/ios/Sources/Tulshe/EditorRules.swift apps/ios/Sources/Tulshe/AccountModels.swift apps/ios/Checks/AutoRoutingSmoke.swift -o /work/existing && /work/existing contracts/fixtures"
        commands.append(command("swift",["docker","run","--rm","--user",f"{os.getuid()}:{os.getgid()}","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges","--tmpfs","/tmp:rw,size=768m","-e","CLANG_MODULE_CACHE_PATH=/tmp/clang","-e","SWIFT_MODULECACHE_PATH=/tmp/swift","-v",str(ROOT)+":/project:ro","-v",str(WORK)+":/work:rw","-w","/project",SWIFT_IMAGE,"sh","-ec",script],timeout=300))
        detail={"runtime_image":SWIFT_IMAGE,"compiler":(WORK/"swift.log").read_text().splitlines()[0],"codec":"Foundation JSONDecoder/JSONEncoder","unmodified_app_helper_sha256":hashlib.sha256(fragment.group().encode()).hexdigest(),"existing_app_initializer_checks":20,"apple_sdk_execution":False}
    return language,{"commands":commands,**detail}


def projection(value,schema,schemas,*,legacy=False):
    if "$ref" in schema: return projection(value,schemas[schema["$ref"].split("/")[-1]],schemas,legacy=legacy)
    if "anyOf" in schema:
        if value is None: return None
        return projection(value,next(s for s in schema["anyOf"] if s.get("type")!="null"),schemas,legacy=legacy)
    if schema.get("type")=="array": return [projection(v,schema["items"],schemas,legacy=legacy) for v in value]
    # An open JSON object carrier owns every key, including custom registered
    # fields. Projecting its empty declared-property set would hide codec loss.
    if schema.get("type")=="object" and schema.get("properties")=={} and schema.get("additionalProperties") is True:
        return value
    if schema.get("type")=="object" and "properties" in schema:
        result={}
        for key,child in schema["properties"].items():
            if key not in value:
                # Old Swift only: semantic decoder projection for its known
                # required-nullable encoder omission, recorded in manifest.
                if legacy and key in schema.get("required",[]) and any(s.get("type")=="null" for s in child.get("anyOf",[])):
                    result[key]=None
                continue
            if value[key] is None and key not in schema.get("required",[]): continue
            result[key]=projection(value[key],child,schemas,legacy=legacy)
        return result
    return value


def compare():
    vectors=json.loads((ROOT/"contracts/fixtures/contract-vectors.json").read_text())
    schemas=json.loads((ROOT/"contracts/openapi.json").read_text())["components"]["schemas"]
    old=json.loads((ROOT/"contracts/checks/legacy/schemas.json").read_text())
    resolver=jsonschema.RefResolver.from_schema({"components":{"schemas":schemas}})
    validated=0
    for row in vectors["snapshots"]:
        schema={"$ref":"#/components/schemas/"+row["schema"]}
        if row.get("future_enum"):
            # The old consumer must tolerate an unknown string value; the
            # current producer's closed enum remains strict in the OpenAPI.
            schema=deepcopy(schemas[row["schema"]]);schema["properties"]["type"]={"type":"string"}
        jsonschema.Draft202012Validator(schema,resolver=resolver).validate(row["value"])
        expected=projection(row["value"],schemas[row["schema"]],schemas)
        for lang in ["typescript","kotlin","swift"]:
            actual=json.loads((WORK/f"{lang}.json").read_text())["snapshots"][row["id"]]
            jsonschema.Draft202012Validator(schema,resolver=resolver).validate(actual)
            assert projection(actual,schemas[row["schema"]],schemas)==expected,(lang,row["id"],"current projection changed")
            validated+=1
        if row["schema"] in old:
            expected_old=projection(row["value"],old[row["schema"]],old,legacy=True)
            for lang in ["typescript","kotlin","swift"]:
                actual=json.loads((WORK/f"legacy-{lang}.json").read_text())["snapshots"][row["id"]]
                assert projection(actual,old[row["schema"]],old,legacy=True)==expected_old,(lang,row["id"],"previous declared values changed")
    for row in [*vectors["invalid"],*vectors.get('schema_invalid',[])]:
        assert not jsonschema.Draft202012Validator({"$ref":"#/components/schemas/"+row["schema"]},resolver=resolver).is_valid(row["value"]),row["id"]
    for row in vectors["expiry"]:
        try: expired=datetime.fromisoformat(row["expires_at"].replace("Z","+00:00")).timestamp()*1000<=row["now_ms"]
        except ValueError: expired=True
        assert expired is row["expired"],row["id"]
    for row in vectors["price_vectors"]:
        fraction=(Fraction(row["delivered_cost_minor"])+Fraction(row["fixed_fee_minor"]))/ (Fraction(row["gross_value_per_credit_minor"])*(1-Fraction(row["channel_fee"]))*(1-Fraction(row["margin_target"])))
        assert -(-fraction.numerator//fraction.denominator)==row["expected_credits"]
    return {"current_typed_snapshots_per_language":len(vectors["snapshots"]),"current_schema_validated_roundtrips":validated,
        "previous_consumer_snapshots_per_language":sum(r["schema"] in old for r in vectors["snapshots"]),"invalid_wire_cases":len(vectors["invalid"]),
        "schema_constraint_cases":len(vectors.get('schema_invalid',[])),
        "expiry_boundaries_per_language":len(vectors["expiry"]),"event_admission_vectors_per_language":len(vectors["event_admission"]),
        "exact_rational_price_vectors":len(vectors["price_vectors"]),"comparison":"Declared-field semantic JSON equality; optional null omission allowed, required null preserved in every current SDK. Unknown additive fields ignored. Historical Swift decoder-only nullable projection is explicitly scoped."}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=ROOT/"contracts/checks/evidence/languages.json")
    args=parser.parse_args()
    WORK.mkdir(parents=True,exist_ok=True)
    for lang in ["typescript","kotlin","swift"]:
        for prefix in ["","legacy-"]:
            (WORK/f"{prefix}{lang}.json").unlink(missing_ok=True)
    # Independent languages run in parallel; no shared source is generated or
    # changed while a compiler consumes it.
    with ThreadPoolExecutor(max_workers=3) as pool: lanes=dict(pool.map(lane,["typescript","kotlin","swift"]))
    comparison=compare()
    manifest=json.loads((ROOT/"contracts/checks/legacy/manifest.json").read_text())
    for name,row in manifest["files"].items(): assert sha(ROOT/"contracts/checks/legacy"/name)==row["fixture_sha256"]
    relative=["contracts/fixtures/contract-vectors.json","contracts/openapi.json","tools/contracts.py","sdk/swift/TulsheModels.swift","sdk/kotlin/TulsheModels.kt","sdk/typescript/index.ts","apps/web/tests/contracts.test.ts","apps/web/src/state.ts","apps/android/app/src/test/java/com/tulshe/app/ContractVectorsTest.kt","apps/android/app/src/main/java/com/tulshe/app/Api.kt","apps/android/app/build.gradle.kts","apps/ios/Sources/Tulshe/API.swift","apps/ios/Sources/Tulshe/CreateRules.swift","apps/ios/Sources/Tulshe/EditorRules.swift","apps/ios/Sources/Tulshe/AccountModels.swift","apps/ios/Checks/AutoRoutingSmoke.swift"]
    paths=[ROOT/path for path in relative]+[p for p in (ROOT/"contracts/checks").rglob("*") if p.is_file() and "__pycache__" not in p.parts and "evidence" not in p.parts]
    result={"status":"passed","scope":"Real portable language codecs and app Foundation/JVM/TS rules; no macOS/SwiftUI/device/runtime-model qualification.","lanes":lanes,"comparison":comparison,"previous_consumer_source_commit":manifest["source_commit"],"input_sha256":{str(p.relative_to(ROOT)):sha(p) for p in paths}}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print("PASS: shared current and frozen F0 snapshots agree across TypeScript, Kotlin/JVM and Linux Swift; "+str(comparison))

if __name__=="__main__": main()
