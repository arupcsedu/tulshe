"""Concurrent authorized exports/downloads can share an evicted S3 cache entry."""
from concurrent.futures import ThreadPoolExecutor
import threading
from services.api.object_store import S3Store


def test_two_cache_misses_materialize_one_canonical_object_without_shared_temp_races(tmp_path):
    payload=b'Independent immutable shared artifact.'*128;gate=threading.Barrier(2);closed=[]
    class Body:
        def iter_chunks(self,*args):
            yield payload[:len(payload)//2];gate.wait(timeout=3)
            yield payload[len(payload)//2:];gate.wait(timeout=3)
        def close(self):closed.append(True)
    class Client:
        def get_object(self,**kwargs):return {'ContentLength':len(payload),'ContentType':'text/plain','Body':Body()}
    store=object.__new__(S3Store);store.client=Client();store.bucket='qa-private-bucket'
    row={'object_key':'qa/shared-immutable-key','size_bytes':len(payload),'mime_type':'text/plain','metadata':{}}
    target=tmp_path/'canonical.txt'
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(store.materialize,row,target) for _ in range(2)]
        for future in futures:future.result(timeout=5)
    assert target.read_bytes()==payload and len(closed)==2
    assert [path for path in tmp_path.iterdir() if path.is_file()]==[target]
