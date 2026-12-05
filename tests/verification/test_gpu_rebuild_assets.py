"""Synthetic CPU/tempFS tests; no Docker, model files, network or host GPU calls."""
import contextlib, gzip, hashlib, importlib.util, io, json, os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("gpu_rebuild_assets", ROOT / "tools/gpu_rebuild_assets.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def sha(data): return hashlib.sha256(data).hexdigest()
def put(path, value):
    data = value if type(value) is bytes else (json.dumps(value, sort_keys=True)+"\n").encode()
    path.write_bytes(data); path.chmod(0o600); return sha(data)

class Assets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name)
        self.ids = ["sha256:"+"1"*64, "sha256:"+"2"*64]
        self.extra = "sha256:"+"3"*64
        self.inv = self.root/"inventory.json"
        put(self.inv, {"schema_version":"tulshe-gpu-rebuild-inventory-v1", "platform":{"qualified_physical_indices":[0,4]}, "archive_required_image_ids":self.ids,"archive_recommended_build_dependency_ids":[self.extra]})
        self.source = self.root/"scanner.py"; put(self.source,b"# explicit synthetic test scanner only\n")
        self.data = gzip.compress(b"synthetic archive fixture; no native models\n"*8, mtime=0)
        self.archive = self.root/"archive.tar.gz"; put(self.archive,self.data)
        self.scan = self.root/"scan.json"; self.report={"schema_version":"gpu-image-archive-scan-v1","status":"PASS","passed":True,"findings":[],"unsupported":[],"errors":[],"archive_sha256":sha(self.data),"archive_size_bytes":len(self.data),"compression":"gzip","image_ids":self.ids,"scanner_source_sha256":sha(self.source.read_bytes())};put(self.scan,self.report)
        self.args=SimpleNamespace(inventory=str(self.inv),archive=str(self.archive),scan_report=str(self.scan),scanner_source=str(self.source),output_dir=str(self.root/"parts"),source_revision="a"*40,release_tag="native-test-v1",compression="gzip",include_build_dependencies=False,build_dependency=[],redistribution_reviewed=True)
    def package(self, chunks=32):
        with patch.object(m,"CHUNK",chunks):return m.pack(self.args)
    def manifest(self):return json.loads((self.root/"parts/native-images.release.json").read_text())
    def restore_args(self):return SimpleNamespace(inventory=str(self.inv),manifest=str(self.root/"parts/native-images.release.json"),parts_dir=str(self.root/"parts"),scanner_source=str(self.source),output_dir=str(self.root/"restored"))
    def test_roundtrip_multiple_parts_exact_compressed_bytes_and_no_execution(self):
        with patch.object(m,"CHUNK",32):
            result=m.pack(self.args); self.assertGreater(result["part_count"],1)
            value=m.restore(self.restore_args())
        self.assertEqual((self.root/"restored/native-images.tar.gz").read_bytes(),self.data)
        self.assertFalse(value["docker_executed"]); self.assertFalse(value["activation_performed"]); self.assertFalse(value["fresh_host_qualified"])
        self.assertEqual(value["load_argv"][:4],["docker","image","load","--input"])
        self.assertEqual(len(value["inspect_argv"]),2)
    def test_seal_existing_parts_no_duplicate_archive_copy(self):
        self.package();args=SimpleNamespace(**vars(self.args));args.parts_dir=str(self.root/"parts");args.part_count=len(self.manifest()["archive"]["parts"]);args.part_format="canonical6";args.output_dir=str(self.root/"sealed")
        with patch.object(m,"CHUNK",32):result=m.seal_parts(args)
        self.assertFalse(result["archive_copied"])
        self.assertEqual(sorted(x.name for x in (self.root/"sealed").iterdir()),["archive-scan.json","native-images.release.json"])
        self.assertEqual(json.loads((self.root/"sealed/native-images.release.json").read_text()),self.manifest())
    def test_root_four_digit_chunks_seal_restore_without_rename(self):
        self.package();base=self.manifest();args=SimpleNamespace(**vars(self.args));args.parts_dir=str(self.root/"parts");args.part_count=len(base["archive"]["parts"]);args.part_format="root4";args.output_dir=str(self.root/"sealed")
        for i,part in enumerate(base["archive"]["parts"]):(self.root/"parts"/part["name"]).rename(self.root/"parts"/f"native-images.tar.gz.part{i:04d}")
        with patch.object(m,"CHUNK",32):m.seal_parts(args)
        rargs=self.restore_args();rargs.manifest=str(self.root/"sealed/native-images.release.json")
        with patch.object(m,"CHUNK",32):m.restore(rargs)
        self.assertEqual((self.root/"restored/native-images.tar.gz").read_bytes(),self.data)
    def test_seal_rejects_extra_stale_part(self):
        self.package();args=SimpleNamespace(**vars(self.args));args.parts_dir=str(self.root/"parts");args.part_count=len(self.manifest()["archive"]["parts"]);args.part_format="canonical6";args.output_dir=str(self.root/"sealed")
        put(self.root/"parts/native-images.tar.gz.part-999999",b"foreign")
        with patch.object(m,"CHUNK",32),self.assertRaisesRegex(m.Refused,"PART_NAMESPACE"):m.seal_parts(args)
        self.assertFalse((self.root/"sealed").exists())
    def test_inconsistent_scanner_pass_rejected(self):
        for key in ("findings","unsupported","errors"):
            with self.subTest(key=key):
                put(self.scan,{**self.report,key:["synthetic finding"]})
                with self.assertRaisesRegex(m.Refused,"SCANNER_NOT_PASS"):self.package()
    def test_explicit_optional_existing_base_only(self):
        self.args.build_dependency=[self.extra];self.report["image_ids"]=sorted(self.ids+[self.extra]);put(self.scan,self.report)
        self.package();self.assertEqual(self.manifest()["image_ids"],sorted(self.ids+[self.extra]))
    def test_extra_scope_refuses_before_output(self):
        self.args.build_dependency=["sha256:"+"f"*64]
        with self.assertRaisesRegex(m.Refused,"BUILD_DEPENDENCY_SCOPE"):self.package()
        self.assertFalse((self.root/"parts").exists())
    def test_duplicate_optional_base_refuses(self):
        self.args.build_dependency=[self.extra,self.extra]
        with self.assertRaisesRegex(m.Refused,"BUILD_DEPENDENCY_SCOPE"):self.package()
    def test_scanner_mismatch_refuses_before_output(self):
        mutations={"status":"UNSUPPORTED","passed":False,"archive_sha256":"f"*64,"archive_size_bytes":len(self.data)+1,"compression":"none","image_ids":self.ids+[self.extra],"scanner_source_sha256":"0"*64,"schema_version":"other"}
        for key,value in mutations.items():
            with self.subTest(key=key):
                report={**self.report,key:value};put(self.scan,report)
                with self.assertRaises(m.Refused):self.package()
                self.assertFalse((self.root/"parts").exists())
    def test_manual_redistribution_review_required(self):
        self.args.redistribution_reviewed=False
        with self.assertRaisesRegex(m.Refused,"REDISTRIBUTION_NOT_REVIEWED"):self.package()
    def test_existing_output_never_overwritten(self):
        out=self.root/"parts";out.mkdir();put(out/"foreign",b"unchanged")
        with self.assertRaises(FileExistsError):self.package()
        self.assertEqual((out/"foreign").read_bytes(),b"unchanged")
    def test_no_fake_two_card_alias(self):
        v,_=m.read(self.inv);v["platform"]["qualified_physical_indices"]=[0,1];put(self.inv,v)
        with self.assertRaisesRegex(m.Refused,"QUALIFIED_GPU_SHAPE_ONLY"):self.package()
    def test_image_runtime_closure_required(self):
        self.package();v=self.manifest();v["image_ids"]=self.ids[:1]
        inv,ih=m.inventory(self.inv)
        with patch.object(m,"CHUNK",32),self.assertRaisesRegex(m.Refused,"IMAGE_CLOSURE"):m.validate(v,inv,ih)
    def test_manifest_tampering_closed_and_ordered(self):
        self.package();base=self.manifest();inv,ih=m.inventory(self.inv)
        def check(v):
            with patch.object(m,"CHUNK",32),self.assertRaises(m.Refused):m.validate(v,inv,ih)
        for key,value in {"release_tag":None,"source_revision":None,"inventory_sha256":"a"*64,"chunk_bytes_policy":1,"unexpected":True}.items():
            with self.subTest(key=key):check({**base,key:value})
        for key,value in {"name":"../outside","size_bytes":0,"sha256":None,"compression":"zstd"}.items():
            with self.subTest(key=key):check({**base,"archive":{**base["archive"],key:value}})
        for key,value in {"index":True,"name":"../../foreign","size_bytes":0,"sha256":"A"*64}.items():
            v=json.loads(json.dumps(base));v["archive"]["parts"][0][key]=value
            with self.subTest(key=key):check(v)
        v=json.loads(json.dumps(base));v["archive"]["parts"]=list(reversed(v["archive"]["parts"]));check(v)
    def test_changed_part_never_yields_verified_receipt(self):
        self.package();part=self.root/"parts"/self.manifest()["archive"]["parts"][0]["name"]
        put(part,b"x"*part.stat().st_size)
        with patch.object(m,"CHUNK",32),self.assertRaisesRegex(m.Refused,"PART_BYTE_SHA"):m.restore(self.restore_args())
        self.assertFalse((self.root/"restored/verified.json").exists())
    def test_missing_part_rejected(self):
        self.package();(self.root/"parts"/self.manifest()["archive"]["parts"][0]["name"]).unlink()
        with patch.object(m,"CHUNK",32),self.assertRaises(FileNotFoundError):m.restore(self.restore_args())
    def test_part_symlink_rejected_preserving_foreign(self):
        self.package();part=self.root/"parts"/self.manifest()["archive"]["parts"][0]["name"]
        original=part.read_bytes();part.unlink();foreign=self.root/"foreign";put(foreign,original);part.symlink_to(foreign)
        with patch.object(m,"CHUNK",32),self.assertRaisesRegex(m.Refused,"SYMLINK_OR_NONCANONICAL_PATH"):m.restore(self.restore_args())
        self.assertEqual(foreign.read_bytes(),original)
    def test_report_and_scanner_source_bytes_pinned(self):
        self.package();put(self.root/"parts/archive-scan.json",{**self.report,"unused":1})
        with patch.object(m,"CHUNK",32),self.assertRaisesRegex(m.Refused,"SCANNER_BYTE_BINDING"):m.restore(self.restore_args())
        put(self.root/"parts/archive-scan.json",self.report);put(self.source,b"changed implementation")
        with patch.object(m,"CHUNK",32),self.assertRaisesRegex(m.Refused,"SCANNER_BYTE_BINDING"):m.restore(self.restore_args())
    def test_inventory_bytes_pinned_not_just_decoded_fields(self):
        self.package();self.inv.write_bytes(self.inv.read_bytes()+b"\n")
        with patch.object(m,"CHUNK",32),self.assertRaisesRegex(m.Refused,"INVENTORY_BYTE_BINDING"):m.restore(self.restore_args())
    def test_pending_template_refused(self):
        template=json.loads((ROOT/"infra/gpu/rebuild/native-images.release.template.json").read_text());inv,ih=m.inventory(self.inv)
        with self.assertRaises(m.Refused):m.validate(template,inv,ih)
    def test_duplicate_json_key_rejected(self):
        put(self.scan,b'{"passed":true,"passed":false}')
        with self.assertRaisesRegex(m.Refused,"DUPLICATE_JSON_KEY"):m.read(self.scan)
    def test_hardlinked_input_rejected(self):
        os.link(self.archive,self.root/"archive-alias")
        with self.assertRaisesRegex(m.Refused,"REGULAR_SINGLE_LINK_INPUT_REQUIRED"):self.package()
    def test_input_inode_mutation_during_read_refused(self):
        with self.assertRaisesRegex(m.Refused,"INPUT_CHANGED"):
            with m.opened(self.archive):put(self.archive,b"changed")
    def test_changed_output_directory_rejected(self):
        with m.new_directory(self.root/"out") as (out,fd,guard):
            out.rename(self.root/"held");out.mkdir()
            with self.assertRaisesRegex(m.Refused,"OUTPUT_DIRECTORY_CHANGED"):guard()
            # Restore the owned directory solely so the context's final guard can run.
            out.rmdir();(self.root/"held").rename(out)
    def test_changed_output_parent_rejected(self):
        parent=self.root/"parent";parent.mkdir()
        with m.new_directory(parent/"out") as (_,fd,guard):
            parent.rename(self.root/"held");parent.mkdir()
            with self.assertRaisesRegex(m.Refused,"OUTPUT_PARENT_CHANGED"):guard()
            parent.rmdir();(self.root/"held").rename(parent)
    def test_fifo_input_is_rejected_without_waiting_for_writer(self):
        fifo=self.root/"fifo";os.mkfifo(fifo,0o600)
        with self.assertRaisesRegex(m.Refused,"REGULAR_SINGLE_LINK_INPUT_REQUIRED"):m.file_digest(fifo)
    def test_growing_input_is_bounded_before_hash_or_output(self):
        self.package();original=m.opened
        @contextlib.contextmanager
        def growing(path):
            with original(path) as (stream,st):
                class Stream:
                    first=True
                    def read(inner,n):
                        data=stream.read(n)
                        if inner.first:
                            inner.first=False
                            with Path(path).open("ab") as out:out.write(b"unexpected-growth")
                        return data
                yield Stream(),st
        with patch.object(m,"opened",growing),self.assertRaisesRegex(m.Refused,"INPUT_GREW"):m.file_digest(self.archive)
    def test_growing_part_is_bounded_before_restore_output(self):
        self.package();original=m.opened
        @contextlib.contextmanager
        def growing(path):
            with original(path) as (stream,st):
                if ".part-" not in str(path):yield stream,st;return
                class Stream:
                    first=True
                    def read(inner,n):
                        data=stream.read(n)
                        if inner.first:
                            inner.first=False
                            with Path(path).open("ab") as out:out.write(b"unexpected-growth")
                        return data
                yield Stream(),st
        with patch.object(m,"CHUNK",32),patch.object(m,"opened",growing),self.assertRaisesRegex(m.Refused,"PART_GREW"):m.restore(self.restore_args())
        self.assertFalse((self.root/"restored/verified.json").exists())
    def test_private_new_outputs(self):
        self.package()
        self.assertEqual((self.root/"parts").stat().st_mode&0o777,0o700)
        for child in (self.root/"parts").iterdir():self.assertEqual(child.stat().st_mode&0o777,0o600)
    def test_main_has_no_docker_network_or_subprocess_dispatch(self):
        text=(ROOT/"tools/gpu_rebuild_assets.py").read_text()
        for forbidden in ("import subprocess", "import socket", "urllib", "os.system", "torch", "pynvml"):
            self.assertNotIn(forbidden,text)
    def test_documented_cli_parses_explicit_root_paths(self):
        a=m.parser().parse_args(["pack","--inventory",str(self.inv),"--archive",str(self.archive),"--scan-report",str(self.scan),"--scanner-source",str(self.source),"--source-revision","a"*40,"--release-tag","v1","--output-dir",str(self.root/"out"),"--redistribution-reviewed"])
        self.assertEqual(a.action,"pack");self.assertEqual(a.archive,str(self.archive))

if __name__=="__main__":unittest.main()
