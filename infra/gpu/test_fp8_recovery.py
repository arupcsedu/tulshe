"""CPU guard/failure cases for the explicitly scheduled GPU2 diagnostic."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from infra.gpu import qualify_fp8_recovery as fp8


@pytest.fixture(autouse=True)
def historical_gpu2_fixture(monkeypatch):
    # These fake Docker/engine proofs describe the preserved GPU2 diagnostic.
    # The active two-A100 rejection is exercised in test_launch_policy.py.
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'legacy-four-a100')


def plan(tmp_path):
    return {"cell": fp8.CANONICAL, "plan_id": "a" * 64, "gpu": 2, "target": "sglang", "pool_id": "gpu-research",
            "network": "tulshe-resident-research-gpu2-private", "python": "/opt/sglang/bin/python3", "python_path": "/opt/tulshe",
            "device_lock": "/shared/gpu2.lock", "cpus": 8, "memory_gib": 96, "pids_limit": 2048, "shm_gib": 4, "tmpfs_gib": 4,
            "mounts": [{"source": str(tmp_path / "old-model"), "destination": "/models", "readonly": True},
                       {"source": str(tmp_path / "old-runtime"), "destination": "/runtime", "readonly": False},
                       {"source": str(fp8.ROOT / ".data/resident-hardening/devices"), "destination": "/shared", "readonly": False},
                       {"source": str(tmp_path / "original.token"), "destination": "/run/cell.token", "readonly": True}]}


def canonical():
    return {"Id": "b" * 64, "Name": "/" + fp8.CANONICAL, "Image": fp8.IMAGE, "State": {"Running": True},
            "HostConfig": {"ReadonlyRootfs": True, "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"],
                           "DeviceRequests": [{"DeviceIDs": ["2"]}]}}


def test_candidate_uses_same_immutable_image_and_only_scoped_mounts(tmp_path):
    original = plan(tmp_path); candidate = fp8.candidate_plan(original, tmp_path / "candidate", "1" * 16)
    argv = fp8.launch_args(candidate, "1" * 16)
    assert fp8.IMAGE in argv and "device=2" in argv
    assert "--read-only" in argv and "--cap-drop" in argv and "ALL" in argv
    assert "--skip-server-warmup" in argv and "--disable-cuda-graph" in argv and "--disable-piecewise-cuda-graph" in argv
    assert "SGLANG_ENABLE_HEALTH_ENDPOINT_GENERATION=0" in argv and "SGLANG_FORCE_FP8_MARLIN=1" in argv
    mounts = {m["destination"]:m for m in candidate["mounts"]}
    assert mounts["/models"]["source"] == str(fp8.MODEL) and mounts["/models"]["readonly"]
    assert mounts["/run/cell.token"]["source"] == str(tmp_path / "candidate/candidate.token")
    assert set(mounts) == {"/models", "/runtime", "/shared", "/run/cell.token"}
    assert str(fp8.ROOT) + ":/workspace" not in " ".join(argv) and "--api-key" not in argv
    assert original["mounts"][0]["source"] == str(tmp_path / "old-model")


@pytest.mark.parametrize("change", [
    lambda row: row.update(Image="sha256:" + "0" * 64),
    lambda row: row.update(Id="c" * 64),
    lambda row: row["HostConfig"].update(ReadonlyRootfs=False),
    lambda row: row["HostConfig"].update(DeviceRequests=[{"DeviceIDs":["3"]}]),
])
def test_foreign_or_display_device_canonical_is_refused(change):
    row = canonical(); change(row)
    with pytest.raises(fp8.RecoveryError): fp8.check_canonical(row, "b" * 64)


def test_candidate_refuses_unexpected_project_mount(tmp_path):
    value = plan(tmp_path)
    value["mounts"].append({"source":str(fp8.ROOT), "destination":"/workspace", "readonly":True})
    with pytest.raises(fp8.RecoveryError): fp8.candidate_plan(value,tmp_path,"1"*16)


def test_sse_completion_requires_finished_text_and_usage_without_replay(monkeypatch):
    calls = []; original = httpx.Client
    def handle(request):
        calls.append(request)
        body = 'data: {"choices":[{"delta":{"content":"4"},"finish_reason":null}]}\n\n'
        body += 'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":20,"completion_tokens":1,"total_tokens":21}}\n\n'
        body += 'data: [DONE]\n\n'
        return httpx.Response(200, headers={"content-type":"text/event-stream"},text=body)
    monkeypatch.setattr(fp8.httpx,"Client",lambda **kwargs:original(transport=httpx.MockTransport(handle),**kwargs))
    result=fp8.one_stream("http://private.example:8000","s"*32)
    assert result["state"] == "completed" and result["output_text"] == "4" and result["usage"]["completion_tokens"]==1
    assert result["automatic_retries"] == 0 and len(calls)==1
    assert calls[0].method == "POST" and json.loads(calls[0].content)["max_tokens"] == 32


def test_failed_or_ambiguous_stream_is_never_retried(monkeypatch):
    calls=[]; original=httpx.Client
    def handle(request):calls.append(request);return httpx.Response(503)
    monkeypatch.setattr(fp8.httpx,"Client",lambda **kwargs:original(transport=httpx.MockTransport(handle),**kwargs))
    result=fp8.one_stream("http://private.example:8000","s"*32)
    assert result["state"] == "failed_or_uncertain" and result["requests_sent"] == 1
    assert result["automatic_retries"] == 0 and len(calls)==1


def test_native_stream_uses_pretokenized_envelope_and_actual_terminal_usage(monkeypatch):
    calls=[]; original=httpx.AsyncClient
    def handle(request):
        calls.append(request)
        body='data: {"text":"4","meta_info":{"prompt_tokens":3,"completion_tokens":1,"finish_reason":{"type":"stop"}}}\n\n'
        return httpx.Response(200,text=body+'data: [DONE]\n\n')
    monkeypatch.setattr(fp8.httpx,"AsyncClient",lambda **kwargs:original(transport=httpx.MockTransport(handle),**kwargs))
    result=fp8.one_native_stream("http://private.example:8000","s"*32,{"input_ids":[1,2,3],"input_tokens":3},"1"*16)
    assert result["state"]=="completed" and result["usage"]["input_tokens"]==3
    assert len(calls)==1 and calls[0].url.path=="/generate"
    body=json.loads(calls[0].content);assert body["input_ids"]==[1,2,3] and body["sampling_params"]["max_new_tokens"]==32


def test_native_stream_rejects_wrong_usage_and_never_reissues(monkeypatch):
    calls=[]; original=httpx.AsyncClient
    def handle(request):
        calls.append(request)
        return httpx.Response(200,text='data: {"text":"4","meta_info":{"prompt_tokens":999,"completion_tokens":1,"finish_reason":{"type":"stop"}}}\n\ndata: [DONE]\n\n')
    monkeypatch.setattr(fp8.httpx,"AsyncClient",lambda **kwargs:original(transport=httpx.MockTransport(handle),**kwargs))
    result=fp8.one_native_stream("http://private.example:8000","s"*32,{"input_ids":[1,2,3],"input_tokens":3},"1"*16)
    assert result["state"]=="failed_or_uncertain" and len(calls)==1


def test_fault_fence_prevents_restoration_start(monkeypatch,tmp_path):
    monkeypatch.setattr(fp8,"inspection",lambda _:canonical())
    monkeypatch.setattr(fp8,"fenced",lambda _:True)
    command=Mock();monkeypatch.setattr(fp8,"command",command)
    with pytest.raises(fp8.RecoveryError,match="FENCED"):
        fp8.restore_canonical("b"*64,"fingerprint",tmp_path/"config",b"original","s"*32,tmp_path/"gpu2.lock")
    command.assert_not_called()


def test_lost_stop_ack_uses_running_canonical_without_stopping_or_starting_it(monkeypatch,tmp_path):
    config=tmp_path/"config";config.write_bytes(b"original")
    monkeypatch.setattr(fp8,"inspection",lambda _:canonical())
    monkeypatch.setattr(fp8,"fenced",lambda _:False)
    monkeypatch.setattr(fp8.hardening,"fingerprint",lambda *_:"fingerprint")
    monkeypatch.setattr(fp8,"await_ready",lambda *_a,**_k:{"model_ids":["Qwen/Qwen3.8-27B"]})
    command=Mock();monkeypatch.setattr(fp8,"command",command)
    result=fp8.restore_canonical("b"*64,"fingerprint",config,b"original","s"*32,tmp_path/"gpu2.lock")
    assert result["model_ids"] == ["Qwen/Qwen3.8-27B"]
    command.assert_not_called()


def test_cleanup_failure_still_restores_canonical_and_controls_under_maintenance_lock(monkeypatch,tmp_path):
    monkeypatch.setattr(fp8,"ROOT",tmp_path)
    (tmp_path/".data").mkdir();(tmp_path/".data/research-runtime.json").write_bytes(b"original")
    value=plan(tmp_path); monkeypatch.setattr(fp8,"canonical_plan",lambda:value)
    original=canonical(); cid="c"*64; run_state={"active":False,"restored":False,"controls":False}
    def inspect(ident):
        if ident==cid:
            return {"Id":cid,"Image":fp8.IMAGE,"Config":{"Labels":{fp8.LABEL:run_state["run_id"]}},
                    "NetworkSettings":{"Networks":{run_state["network"]:{"IPAddress":"172.25.0.2"}}}}
        return original
    monkeypatch.setattr(fp8,"inspection",inspect)
    monkeypatch.setattr(fp8,"verify_snapshot",lambda:{"files_verified":80})
    monkeypatch.setattr(fp8,"gpu_snapshot",lambda:{"index":2})
    monkeypatch.setattr(fp8,"require_empty_gpu",lambda:None)
    monkeypatch.setattr(fp8,"fenced",lambda _:False)
    monkeypatch.setattr(fp8.hardening,"fingerprint",lambda *_:"fingerprint")
    monkeypatch.setattr(fp8.hardening,"token_bytes",lambda _:"s"*32)
    monkeypatch.setattr(fp8.hardening,"idle",lambda _:True)
    @contextmanager
    def maintenance(_):
        run_state["active"]=True
        try:yield
        finally:run_state["active"]=False
    monkeypatch.setattr(fp8.hardening,"maintenance",maintenance)
    def pause(run_id,receipt):
        run_state["run_id"]=run_id;run_state["network"]="tulshe-fp8-recovery-"+run_id
        receipt.update(old=None,operator_id="synthetic",updated_at="synthetic")
    monkeypatch.setattr(fp8,"pause_model",pause)
    monkeypatch.setattr(fp8,"command",lambda args,**kwargs:cid if "run" in args else "")
    monkeypatch.setattr(fp8,"await_ready",Mock(side_effect=fp8.RecoveryError("STARTUP_DEADLINE")))
    monkeypatch.setattr(fp8,"cleanup_candidate",Mock(side_effect=fp8.RecoveryError("SIMULATED_CLEANUP_FAILURE")))
    def restore(*args):
        assert run_state["active"] is True;run_state["restored"]=True
        return {"model_ids":["Qwen/Qwen3.8-27B"]}
    def restore_control(*args):
        assert run_state["active"] is True and run_state["restored"];run_state["controls"]=True
    monkeypatch.setattr(fp8,"restore_canonical",restore)
    monkeypatch.setattr(fp8,"restore_control",restore_control)
    out=tmp_path/"result"
    with pytest.raises(fp8.RecoveryError,match="FP8_INFERENCE_NOT_VERIFIED"):
        fp8.main(["--run","--output-directory",str(out)])
    report=json.loads((out/"result.json").read_text())
    assert report["canonical_restored"] and report["controls_restored"]
    assert report["cleanup_error_code"]=="SIMULATED_CLEANUP_FAILURE"
    assert run_state["active"] is False and run_state["restored"] and run_state["controls"]
