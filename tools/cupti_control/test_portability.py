"""Synthetic CPU-only filesystem/archive tests; no Docker/CUDA/service calls."""
import base64,hashlib,importlib.util,io,json,os,tarfile
from pathlib import Path
import pytest

HERE=Path(__file__).resolve().parent
def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
receipt=load('public_source_evidence_reader',HERE/'receipt.py')
extract=load('public_sdk_archive_reader',HERE/'extract_sdk.py')
build=load('public_sdk_compiler_inputs',HERE/'build.py')

def test_git_0644_source_accepted_while_0644_evidence_refused(tmp_path):
 p=tmp_path/'source.py';p.write_bytes(b'# source\n');p.chmod(0o644)
 assert receipt.source_bytes(p)==b'# source\n'
 with pytest.raises(receipt.Refused):receipt.private_bytes(p)
 p.chmod(0o600);assert receipt.private_bytes(p)==b'# source\n'
@pytest.mark.parametrize('mode',[0o622,0o664,0o666,0o777])
def test_source_writable_by_others_is_refused(tmp_path,mode):
 p=tmp_path/'source.py';p.write_bytes(b'# source\n');p.chmod(mode)
 with pytest.raises(receipt.Refused):receipt.source_bytes(p)
def test_source_symlink_and_hardlink_are_refused(tmp_path):
 p=tmp_path/'source.py';p.write_bytes(b'# source\n');p.chmod(0o644)
 alias=tmp_path/'link.py';alias.symlink_to(p)
 with pytest.raises(receipt.Refused):receipt.source_bytes(alias)
 alias.unlink();os.link(p,alias)
 with pytest.raises(receipt.Refused):receipt.source_bytes(p)
def archive(entries):
 out=io.BytesIO()
 with tarfile.open(fileobj=out,mode='w')as tar:
  for name,kind in entries:
   info=tarfile.TarInfo(name);info.type=kind;data=b'file';info.size=len(data)if kind==tarfile.REGTYPE else 0
   if kind in(tarfile.SYMTYPE,tarfile.LNKTYPE):info.linkname='/outside'
   tar.addfile(info,io.BytesIO(data)if info.size else None)
 return out.getvalue()
def test_single_regular_archive_is_read_without_extracting_paths():
 assert extract.one_tar_file(archive([('RECORD',tarfile.REGTYPE)]),'RECORD')==b'file'
@pytest.mark.parametrize('entry',[('../RECORD',tarfile.REGTYPE),('/RECORD',tarfile.REGTYPE),('RECORD',tarfile.SYMTYPE),('RECORD',tarfile.LNKTYPE),('RECORD',tarfile.DIRTYPE),('RECORD',tarfile.CHRTYPE)])
def test_archive_paths_links_and_devices_refused(entry):
 with pytest.raises(ValueError):extract.one_tar_file(archive([entry]),'RECORD')
def test_extra_archive_member_refused():
 with pytest.raises(ValueError):extract.one_tar_file(archive([('RECORD',tarfile.REGTYPE),('extra',tarfile.REGTYPE)]),'RECORD')
def record(name='nvidia/file.h'):
 digest=base64.urlsafe_b64encode(hashlib.sha256(b'file').digest()).decode().rstrip('=')
 return (name+',sha256='+digest+',4\r\n').encode()
def test_exact_record_raw_and_normalized_hashes_and_count():
 raw=record();rows=extract.record_rows(raw,extract.sha(raw),extract.sha(raw.replace(b'\r\n',b'\n')),1)
 assert rows==[('nvidia/file.h',hashlib.sha256(b'file').hexdigest(),4)]
 with pytest.raises(ValueError):extract.record_rows(raw,'0'*64,extract.sha(raw),1)
 with pytest.raises(ValueError):extract.record_rows(raw,extract.sha(raw),'0'*64,1)
 with pytest.raises(ValueError):extract.record_rows(raw,extract.sha(raw),extract.sha(raw.replace(b'\r\n',b'\n')),2)
@pytest.mark.parametrize('name',['../outside','/outside','nvidia/../outside','nvidia\\file','nvidia/./file'])
def test_record_target_traversal_refused(name):
 raw=record(name)
 with pytest.raises(ValueError):extract.record_rows(raw,extract.sha(raw),extract.sha(raw.replace(b'\r\n',b'\n')),1)
def test_crt_selector_never_fetches_outside_header_subtree():
 raw=record('../../../bin/legitimate-unselected-wheel-script')+record('triton/backends/nvidia/include/crt/header.h')
 rows=extract.record_rows(raw,extract.sha(raw),extract.sha(raw.replace(b'\r\n',b'\n')),1,'triton/backends/nvidia/include/')
 assert [value[0]for value in rows]==['triton/backends/nvidia/include/crt/header.h']
def test_sdk_authentication_pins_match_compiler():
 assert extract.IMAGE==build.IMAGE and extract.PACKAGES==build.PACKAGES
def test_store_never_overwrites_shared_namespace_with_changed_bytes(tmp_path):
 tmp_path.chmod(0o700);extract.store(tmp_path,'nvidia/shared.py',b'one');extract.store(tmp_path,'nvidia/shared.py',b'one')
 with pytest.raises(ValueError):extract.store(tmp_path,'nvidia/shared.py',b'two')
 assert(tmp_path/'nvidia/shared.py').read_bytes()==b'one'
def test_running_container_refused_before_output_creation(tmp_path):
 tmp_path.chmod(0o700);ident='a'*64
 class Docker:
  def inspect(self,_):return {'Id':ident,'Image':extract.IMAGE,'State':{'Running':True}}
  def file(self,*_):pytest.fail('running source must not read archives')
 with pytest.raises(ValueError):extract.extract(Docker(),ident,tmp_path/'sdk')
 assert not(tmp_path/'sdk').exists()
def stopped_row(mounts):
 return {'Id':'a'*64,'Image':extract.IMAGE,'State':{'Running':False,'Paused':False,'Pid':0},'RestartCount':0,
  'Config':{'Env':['EXAMPLE=opaque']},'HostConfig':{'Runtime':'runc'},'Mounts':mounts}
def test_actual_mount_inspect_order_does_not_change_identity():
 mounts=[{'Destination':'/b','Source':'/source-b','RW':False,'Type':'bind'},
  {'Destination':'/a','Source':'/source-a','RW':True,'Type':'bind','extra_preserved':'value'}]
 assert extract.stopped_identity(stopped_row(mounts),'a'*64)==extract.stopped_identity(stopped_row(list(reversed(mounts))),'a'*64)
def test_actual_changed_mount_field_still_changes_identity():
 before=stopped_row([{'Destination':'/a','Source':'/source-a','RW':False}]);after=stopped_row([{'Destination':'/a','Source':'/source-a','RW':True}])
 assert extract.stopped_identity(before,'a'*64)!=extract.stopped_identity(after,'a'*64)
 after=stopped_row([{'Destination':'/a','Source':'/source-a','RW':False,'added_field':'cannot-be-dropped'}])
 assert extract.stopped_identity(before,'a'*64)!=extract.stopped_identity(after,'a'*64)
def test_duplicate_actual_mount_destination_refused():
 row=stopped_row([{'Destination':'/a','Source':'/one'},{'Destination':'/a','Source':'/two'}])
 with pytest.raises(ValueError,match='DUPLICATE_ACTUAL_MOUNT_DESTINATION_REFUSED'):extract.stopped_identity(row,'a'*64)
