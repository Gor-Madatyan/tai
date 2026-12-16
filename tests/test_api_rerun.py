"""POST /runs/{id}/rerun: a failed or interrupted run starts again on its input.json."""

import json
import time

from fastapi.testclient import TestClient

import tai.api.runs as runs
from tai.api.app import create_app
from tai.bootstrap.pack import PackError


def test_rerun_resubmits_a_failed_run_on_the_same_inputs(tmp_path, monkeypatch):
    monkeypatch.setenv("TAI_RUNS_DIR", str(tmp_path))

    async def failing_bootstrap(*args, **kwargs):
        raise PackError("stub failure")

    monkeypatch.setattr(runs, "build_pack", failing_bootstrap)
    body = {"prompt": "Judge this idea", "team_notes": "notes", "attachments": {"q/a.csv": "x,y\n1,2"}, "source": "sample:B"}
    with TestClient(create_app(provider=object(), bootstrap_config=object())) as c:
        assert c.put("/environment", json={"name": "t", "files": {"ref.md": "reference text"}}).status_code == 200
        old = c.post("/runs", json=body).json()["run_id"]
        for _ in range(100):
            if c.get(f"/runs/{old}").json()["status"] != "running":
                break
            time.sleep(0.02)
        assert c.get(f"/runs/{old}").json()["status"] == "failed"

        time.sleep(1.05)  # run ids have one-second resolution
        r = c.post(f"/runs/{old}/rerun")
        assert r.status_code == 202 and r.json()["rerun_of"] == old
        new = r.json()["run_id"]
        assert json.loads((tmp_path / new / "input.json").read_text()) == json.loads((tmp_path / old / "input.json").read_text())

        interrupted = tmp_path / "20200101-000000-x"
        interrupted.mkdir()
        (interrupted / "input.json").write_text(json.dumps(body))
        time.sleep(1.05)
        assert c.post(f"/runs/{interrupted.name}/rerun").status_code == 202
        assert c.post("/runs/20200101-000000-nope/rerun").status_code == 404


def test_rerun_refuses_a_run_that_is_not_failed(tmp_path, monkeypatch):
    monkeypatch.setenv("TAI_RUNS_DIR", str(tmp_path))
    with TestClient(create_app(provider=object(), bootstrap_config=object())) as c:
        c.put("/environment", json={"name": "t", "files": {"ref.md": "reference text"}})
        c.app.state.live_runs["20200101-000000-y"] = type("S", (), {"status": "running"})()
        (tmp_path / "20200101-000000-y").mkdir()
        assert c.post("/runs/20200101-000000-y/rerun").status_code == 409
