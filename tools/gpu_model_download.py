"""Anonymous pinned public downloads; all mutable state stays outside asset roots.

No model imports, Docker, GPU, controller writes, ambient credentials, cookie
jar or environment proxies. HTTP is exercised only by an operator's explicit
`download` command; tests inject a fake opener.
"""
import fcntl, hashlib, json, os, re, secrets, ssl, stat, time
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler
from gpu_rebuild_assets import Refused, need, canonical, opened, read, file_digest, encoded, write_new, integer
from gpu_model_manifest import plan, safe_relative

BLOCK = 2 * 1024 * 1024

class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_url(newurl)
        nxt = super().redirect_request(req, fp, code, msg, headers, newurl)
        if nxt:
            for header in ("Authorization", "Proxy-Authorization", "Cookie"):nxt.remove_header(header)
        return nxt

def public_url(url):
    try:
        u=urlsplit(url);port=u.port;host=(u.hostname or "").lower()
    except ValueError:raise Refused("PUBLIC_DOWNLOAD_ORIGIN")
    allowed=(host in {"huggingface.co","raw.githubusercontent.com","api.github.com"} or host.endswith(".huggingface.co") or host.endswith(".hf.co") or host.endswith(".xethub.hf.co"))
    need(u.scheme=="https" and allowed and u.username is None and u.password is None and port in {None,443} and not u.fragment,"PUBLIC_DOWNLOAD_ORIGIN")

def make_opener():
    return build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context()),PublicRedirect())

def remaining(deadline):
    left=deadline-time.monotonic()
    need(left>0,"DOWNLOAD_DEADLINE")
    return min(left,60.0)

def read_chunk(response,limit,deadline):
    # HTTPResponse.read(n) may internally wait for n bytes despite a trickle.
    # read1 performs at most one underlying receive; reset its socket timeout to
    # the remaining operation budget and check the deadline after every receive.
    timeout=remaining(deadline)
    need(callable(getattr(response,"read1",None)),"BOUNDED_HTTP_TRANSPORT_REQUIRED")
    fp=getattr(response,"fp",None)
    if fp is None:return b""
    sock=getattr(getattr(fp,"raw",None),"_sock",None)
    need(sock is not None and callable(getattr(sock,"settimeout",None)),"BOUNDED_HTTP_TRANSPORT_REQUIRED")
    sock.settimeout(timeout)
    data=response.read1(limit)
    remaining(deadline)
    need(type(data) is bytes and len(data)<=limit,"PUBLIC_READ_BOUND")
    return data

def fetch(opener,url,deadline):
    public_url(url)
    request=Request(url,headers={"User-Agent":"Tulshe-pinned-public-download/1.0","Accept-Encoding":"identity"})
    response=opener.open(request,timeout=remaining(deadline))
    try:remaining(deadline)
    except BaseException:response.close();raise
    return response

def bounded_json(opener,url,deadline):
    pieces=[];total=0
    with fetch(opener,url,deadline) as response:
        need(response.status==200,"PUBLIC_METADATA_HTTP_STATUS")
        while True:
            chunk=read_chunk(response,min(BLOCK,1024*1024+1-total),deadline)
            if not chunk:break
            total+=len(chunk);need(total<=1024*1024,"PUBLIC_METADATA_BYTE_LIMIT");pieces.append(chunk)
    raw=b"".join(pieces)
    need(len(raw)<=1024*1024,"PUBLIC_METADATA_BYTE_LIMIT")
    try:return json.loads(raw)
    except (UnicodeDecodeError,json.JSONDecodeError):raise Refused("PUBLIC_METADATA_JSON")

def public_access(opener,pin,deadline):
    repo=pin["model_id"];revision=pin["upstream_revision"]
    if pin["fetch_origin"]=="https://huggingface.co":
        value=bounded_json(opener,f"https://huggingface.co/api/models/{repo}/revision/{revision}",deadline)
        need(type(value) is dict and value.get("sha")==revision and value.get("private") is False and value.get("gated") is False,"PUBLIC_MODEL_ACCESS_CHANGED")
        card=value.get("cardData");need(type(card) is dict,"PUBLIC_MODEL_LICENSE_CHANGED");license_=card.get("license")
        need(type(license_) is str and license_.lower()==pin["license"].lower(),"PUBLIC_MODEL_LICENSE_CHANGED")
    else:
        value=bounded_json(opener,f"https://api.github.com/repos/{repo}/git/commits/{revision}",deadline)
        need(type(value) is dict and value.get("sha")==revision,"PUBLIC_GITHUB_COMMIT_CHANGED")
        # Exact pinned LICENSE bytes are downloaded with the approved source list.

def root_guard(path,fd):
    st=os.fstat(fd);current=path.lstat()
    need(path==path.resolve() and stat.S_ISDIR(current.st_mode) and (st.st_dev,st.st_ino)==(current.st_dev,current.st_ino) and current.st_uid==os.getuid() and not current.st_mode&0o022,"DOWNLOAD_ROOT_CHANGED")

def directory(path):
    p=canonical(path);st=p.stat()
    need(stat.S_ISDIR(st.st_mode) and st.st_uid==os.getuid() and not st.st_mode&0o022,"OWNED_DIRECTORY_REQUIRED")
    return p,os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)

def child_directory(parent_fd,name):
    need("/" not in name and name not in {".","..",""},"CHILD_DIRECTORY")
    try:os.mkdir(name,0o700,dir_fd=parent_fd)
    except FileExistsError:pass
    fd=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent_fd)
    st=os.fstat(fd)
    need(st.st_uid==os.getuid() and not st.st_mode&0o022,"OWNED_DIRECTORY_REQUIRED")
    return fd

def subdirectory(root_fd,relative):
    fd=os.dup(root_fd)
    try:
        for piece in Path(safe_relative(relative)).parts:
            nxt=child_directory(fd,piece);os.close(fd);fd=nxt
        return fd
    except BaseException:os.close(fd);raise

def owned_regular(fd,name,allow_links=False):
    source=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
    try:
        st=os.fstat(source)
        need(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and st.st_mode&0o777==0o600 and st.st_nlink in ({1,2} if allow_links else {1}),"OWNED_DOWNLOAD_FILE_REQUIRED")
        return source,st
    except BaseException:os.close(source);raise

def hash_at(fd,name,size,checksum,allow_links=False,deadline=None):
    source,st=owned_regular(fd,name,allow_links)
    try:
        h=hashlib.sha256();count=0
        while True:
            if deadline is not None:remaining(deadline)
            data=os.read(source,BLOCK)
            if deadline is not None:remaining(deadline)
            if not data:break
            count+=len(data);need(count<=size and count<=st.st_size,"DOWNLOAD_SIZE_EXCEEDED");h.update(data)
        named=os.stat(name,dir_fd=fd,follow_symlinks=False)
        need((named.st_dev,named.st_ino,named.st_size,named.st_mtime_ns,named.st_ctime_ns)==(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns),"DOWNLOAD_FILE_CHANGED")
        return count==size and h.hexdigest()==checksum,st
    finally:os.close(source)

def publish(fd,temp,name):
    # Hardlink is no-replace and stays in the same directory/filesystem.
    os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
    os.fsync(fd);os.unlink(temp,dir_fd=fd);os.fsync(fd)

def transfer(opener,model_fd,model_path,row,nonce,deadline,guard):
    relative=Path(row["relative_path"]);parent="/".join(relative.parts[:-1]);name=relative.name
    fd=subdirectory(model_fd,parent) if parent else os.dup(model_fd)
    temp=".tulshe-part-"+nonce+"-"+hashlib.sha256(row["relative_path"].encode()).hexdigest()[:24]
    size=row["size_bytes"];checksum=row["sha256"]
    outer_guard=guard
    def guard():
        outer_guard();root_guard(model_path/parent if parent else model_path,fd)
    try:
        guard()
        # Exact temp name is owned by the immutable per-model nonce intent.
        try:target=os.stat(name,dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError:target=None
        if target is not None:
            try:partial=os.stat(temp,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:partial=None
            if partial is not None:
                need((partial.st_dev,partial.st_ino)==(target.st_dev,target.st_ino) and target.st_nlink==2,"UNKNOWN_COMPLETED_PARTIAL")
                ok,_=hash_at(fd,name,size,checksum,True,deadline);need(ok,"EXISTING_DOWNLOAD_BYTES_CHANGED")
                os.unlink(temp,dir_fd=fd);os.fsync(fd)
            ok,_=hash_at(fd,name,size,checksum,deadline=deadline);need(ok,"EXISTING_DOWNLOAD_BYTES_CHANGED")
            return False
        try:partial=os.stat(temp,dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError:partial=None
        if partial is not None:
            ok,st=hash_at(fd,temp,size,checksum,deadline=deadline)
            if ok:guard();remaining(deadline);publish(fd,temp,name);return False
            # Restart an exactly owned short/failed temporary file from byte zero.
            # Never use an unverified Range prefix; never overwrite target files.
            need((partial.st_dev,partial.st_ino)==(st.st_dev,st.st_ino),"UNKNOWN_PARTIAL")
            os.unlink(temp,dir_fd=fd);os.fsync(fd)
        guard();need(time.monotonic()<deadline,"DOWNLOAD_DEADLINE")
        target_fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=fd)
        h=hashlib.sha256();count=0
        try:
            with fetch(opener,row["public_url"],deadline) as response:
                need(response.status==200,"PUBLIC_FILE_HTTP_STATUS")
                length=response.headers.get("Content-Length")
                if length is not None:need(length.isdigit() and int(length)==size,"PUBLIC_FILE_DECLARED_SIZE")
                while True:
                    need(time.monotonic()<deadline,"DOWNLOAD_DEADLINE")
                    data=read_chunk(response,BLOCK,deadline)
                    if not data:break
                    count+=len(data);need(count<=size,"DOWNLOAD_SIZE_EXCEEDED")
                    view=memoryview(data)
                    while view:
                        sent=os.write(target_fd,view);need(sent>0,"DOWNLOAD_WRITE");view=view[sent:]
                    h.update(data)
            os.fsync(target_fd)
        finally:os.close(target_fd)
        need(count==size and h.hexdigest()==checksum,"PUBLIC_FILE_SHA256")
        guard();remaining(deadline);publish(fd,temp,name);return True
    finally:os.close(fd)

def download_one(args, *, expected_index_sha=None):
    value=plan(args)
    if expected_index_sha is not None:need(value["metadata_index_sha256"]==expected_index_sha,"MODEL_BATCH_INDEX_CHANGED")
    index,index_sha=read(args.index)
    need(index_sha==value["metadata_index_sha256"],"MODEL_INDEX_CHANGED")
    pin=next(r for r in index["entries"] if r["profile"]==args.profile)
    need(args.cache_root is not None and args.state_root is not None,"CACHE_AND_STATE_ROOT_REQUIRED")
    need(integer(args.deadline_seconds,1,86400),"DOWNLOAD_DEADLINE_BOUND")
    cache=canonical(args.cache_root);state=canonical(args.state_root)
    model=cache/value["target_relative_path"]
    need(not state.is_relative_to(model) and not model.is_relative_to(state),"STATE_MUST_BE_OUTSIDE_ASSETS")
    cache,cache_fd=directory(cache)
    state_key=hashlib.sha256((args.profile+"\0"+value["manifest_sha256"]+"\0"+str(model)).encode()).hexdigest()
    operation_fd=None;model_fd=None;intent_fd=None;state_fd=None
    try:
        state,state_fd=directory(state)
        operation_fd=child_directory(state_fd,state_key)
        operation=state/state_key;root_guard(state,state_fd);root_guard(operation,operation_fd)
        # A newly owned state directory may create only an absent/empty target.
        intent_name="intent.json"
        try:intent_fd,info=owned_regular(operation_fd,intent_name)
        except FileNotFoundError:
            need(not any(operation.iterdir()),"DOWNLOAD_STATE_DIRECTORY_UNOWNED")
            if model.exists():need(model.is_dir() and model==model.resolve() and not any(model.iterdir()),"DOWNLOAD_DIRECTORY_UNOWNED")
            intent={"schema_version":"tulshe-public-download-intent-v1","profile":args.profile,"metadata_index_sha256":value["metadata_index_sha256"],"manifest_sha256":value["manifest_sha256"],"checkpoint_digest":value["checkpoint_digest"],"model_root":str(model),"nonce":secrets.token_hex(16)}
            write_new(operation_fd,intent_name,encoded(intent));os.fsync(operation_fd)
            intent_fd,info=owned_regular(operation_fd,intent_name)
        fcntl.flock(intent_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        raw=os.read(intent_fd,65537);need(len(raw)<=65536,"DOWNLOAD_INTENT_LIMIT")
        try:intent=json.loads(raw)
        except (UnicodeDecodeError,json.JSONDecodeError):raise Refused("DOWNLOAD_INTENT_JSON")
        expected={"schema_version":"tulshe-public-download-intent-v1","profile":args.profile,"metadata_index_sha256":value["metadata_index_sha256"],"manifest_sha256":value["manifest_sha256"],"checkpoint_digest":value["checkpoint_digest"],"model_root":str(model),"nonce":intent.get("nonce")}
        need(intent==expected and type(intent["nonce"]) is str and re.fullmatch('[0-9a-f]{32}',intent["nonce"]),"DOWNLOAD_INTENT_BINDING")
        model_fd=subdirectory(cache_fd,value["target_relative_path"])
        def guard():
            root_guard(cache,cache_fd);root_guard(state,state_fd);root_guard(operation,operation_fd);root_guard(model,model_fd)
        guard()
        current_root={"device":os.fstat(model_fd).st_dev,"inode":os.fstat(model_fd).st_ino,"uid":os.fstat(model_fd).st_uid,"mode":os.fstat(model_fd).st_mode&0o777}
        try:root_receipt,_=read(operation/"model-root.json")
        except FileNotFoundError:
            need(not any(model.iterdir()),"MODEL_ROOT_RECEIPT_MISSING_NONEMPTY")
            write_new(operation_fd,"model-root.json",encoded(current_root));os.fsync(operation_fd)
        else:need(root_receipt==current_root,"MODEL_ROOT_REPLACED")
        deadline=time.monotonic()+args.deadline_seconds
        opener=make_opener();remaining(deadline);public_access(opener,pin,deadline)
        fetched=0
        for row in value["files"]:
            fetched+=bool(transfer(opener,model_fd,model,row,intent["nonce"],deadline,guard))
        filename=value["target_manifest_filename"]
        if filename is not None:
            manifest_path=canonical(args.metadata_dir)/pin["manifest_file"]
            with opened(manifest_path) as (stream,_):manifest_bytes=stream.read(4*1024*1024+1)
            need(hashlib.sha256(manifest_bytes).hexdigest()==value["manifest_sha256"],"MANIFEST_CHANGED")
            try:existing,st=owned_regular(model_fd,filename)
            except FileNotFoundError:guard();write_new(model_fd,filename,manifest_bytes);os.fsync(model_fd)
            else:
                try:need(os.read(existing,len(manifest_bytes)+1)==manifest_bytes,"TARGET_MANIFEST_CHANGED")
                finally:os.close(existing)
        guard()
        expected={row["relative_path"] for row in value["files"]}
        if filename is not None:expected.add(filename)
        actual=set();visited=0
        for item in model.rglob("*"):
            remaining(deadline);visited+=1;need(visited<=6000 and not item.is_symlink(),"MODEL_INVENTORY_BOUND")
            if item.is_file():actual.add(item.relative_to(model).as_posix())
            else:need(item.is_dir(),"MODEL_INVENTORY_TYPE")
        need(actual==expected,"MODEL_INVENTORY_CHANGED")
        # No journal/lock/receipt is placed in exact Maya asset inventories.
        return {"schema_version":"tulshe-public-model-download-result-v1","profile":args.profile,"manifest_sha256":value["manifest_sha256"],"checkpoint_digest":value["checkpoint_digest"],"verified_files":len(value["files"]),"model_bytes":value["model_bytes"],"files_fetched_this_run":fetched,"anonymous_public_access_checked":True,"network_executed":True,"weights_verified":True,"controller_mutated":False,"model_loaded":False}
    finally:
        for fd in (model_fd,intent_fd,operation_fd,cache_fd,state_fd):
            if fd is not None:os.close(fd)

def download(args):
    if args.profile!="all":return download_one(args)
    from types import SimpleNamespace
    index,batch_sha=read(args.index);profiles=[x["profile"] for x in index["entries"]]
    need(0<len(profiles)<=64 and len(profiles)==len(set(profiles)),"MODEL_PROFILE_SET")
    results=[]
    for profile in profiles:
        _,current_sha=read(args.index);need(current_sha==batch_sha,"MODEL_BATCH_INDEX_CHANGED")
        scoped=SimpleNamespace(**vars(args));scoped.profile=profile;results.append(download_one(scoped,expected_index_sha=batch_sha))
    _,current_sha=read(args.index);need(current_sha==batch_sha,"MODEL_BATCH_INDEX_CHANGED")
    return {"schema_version":"tulshe-public-model-download-batch-v1","metadata_index_sha256":batch_sha,"profiles":len(results),"results":results,"controller_mutated":False,"model_loaded":False}
