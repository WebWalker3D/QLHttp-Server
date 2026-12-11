# SPDX-License-Identifier: CPAL-1.0
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess as sp
from time import monotonic, sleep

from workloads import APP, make_site

HERE = Path(__file__).resolve().parent
BASE_PORT = 48240


def run(*args, **kwargs):
    return sp.run(args, check=True, text=True, stdout=sp.PIPE, stderr=sp.STDOUT, **kwargs).stdout.strip()


class Deployment:
    def __init__(self, root, bundle, out):
        self.root, self.bundle, self.out = root, bundle, out
        self.processes = []
        self.startups = []
        self.qcs = bundle / "bin/qcs"
        self.qcs_dir = root / "qcs"
        self.site = self.qcs_dir / "site"
        self.ca = root / "cert.pem"
        self.key = root / "key.pem"
        self.php = bundle / "runtimes/php/bin/php-cgi"
        self.ini = bundle / "runtimes/php/php.ini"
        self.node = bundle / "runtimes/node/bin/node"
        self.worker = bundle / "lib/qcs/_internal/qcs/node_worker.mjs"
        self.configs = {}

    def prepare(self):
        run(self.qcs, "init", "--directory", self.qcs_dir, "--port", str(BASE_PORT))
        self.files, self.cases = make_site(self.site)
        (self.root / "app.mjs").write_text(APP)
        shutil.copyfile(HERE / "reference.mjs", self.root / "reference.mjs")
        server = self.qcs_dir / "server.toml"
        with server.open("a") as handle:
            handle.write(f'node = {json.dumps(str(self.node))}\nnode_app = "../app.mjs"\nnode_route = "/api"\n')
        static = self.qcs_dir / "static.toml"
        static.write_text(server.read_text().split("[handlers]")[0].replace(f"port = {BASE_PORT}", f"port = {BASE_PORT + 6}"))
        run("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
            "-nodes", "-days", "3", "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
            "-keyout", self.key, "-out", self.ca)
        self.library = self.root / "curl_client.so"
        run("cc", "-O2", "-shared", "-fPIC", HERE / "curl_client.c", "-lcurl", "-o", self.library)
        self.write("fpm.conf", f"""
[global]
daemonize = no
error_log = {self.root}/fpm-error.log
[benchmark]
listen = {self.root}/fpm.sock
pm = dynamic
pm.max_children = 5
pm.start_servers = 2
pm.min_spare_servers = 2
pm.max_spare_servers = 3
""")
        self.write("nginx.conf", f"""
worker_processes 1;
error_log {self.root}/nginx-error.log warn;
pid {self.root}/nginx.pid;
daemon off;
events {{ worker_connections 1024; }}
http {{
  include /etc/nginx/mime.types;
  access_log off;
  sendfile on;
  server_tokens off;
  keepalive_timeout 65s;
  keepalive_requests 1000;
  client_max_body_size 8m;
  client_body_temp_path {self.root}/body;
  fastcgi_temp_path {self.root}/fastcgi;
  proxy_temp_path {self.root}/proxy;
  uwsgi_temp_path {self.root}/uwsgi;
  scgi_temp_path {self.root}/scgi;
  ssl_certificate {self.ca};
  ssl_certificate_key {self.key};
  ssl_protocols TLSv1.3;
  ssl_session_tickets off;
  server {{
    listen 127.0.0.1:{BASE_PORT + 1};
    listen 127.0.0.1:{BASE_PORT + 2} ssl;
    listen 127.0.0.1:{BASE_PORT + 2} quic;
    root {self.site};
    location / {{ try_files $uri =404; }}
    location ~ \\.php$ {{ return 404; }}
  }}
  server {{
    listen 127.0.0.1:{BASE_PORT + 3};
    root {self.site};
    location / {{ try_files $uri =404; }}
    location = /app.php {{
      include /etc/nginx/fastcgi_params;
      fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
      fastcgi_pass unix:{self.root}/fpm.sock;
    }}
  }}
}}
""")
        modules = "\n".join(f"LoadModule {name}_module /usr/lib64/httpd/modules/mod_{name}.so"
                            for name in ("unixd", "mpm_event", "authz_core", "mime"))
        self.write("apache.conf", f"""
ServerRoot "{self.root}"
ServerName localhost
Listen 127.0.0.1:{BASE_PORT + 4}
PidFile "{self.root}/apache.pid"
ErrorLog "{self.root}/apache-error.log"
{modules}
StartServers 1
ServerLimit 1
ThreadsPerChild 25
MinSpareThreads 5
MaxSpareThreads 25
MaxRequestWorkers 25
KeepAlive On
MaxKeepAliveRequests 1000
TypesConfig /etc/mime.types
DocumentRoot "{self.site}"
<Directory "{self.site}">
    Require all granted
</Directory>
<FilesMatch "\\.php$">
    Require all denied
</FilesMatch>
""")
        for config in ("server", "static", "client"):
            self.configs[f"qcs/{config}.toml"] = (self.qcs_dir / f"{config}.toml").read_text()
        (self.out / "config.json").write_text(json.dumps(self.configs, indent=2) + "\n")

    def write(self, name, content):
        self.configs[name] = content.strip() + "\n"
        (self.root / name).write_text(self.configs[name])

    def launch(self, name, command, readiness):
        path = self.out / f"{name}.log"
        start = monotonic()
        handle = path.open("ab", buffering=0)
        offset = handle.tell()
        proc = sp.Popen(command, cwd=self.root, start_new_session=True, stdout=handle, stderr=sp.STDOUT)
        handle.close()
        self.processes.append(proc)
        try:
            while monotonic() - start < 10 and proc.poll() is None:
                if readiness(path, offset):
                    self.startups.append(dict(name=name, ready_s=monotonic() - start, command=list(map(str, command))))
                    return proc.pid
                sleep(.002)
            raise RuntimeError(f"{name} failed readiness, exit={proc.poll()}, log={path.read_text()[-2000:]}")
        except BaseException as exc:
            self.startups.append(dict(name=name, error=str(exc), command=list(map(str, command))))
            raise

    def commands(self):
        return {
            "qcs": ([self.qcs, "serve", "--config", self.qcs_dir / "server.toml"], log_ready('"listening"')),
            "qcs-static": ([self.qcs, "serve", "--config", self.qcs_dir / "static.toml"], log_ready('"listening"')),
            "fpm": (["php-fpm", "-y", self.root / "fpm.conf", "-F"], lambda *_: (self.root / "fpm.sock").exists()),
            "nginx": (["nginx", "-p", self.root, "-c", self.root / "nginx.conf"], tcp_ready(BASE_PORT + 1)),
            "apache": (["httpd", "-f", self.root / "apache.conf", "-DFOREGROUND"], tcp_ready(BASE_PORT + 4)),
            "node": ([self.node, self.root / "reference.mjs", self.site, str(BASE_PORT + 5),
                      self.worker, self.php, self.ini], log_ready("ready")),
        }

    def stop(self):
        for proc in reversed(self.processes):
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
        for proc in reversed(self.processes):
            try:
                proc.wait(timeout=3)
            except sp.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        self.processes.clear()
        (self.root / "fpm.sock").unlink(missing_ok=True)


def log_ready(marker):
    def probe(path, offset):
        with path.open("r") as handle:
            handle.seek(offset)
            return marker in handle.read()
    return probe


def tcp_ready(port):
    def probe(*_):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.02):
                return True
        except OSError:
            return False
    return probe
