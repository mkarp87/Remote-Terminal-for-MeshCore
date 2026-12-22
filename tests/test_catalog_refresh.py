import gzip
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts" / "catalog" / "remoteterm-catalog-refresh.py"
)
KEY = "test-key-123"


def _load():
    spec = importlib.util.spec_from_file_location("catalog_refresh", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeMeshMapper:
    """Serves the Zones and Channels APIs, recording every request."""

    def __init__(self):
        self.seen = []
        self.fail_with = None  # (status, error) for every request
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body, gz=False):
                raw = json.dumps(body).encode()
                if gz:
                    raw = gzip.compress(raw)
                self.send_response(status)
                if gz:
                    self.send_header("Content-Encoding", "gzip")
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                outer.seen.append((self.path, self.headers.get("X-API-Key")))
                if outer.fail_with:
                    status, error = outer.fail_with
                    return self.reply(status, {"error": error})
                base = f"http://127.0.0.1:{outer.port}"
                if self.path.startswith("/get_zones.php?country=CA"):
                    return self.reply(
                        200,
                        {
                            "zones": [
                                {"code": "YOW", "url": f"{base}/yow/", "group": None},
                                {"code": "YVR", "url": f"{base}/yvr/", "group": "PNW"},
                            ],
                            "groups": [
                                {"code": "PNW", "url": f"{base}/pnw/", "members": ["YVR", "SEA"]}
                            ],
                        },
                    )
                if self.path.startswith("/get_zones.php"):
                    return self.reply(403, {"error": "region_not_allowed"})
                names = {
                    "/yow/get_channels.php": ["#ottawa", "#Yow-Mesh"],
                    "/pnw/get_channels.php": ["#seattle", "#ottawa"],
                }.get(self.path)
                if names is None:
                    return self.reply(404, {"error": "zone_not_found"})
                self.reply(200, {"channels": [{"name": n} for n in names]}, gz=True)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = FakeMeshMapper()
    mod = _load()
    monkeypatch.setattr(mod, "TARGET", tmp_path / "catalog.json")
    monkeypatch.setattr(mod, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(mod, "MM_BASE", f"http://127.0.0.1:{fake.port}")
    monkeypatch.setattr(mod, "MM_KEY", KEY)
    monkeypatch.setattr(mod, "MM_PACE", 0)
    monkeypatch.setattr(mod, "MM_COUNTRIES", "CA,US")
    monkeypatch.setattr(mod, "github_names", lambda: {"#github-one", "#ottawa"})
    yield mod, fake, tmp_path
    fake.close()


def test_merges_github_and_meshmapper(env):
    mod, fake, tmp = env
    mod.main()
    catalog = json.loads((tmp / "catalog.json").read_text())
    # Group site first (one call covers its members); names are lowercased; duplicates once
    assert catalog == ["#github-one", "#ottawa", "#seattle", "#yow-mesh"]
    assert all(key == KEY for _, key in fake.seen)
    assert "/pnw/get_channels.php" in [p for p, _ in fake.seen]
    assert "/yvr/get_channels.php" not in [p for p, _ in fake.seen]


def test_second_run_reuses_the_region_list(env):
    mod, fake, _ = env
    mod.main()
    zone_calls = sum(p.startswith("/get_zones.php") for p, _ in fake.seen)
    fake.seen.clear()
    mod.main()
    assert sum(p.startswith("/get_zones.php") for p, _ in fake.seen) == 0
    assert zone_calls == 2


def test_a_bad_key_stops_meshmapper_but_keeps_the_catalog(env):
    mod, fake, tmp = env
    (tmp / "catalog.json").write_text(json.dumps(["#kept"]))
    fake.fail_with = (401, "invalid_key")
    mod.main()
    catalog = json.loads((tmp / "catalog.json").read_text())
    assert catalog == ["#github-one", "#kept", "#ottawa"]
    assert len(fake.seen) == 1  # stopped at the first refusal, no hammering


def test_never_sends_the_key_to_another_host(env):
    mod, fake, _ = env
    client = mod.MeshMapper(KEY)
    with pytest.raises(mod.Skip):
        client.get("https://example.com/get_channels.php")
    with pytest.raises(mod.Skip):
        client.get(f"http://127.0.0.1.evil.test:{fake.port}/get_channels.php")
    assert fake.seen == []


def test_daily_budget_is_respected(env, monkeypatch):
    mod, fake, _ = env
    monkeypatch.setattr(mod, "MM_DAILY_LIMIT", 1)
    mod.main()
    assert len(fake.seen) == 1


def test_without_a_key_only_github_is_used(env, monkeypatch):
    mod, fake, tmp = env
    monkeypatch.setattr(mod, "MM_KEY", "")
    mod.main()
    assert fake.seen == []
    assert json.loads((tmp / "catalog.json").read_text()) == ["#github-one", "#ottawa"]
