#!/usr/bin/env python3
"""A loopback-only window to a web UI of ONE cluster, for a screenshot (spec 008). It listens on 127.0.0.1:PORT, logs in by itself and forwards the requests, so that
whoever drives the browser never sees a password and no password reaches a screen, a file or a log: it is read from the Secret inside this process, held in memory
and never printed. It stops after --seconds (default 900) or at SIGINT/SIGTERM and takes its port-forward with it.

usage: ui_window.py --kubeconfig FILE --env dev|qa|prod --target argocd|grafana [--port 13000] [--seconds 900]

  argocd   the ArgoCD UI: a port-forward to svc/argocd-server (server.insecure, spec 004); the process logs in as admin with argocd-initial-admin-secret and adds
           the session cookie to every request.
  grafana  Grafana THROUGH THE GATEWAY of the cluster: the host port of the Gateway on loopback, the certificate verified against the CA of the cluster
           (Secret gitops-gateway-tls, ca.crt), server name and Host grafana-<env>.gitops.local; the process adds the basic authentication from the Secret
           grafana-admin. This shows the route, the certificate and Traefik at work, not only the service.

Refuses (exit 2) a kubeconfig whose API server is not loopback and any port below 1024.
"""
import argparse
import base64
import http.client
import http.server
import json
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse

GATEWAY = {"dev": (8443, "grafana-dev.gitops.local"), "qa": (9443, "grafana-qa.gitops.local"), "prod": (10443, "grafana.gitops.local")}


def kubectl(kubeconfig, *args):
    return subprocess.run(["kubectl", "--kubeconfig", kubeconfig, *args], capture_output=True, text=True)


def secret_field(kubeconfig, namespace, name, field):
    r = kubectl(kubeconfig, "-n", namespace, "get", "secret", name, "-o", "json")
    if r.returncode != 0:
        return None
    value = json.loads(r.stdout).get("data", {}).get(field)
    return base64.b64decode(value).decode() if value else None


class GatewayConnection(http.client.HTTPSConnection):
    """TLS to the Gateway on loopback with the server name of the route (SNI and certificate check), whatever the address."""

    def __init__(self, host, port, loopback_port, context):
        super().__init__(host, port, timeout=30, context=context)
        self._loopback_port = loopback_port

    def connect(self):
        sock = socket.create_connection(("127.0.0.1", self._loopback_port), timeout=30)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kubeconfig", required=True)
    ap.add_argument("--env", required=True, choices=sorted(GATEWAY))
    ap.add_argument("--target", required=True, choices=["argocd", "grafana"])
    ap.add_argument("--port", type=int, default=13000)
    ap.add_argument("--seconds", type=int, default=900)
    a = ap.parse_args()
    if a.port < 1024 or a.port > 65000:
        print("REFUSING: the port must be between 1024 and 65000", file=sys.stderr)
        return 2
    server = kubectl(a.kubeconfig, "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}").stdout
    host = urllib.parse.urlparse(server).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"REFUSING: the API server '{server}' of this kubeconfig is not loopback", file=sys.stderr)
        return 2

    pf = None
    inject = {}
    if a.target == "argocd":
        password = secret_field(a.kubeconfig, "argocd", "argocd-initial-admin-secret", "password")
        if password is None:
            print("ERROR: the Secret argocd-initial-admin-secret cannot be read (is ArgoCD installed?)", file=sys.stderr)
            return 1
        upstream_port = a.port + 1
        pf = subprocess.Popen(["kubectl", "--kubeconfig", a.kubeconfig, "-n", "argocd", "port-forward", "--address", "127.0.0.1", "svc/argocd-server", f"{upstream_port}:80"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        token = None
        for _ in range(30):
            time.sleep(1)
            try:
                conn = http.client.HTTPConnection("127.0.0.1", upstream_port, timeout=10)
                conn.request("POST", "/api/v1/session", body=json.dumps({"username": "admin", "password": password}), headers={"Content-Type": "application/json"})
                r = conn.getresponse()
                data = r.read()
                conn.close()
                if r.status == 200:
                    token = json.loads(data)["token"]
                    break
            except OSError:
                continue
        del password
        if token is None:
            print("ERROR: the login to ArgoCD failed", file=sys.stderr)
            pf.terminate()
            return 1
        inject["Cookie"] = f"argocd.token={token}"
        del token

        def connect():
            return http.client.HTTPConnection("127.0.0.1", upstream_port, timeout=30)
        label = "ArgoCD"
    else:
        password = secret_field(a.kubeconfig, "monitoring", "grafana-admin", "admin-password")
        ca = secret_field(a.kubeconfig, "traefik", "gitops-gateway-tls", "ca.crt")
        if password is None or ca is None:
            print("ERROR: the Secrets grafana-admin and gitops-gateway-tls cannot be read (is the platform installed?)", file=sys.stderr)
            return 1
        inject["Authorization"] = "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()
        del password
        context = ssl.create_default_context(cadata=ca)
        gw_port, gw_host = GATEWAY[a.env]

        def connect():
            return GatewayConnection(gw_host, gw_port, gw_port, context)
        label = "Grafana through the Gateway"

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def _forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if self.command in ("POST", "PUT", "PATCH") else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "authorization", "cookie", "accept-encoding", "connection")}
            headers.update(inject)
            conn = connect()
            try:
                conn.request(self.command, self.path, body=body, headers=headers)
                r = conn.getresponse()
                stream = r.getheader("Content-Type", "").startswith("text/event-stream")
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in ("transfer-encoding", "connection", "content-length", "set-cookie", "strict-transport-security"):
                        self.send_header(k, v)
                if stream:
                    self.end_headers()
                    while True:
                        chunk = r.read1(4096)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                else:
                    data = r.read()
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
            except (OSError, http.client.HTTPException):
                try:
                    self.send_error(502)
                except OSError:
                    pass
            finally:
                conn.close()

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _forward

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    srv.daemon_threads = True  # a browser keeps connections open (and ArgoCD an event stream): they must not keep the process alive after the stop

    def stop(*_):
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    limit = threading.Timer(a.seconds, stop)
    limit.daemon = True  # a timer thread that is not a daemon keeps the process alive until it fires, whatever stopped the server
    limit.start()
    time.sleep(1)
    print(f"{label} of {a.env}-cluster: http://127.0.0.1:{a.port}/ for at most {a.seconds} s", flush=True)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
        if pf is not None:
            pf.terminate()
            try:
                pf.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pf.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
