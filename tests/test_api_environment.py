"""PATCH and DELETE /environment: remove or add documents without sending the whole set again."""

from fastapi.testclient import TestClient

from tai.api.app import create_app


def test_patch_removes_adds_and_renames():
    with TestClient(create_app(provider=object(), bootstrap_config=object())) as c:
        assert c.patch("/environment", json={"remove": ["a.md"]}).status_code == 404
        first = c.put("/environment", json={"name": "t", "files": {"a.md": "A", "b/c.csv": "x,y"}}).json()
        r = c.patch("/environment", json={"remove": ["a.md"], "files": {"d.txt": "D"}, "name": "u"})
        assert r.status_code == 200 and r.json()["files"] == 2 and r.json()["environment_id"] != first["environment_id"]
        env = c.get("/environment").json()
        assert env["name"] == "u" and env["paths"] == ["b/c.csv", "d.txt"] and env["sizes"] == {"b/c.csv": 3, "d.txt": 1}
        assert c.patch("/environment", json={"remove": ["nope.md"]}).status_code == 422
        assert c.patch("/environment", json={"files": {"x.pdf": "?"}}).status_code == 422
        assert c.patch("/environment", json={"remove": ["b/c.csv", "d.txt"]}).status_code == 422
        assert c.get("/environment").json()["paths"] == ["b/c.csv", "d.txt"]


def test_put_needs_no_name():
    with TestClient(create_app(provider=object(), bootstrap_config=object())) as c:
        assert c.put("/environment", json={"files": {"a.md": "A"}}).status_code == 200
        assert c.get("/environment").json()["name"] == "reference documents"


def test_delete_unloads():
    with TestClient(create_app(provider=object(), bootstrap_config=object())) as c:
        assert c.delete("/environment").status_code == 404
        c.put("/environment", json={"name": "t", "files": {"a.md": "A"}})
        assert c.delete("/environment").status_code == 204
        assert c.get("/environment").status_code == 404
        assert c.post("/runs", json={"prompt": "idea"}).status_code == 404
