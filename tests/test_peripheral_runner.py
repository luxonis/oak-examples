"""Hardware-free regression checks for the peripheral test harness."""

import json
import socket
import sys
import time
import tempfile
from pathlib import Path

import pytest

import peripheral_frontend
import test_examples_peripheral as runner
from example_layout import resolve_example


@pytest.mark.parametrize(
    "requirements",
    ["requirements.txt", "backend/requirements.txt", "backend/src/requirements.txt"],
)
def test_layouts(tmp_path, requirements):
    main = tmp_path / (
        "main.py" if requirements == "requirements.txt" else "backend/src/main.py"
    )
    main.parent.mkdir(parents=True, exist_ok=True)
    main.touch()
    (tmp_path / requirements).touch()
    (tmp_path / "oakapp.toml").touch()
    layout = resolve_example(tmp_path)
    assert layout.main == main
    assert layout.requirements == tmp_path / requirements


@pytest.fixture
def frontend_app(tmp_path, monkeypatch):
    monkeypatch.delenv("DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT", raising=False)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text('<script src="/app.js"></script>')
    (dist / "app.js").write_text('console.log("test")')
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    monkeypatch.setattr(peripheral_frontend, "FRONTEND_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setattr(runner, "check_frontend_ports", lambda: None)
    monkeypatch.setattr(runner, "wait_for_free_ports", lambda: None)
    args = dict(
        timeout=0.4,
        startup_timeout=1.5,
        environment_variables="DEPTHAI_TELEMETRY=1",
        virtual_display=False,
        device="",
        strict_mode=False,
    )
    script = tmp_path / "main.py"
    server_code = f"""
import os, sys, time
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
assert os.environ['DEPTHAI_TELEMETRY'] == '0'
assert os.environ['DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT'] == '10000'
assert 'OAKAPP_STATIC_FRONTEND_PORT' not in os.environ
assert os.getcwd() == {str(tmp_path)!r}
dist = sys.argv[sys.argv.index('--frontend-dir') + 1]
server = ThreadingHTTPServer(('127.0.0.1', {port}), partial(SimpleHTTPRequestHandler, directory=dist))
"""
    monkeypatch.setenv("OAKAPP_STATIC_FRONTEND_PORT", "9000")
    return script, dist, args, server_code, port


def run_fixture(fixture, code):
    script, dist, args, server_code, port = fixture
    script.write_text(server_code + code)
    result = runner.run_example(
        Path(sys.executable), script.parent, args, max_retries=1, frontend_dist=dist
    )
    with socket.socket() as sock:
        assert (
            sock.connect_ex(("127.0.0.1", port)) != 0
        ), "HTTP server leaked after test"
    return result


def test_run_timer_starts_after_readiness(frontend_app):
    before = time.monotonic()
    assert run_fixture(
        frontend_app,
        "time.sleep(0.6)\nprint('Pipeline started.')\nserver.serve_forever()\n",
    )
    assert time.monotonic() - before >= 1.0


@pytest.mark.parametrize("timeout", ["1000", "30000"])
@pytest.mark.parametrize("source", ["environment", "argument"])
def test_explicit_zoo_timeout_is_preserved(frontend_app, monkeypatch, timeout, source):
    script, dist, args, server_code, port = frontend_app
    monkeypatch.setenv("DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT", "30000")
    if source == "environment":
        monkeypatch.setenv("DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT", timeout)
    else:
        args["environment_variables"] += (
            f" DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT={timeout}"
        )
    server_code = server_code.replace(
        "assert os.environ['DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT'] == '10000'",
        f"assert os.environ['DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT'] == '{timeout}'",
    )
    assert run_fixture(
        (script, dist, args, server_code, port),
        "print('Pipeline started.')\nserver.serve_forever()\n",
    )


@pytest.mark.parametrize(
    "code",
    [
        "server.serve_forever()\n",  # HTTP works, pipeline never starts.
        "print('Pipeline started.')\ntime.sleep(10)\n",  # Pipeline starts, HTTP never responds.
        "print('Pipeline started.')\nsys.exit(0)\n",  # A clean early exit is still a failure.
        "sys.exit(1)\n",
    ],
)
def test_incomplete_startup_fails(frontend_app, code):
    assert not run_fixture(frontend_app, code)


def test_missing_asset_fails(frontend_app):
    code = """
class BrokenAssets(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.endswith('.js'):
            self.send_error(404)
        else:
            super().do_GET()
server.RequestHandlerClass = partial(BrokenAssets, directory=dist)
print('Pipeline started.')
server.serve_forever()
"""
    assert not run_fixture(frontend_app, code)


def test_http_failure_during_run_fails(frontend_app):
    frontend_app[2]["timeout"] = 1.0
    code = """
import threading
threading.Thread(target=server.serve_forever, daemon=True).start()
print('Pipeline started.')
time.sleep(0.6)
server.shutdown()
server.server_close()
time.sleep(10)
"""
    assert not run_fixture(frontend_app, code)


def test_plain_script_needs_no_frontend(tmp_path):
    (tmp_path / "main.py").write_text("import time\ntime.sleep(10)\n")
    args = dict(
        timeout=0.3,
        environment_variables="",
        virtual_display=False,
        device="",
        strict_mode=False,
    )
    assert runner.run_example(Path(sys.executable), tmp_path, args)


@pytest.mark.parametrize("fail", [False, True])
def test_fresh_build_preserves_checkout_and_cleans_up(tmp_path, monkeypatch, fail):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    source = tmp_path / "frontend"
    source.mkdir()
    package = dict(
        name="test-fixture", version="1.0.0", scripts={"build": "node build.cjs"}
    )
    (source / "package.json").write_text(json.dumps(package))
    (source / "package-lock.json").write_text(
        json.dumps(
            dict(
                name="test-fixture",
                version="1.0.0",
                lockfileVersion=3,
                packages={"": dict(name="test-fixture", version="1.0.0")},
            )
        )
    )
    (source / "dist").mkdir()
    (source / "dist/index.html").write_text("existing build")
    (source / "node_modules").mkdir()
    (source / "node_modules/keep").write_text("existing dependency")
    (source / "build.cjs").write_text(
        """
const fs = require('fs');
if (fs.existsSync('dist')) throw Error('stale build copied');
fs.mkdirSync('dist'); fs.writeFileSync('dist/index.html', 'fresh build');
"""
        + ("process.exit(1);" if fail else "")
    )
    if fail:
        with pytest.raises(RuntimeError, match="Frontend build failed"):
            with peripheral_frontend.build_frontend(source, 30):
                pytest.fail("Failed build accepted")
    else:
        with peripheral_frontend.build_frontend(source, 30) as dist:
            assert (dist / "index.html").read_text() == "fresh build"
            build_parent = dist.parent.parent
        assert not build_parent.exists()
    assert not list(tmp_path.glob("oak-frontend-*"))
    assert (source / "dist/index.html").read_text() == "existing build"
    assert (source / "node_modules/keep").read_text() == "existing dependency"


def test_build_timeout(tmp_path):
    with pytest.raises(RuntimeError, match="timed out"):
        peripheral_frontend.run_build(
            [sys.executable, "-c", "import time; time.sleep(60)"], tmp_path, 0.2
        )


def test_frontend_device_id_is_passed_to_app(frontend_app):
    frontend_app[2]["device"] = "test-mxid"
    code = """
assert sys.argv[sys.argv.index('--device') + 1] == 'test-mxid'
assert 'DEPTHAI_DEVICE_NAME_LIST' not in os.environ
print('Pipeline started.')
server.serve_forever()
"""
    assert run_fixture(frontend_app, code)


def test_wrong_asset_content_fails(frontend_app):
    code = """
class WrongAssets(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.endswith('.js'):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'stale build')
        else:
            super().do_GET()
server.RequestHandlerClass = partial(WrongAssets, directory=dist)
print('Pipeline started.')
server.serve_forever()
"""
    assert not run_fixture(frontend_app, code)


def test_strict_warnings_fail(frontend_app):
    frontend_app[2]["strict_mode"] = True
    assert not run_fixture(
        frontend_app,
        "print('[warning] unexpected warning')\nprint('Pipeline started.')\nserver.serve_forever()\n",
    )


def test_exited_parent_with_live_child_fails_and_cleans_up(frontend_app):
    script, dist, args, server_code, port = frontend_app
    script.write_text(f"""
import subprocess, sys, time
subprocess.Popen([sys.executable, '-m', 'http.server', '{port}', '--bind', '127.0.0.1', '--directory', {str(dist)!r}])
time.sleep(0.2)
sys.exit(0)
""")
    assert not runner.run_example(
        Path(sys.executable), script.parent, args, max_retries=1, frontend_dist=dist
    )
    with socket.socket() as sock:
        assert sock.connect_ex(("127.0.0.1", port)) != 0


@pytest.mark.parametrize(
    "example",
    [
        "apps/llamacpp-vlm",
        "apps/visual-decision-model",
        "apps/onnxruntime-track-anything",
        "integrations/roboflow-workflow",
    ],
)
def test_unsupported_apps_stay_skipped(example):
    from constants import KNOWN_FAILING
    from utils import is_valid

    for platform in ("rvc2", "rvc4"):
        valid, reason = is_valid(
            Path(example), KNOWN_FAILING, "peripheral", platform, "3.12", ""
        )
        assert not valid and reason


def test_missing_built_index_fails(tmp_path):
    with pytest.raises(RuntimeError, match="missing index.html"):
        peripheral_frontend.check_frontend(tmp_path)


def test_slow_frontend_within_startup_deadline_passes(frontend_app):
    frontend_app[2]["startup_timeout"] = 4
    code = "\nclass SlowPage(SimpleHTTPRequestHandler):\n    def do_GET(self):\n        if self.path == '/':\n            time.sleep(2.2)\n        super().do_GET()\nserver.RequestHandlerClass = partial(SlowPage, directory=dist)\nprint('Pipeline started.')\nserver.serve_forever()\n"
    assert run_fixture(frontend_app, code)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux TIME_WAIT bind rules")
def test_port_held_after_server_close_is_not_free(caplog):
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port)) as client:
            connection, _ = server.accept()
            connection.close()
            client.recv(1)
    assert not peripheral_frontend.port_is_free(port)
    peripheral_frontend.wait_for_free_ports((port,), timeout=0)
    assert "still in use" in caplog.text
