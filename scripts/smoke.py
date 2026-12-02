import http.cookiejar
import json
import re
import subprocess
import time
import urllib.error
import urllib.request


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def main():
    container = "stravia-build-smoke"
    docker(
        "run", "--detach", "--name", container,
        "--publish", "127.0.0.1::23471", "stravia-build:smoke",
    )
    try:
        port = docker("port", container, "23471/tcp").rsplit(":", 1)[1]
        origin = f"http://127.0.0.1:{port}"
        client = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )

        def request(path, payload=None):
            headers = {"Origin": origin, "X-Stravia-CSRF": "1"}
            body = None
            if payload is not None:
                headers["Content-Type"] = "application/json"
                body = json.dumps(payload).encode()
            req = urllib.request.Request(origin + path, data=body, headers=headers)
            try:
                with client.open(req, timeout=120) as response:
                    data = response.read()
            except urllib.error.HTTPError as error:
                raise RuntimeError(f"{path}: HTTP {error.code}: {error.read().decode()}") from error
            return json.loads(data) if data else None

        deadline = time.monotonic() + 120
        while True:
            if docker("inspect", "--format", "{{.State.Running}}", container) != "true":
                raise RuntimeError("The smoke container exited during startup")
            logs = docker("logs", container)
            token = re.search(r"Stravia setup token: (\S+)", logs)
            try:
                state = request("/api/v1/auth/state")
                if state["mode"] == "setup" and token:
                    break
            except urllib.error.URLError:
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError("The smoke container did not enter setup mode")
            time.sleep(1)

        request("/api/v1/setup/claim", {"token": token[1]})
        password = "ephemeral-smoke-container-only"
        request("/api/v1/setup/complete", {
            "database": {"backend": "sqlite"},
            "username": "admin",
            "password": password,
            "client_base_url": origin,
        })
        request("/api/v1/auth/login", {"username": "admin", "password": password})
        plugins = request("/api/v1/vendor-plugins")["data"]
        actual = {plugin["vendor_id"] for plugin in plugins}
        if actual != {"base", "antigravity"}:
            raise RuntimeError(f"Unexpected installed plugins: {sorted(actual)}")
        for plugin in plugins:
            if plugin["source"] != "builtin" or plugin["status"] != "ready":
                raise RuntimeError(f"Plugin not ready: {plugin['vendor_id']}")
        with client.open(origin + "/", timeout=10) as response:
            if b"<html" not in response.read():
                raise RuntimeError("The embedded WebUI was not served")
        request("/healthz")
        request("/readyz")
        print("PASS: amd64 container, SQLite setup, administrator login, embedded WebUI, base + Antigravity ready")
    finally:
        subprocess.run(["docker", "rm", "--force", container], check=True)


if __name__ == "__main__":
    main()
