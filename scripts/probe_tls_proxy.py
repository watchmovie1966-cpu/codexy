"""Loopback-only TLS observation for isolated Codex probes; never log credentials."""
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import select
import socket
import socketserver
import ssl
import struct
import threading
from urllib.parse import parse_qs, urlsplit
from urllib.request import getproxies
import uuid
import zlib

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def receive_headers(sock):
    data = bytearray()
    while not data.endswith(b"\r\n\r\n"):
        chunk = sock.recv(1)
        if not chunk:
            raise EOFError()
        data.extend(chunk)
        if len(data) > 65536:
            raise ValueError("oversized_headers")
    return bytes(data)


def header_values(raw):
    return {key.decode("ascii").lower(): value.decode("latin1").strip()
            for line in raw.split(b"\r\n")[1:] if b":" in line
            for key, value in [line.split(b":", 1)]}


def version_fields(value, path=""):
    found = {}
    if isinstance(value, dict):
        for key, child in value.items():
            target = path + "." + key if path else key
            if "version" in key.lower() and isinstance(child, (str, int, float)):
                # Version fields only; never copy arbitrary strings or identifiers.
                if re.fullmatch(r"[0-9A-Za-z_.+/-]{1,80}", str(child)):
                    found[target] = child
            found.update(version_fields(child, target))
    elif isinstance(value, list):
        for index, child in enumerate(value[:12]):
            found.update(version_fields(child, path + "." + str(index)))
    return found


class FrameObserver:
    def __init__(self, proxy, connection_id, direction):
        self.proxy, self.connection_id, self.direction = proxy, connection_id, direction
        self.buffer = bytearray()
        self.fragments = bytearray()
        self.compressed = False
        self.inflate = zlib.decompressobj(-15)

    def feed(self, data):
        self.buffer.extend(data)
        while len(self.buffer) >= 2:
            first, second = self.buffer[:2]
            size, at = second & 127, 2
            if size in (126, 127):
                width = 2 if size == 126 else 8
                if len(self.buffer) < at + width:
                    return
                size = int.from_bytes(self.buffer[at:at + width], "big")
                at += width
            masked = bool(second & 128)
            if len(self.buffer) < at + (4 if masked else 0) + size:
                return
            if size > 16 * 1024 * 1024:
                raise ValueError("oversized_frame")
            mask = self.buffer[at:at + 4] if masked else None
            at += 4 if masked else 0
            payload = bytes(self.buffer[at:at + size])
            del self.buffer[:at + size]
            if mask:
                payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
            opcode = first & 15
            if opcode not in (0, 1, 2):
                continue
            if opcode:
                self.fragments.clear()
                self.compressed = bool(first & 64)
            self.fragments.extend(payload)
            if not first & 128:
                continue
            content = bytes(self.fragments)
            self.fragments.clear()
            try:
                if self.compressed:
                    content = self.inflate.decompress(content + b"\x00\x00\xff\xff")
                value = json.loads(content)
            except Exception:
                continue
            record = {"kind": "websocket_message", "connection": self.connection_id,
                      "direction": self.direction, "type": value.get("type"), "keys": sorted(value),
                      "version_fields": version_fields(value)}
            if self.direction == "request":
                record.update(model=value.get("model"), generate=value.get("generate"),
                              client_metadata_keys=sorted((value.get("client_metadata") or {}).keys()),
                              tool_types=[item.get("type") for item in value.get("tools") or []])
            elif value.get("type") == "error":
                error = value.get("error") or {}
                record["error"] = {key: error.get(key) for key in ("type", "code", "subreason")}
            elif value.get("type") == "response.completed":
                record["serving_model"] = (value.get("response") or {}).get("model")
            self.proxy.record(record)


class ObservingProxy:
    def __init__(self, directory, header_overrides=None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.header_overrides = header_overrides or {}
        self.records = []
        self.lock = threading.Lock()
        self.upstream_proxy = getproxies().get("https")
        self.contexts = {}
        self.ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.now(timezone.utc)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Codexy isolated probe CA")])
        self.ca = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                   .public_key(self.ca_key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(days=1))
                   .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                   .sign(self.ca_key, hashes.SHA256()))
        self.ca_path = self.directory / "probe-ca.pem"
        self.ca_path.write_bytes(self.ca.public_bytes(serialization.Encoding.PEM))
        owner = self

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                owner.handle(self.request)

        self.server = Server(("127.0.0.1", 0), Handler)
        self.address = "http://127.0.0.1:" + str(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def record(self, item):
        with self.lock:
            self.records.append(item)
            (self.directory / "trace.json").write_text(json.dumps(self.records, indent=2) + "\n", encoding="utf-8", newline="\n")

    def context(self, host):
        with self.lock:
            if host in self.contexts:
                return self.contexts[host]
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            now = datetime.now(timezone.utc)
            subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
            cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(self.ca.subject)
                    .public_key(key.public_key()).serial_number(x509.random_serial_number())
                    .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(hours=12))
                    .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                    .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
                    .sign(self.ca_key, hashes.SHA256()))
            stem = uuid.uuid4().hex
            cert_path, key_path = self.directory / (stem + ".crt"), self.directory / (stem + ".key")
            cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
            key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.set_alpn_protocols(["http/1.1"])
            try:
                context.load_cert_chain(cert_path, key_path)
            finally:
                key_path.unlink()
                cert_path.unlink()
            self.contexts[host] = context
            return context

    def upstream(self, host):
        proxy = urlsplit(self.upstream_proxy or "")
        if proxy.hostname:
            if proxy.scheme != "http" or proxy.username or proxy.password:
                raise ValueError("unsupported_upstream_proxy")
            sock = socket.create_connection((proxy.hostname, proxy.port or 80), timeout=20)
            sock.sendall(f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode("ascii"))
            if b" 200 " not in receive_headers(sock).split(b"\r\n")[0]:
                raise ConnectionError("upstream_proxy_failed")
        else:
            sock = socket.create_connection((host, 443), timeout=20)
        context = ssl.create_default_context()
        context.set_alpn_protocols(["http/1.1"])
        return context.wrap_socket(sock, server_hostname=host)

    def handle(self, incoming):
        local = upstream = None
        connection_id = uuid.uuid4().hex[:10]
        try:
            incoming.settimeout(30)
            connect = receive_headers(incoming).split(b"\r\n", 1)[0].decode("ascii").split()
            if len(connect) != 3 or connect[0] != "CONNECT":
                return
            host, port = connect[1].rsplit(":", 1)
            host = host.lower()
            if port != "443" or not any(host == domain or host.endswith("." + domain) for domain in ("chatgpt.com", "openai.com")):
                return
            incoming.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            local = self.context(host).wrap_socket(incoming, server_side=True)
            upstream = self.upstream(host)
            raw = receive_headers(local)
            request_line = raw.split(b"\r\n", 1)[0].decode("latin1")
            headers = header_values(raw)
            target = urlsplit(request_line.split()[1])
            inference = target.path.endswith("/responses")
            whitelist = {"version", "user-agent", "originator", "openai-beta", "x-codex-beta-features",
                         "x-codex-exclude", "x-codex-exclude-stream-fields", "x-openai-internal-codex-responses-lite",
                         "content-type", "content-encoding", "sec-websocket-extensions"}
            selected = {key: value for key, value in headers.items() if key in whitelist or ("version" in key and re.fullmatch(r"[\w.+/-]{1,80}", value))}
            self.record({"kind": "request_headers", "connection": connection_id, "host": host,
                         "path": re.sub(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", "[id]", target.path),
                         "client_version_query": parse_qs(target.query).get("client_version"),
                         "header_names": sorted(headers), "headers": selected})
            if inference and self.header_overrides:
                lines = raw[:-4].split(b"\r\n")
                names = {key.lower() for key in self.header_overrides}
                lines = [lines[0]] + [line for line in lines[1:] if line.split(b":", 1)[0].decode("ascii").lower() not in names]
                lines.extend((key + ": " + value).encode("latin1") for key, value in self.header_overrides.items())
                raw = b"\r\n".join(lines) + b"\r\n\r\n"
                rewritten = header_values(raw)
                changed = sorted(key for key in set(headers) | set(rewritten) if headers.get(key) != rewritten.get(key))
                if not set(changed).issubset(names):
                    raise ValueError("unexpected_header_change")
                self.record({"kind": "header_patch", "connection": connection_id, "overrides": self.header_overrides,
                             "changed_headers": changed, "upstream_version": rewritten.get("version"),
                             "upstream_user_agent": rewritten.get("user-agent"), "request_body_unchanged": True})
            upstream.sendall(raw)
            response_headers = receive_headers(upstream)
            local.sendall(response_headers)
            self.record({"kind": "response_headers", "connection": connection_id,
                         "status": response_headers.split(b"\r\n", 1)[0].decode("ascii"),
                         "serving_model": header_values(response_headers).get("openai-model")})
            websocket = b" 101 " in response_headers.split(b"\r\n", 1)[0]
            observers = {local: FrameObserver(self, connection_id, "request"), upstream: FrameObserver(self, connection_id, "response")} if websocket else {}
            sockets = (local, upstream)
            while True:
                ready = [sock for sock in sockets if sock.pending()] or select.select(sockets, [], [], 1)[0]
                for sock in ready:
                    data = sock.recv(65536)
                    if not data:
                        return
                    (upstream if sock is local else local).sendall(data)
                    if sock in observers:
                        observers[sock].feed(data)
        except Exception as error:
            self.record({"kind": "proxy_error", "connection": connection_id, "error_type": type(error).__name__})
        finally:
            for sock in (local, upstream):
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass

    def close(self):
        self.server.shutdown()
        self.server.server_close()
