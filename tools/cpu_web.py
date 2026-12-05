#!/usr/bin/env python3
"""Loopback development SPA server and streaming same-origin API proxy.

This server is for the isolated CPU development Compose stack, not deployment.
It never logs request URLs, cookies, bodies or signed artifact query strings.
"""
import argparse
import http.client
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

HOP = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
       'te', 'trailer', 'transfer-encoding', 'upgrade'}
MAX_BODY = 256 * 1024 * 1024


def static_path(root, target):
    path = unquote(urlsplit(target).path)
    if '\\' in path or '\x00' in path or any(p == '..' for p in path.split('/')):
        raise ValueError('invalid static path')
    root = Path(root).resolve(strict=True)
    candidate = (root / path.lstrip('/')).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError('static path outside build')
    if candidate.is_dir():
        candidate = candidate / 'index.html'
    return candidate


def handler(root, api):
    upstream = urlsplit(api)
    if upstream.scheme != 'http' or not upstream.hostname or upstream.path not in ('', '/') or upstream.query or upstream.fragment or upstream.username:
        raise ValueError('one explicit HTTP upstream is required')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self): self.dispatch()
        def do_HEAD(self): self.dispatch()
        def do_POST(self): self.dispatch()
        def do_PUT(self): self.dispatch()
        def do_PATCH(self): self.dispatch()
        def do_DELETE(self): self.dispatch()
        def do_OPTIONS(self): self.dispatch()

        def dispatch(self):
            path = urlsplit(self.path).path
            if path == '/healthz':
                self.send_response(200); self.send_header('Content-Length', '2'); self.end_headers()
                if self.command != 'HEAD': self.wfile.write(b'ok')
                return
            if path == '/v1' or path.startswith('/v1/') or path.startswith('/webhooks/'):
                return self.proxy()
            if self.command not in ('GET', 'HEAD'):
                return self.send_error(405)
            try:
                source = static_path(root, self.path)
                if not source.is_file(): return self.send_error(404)
                self.send_response(200)
                self.send_header('Content-Type', mimetypes.guess_type(source.name)[0] or 'application/octet-stream')
                self.send_header('Content-Length', str(source.stat().st_size))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                if self.command != 'HEAD':
                    with source.open('rb') as stream:
                        while chunk := stream.read(65536): self.wfile.write(chunk)
            except (OSError, ValueError):
                self.send_error(404)

        def proxy(self):
            # Fetch supplies a length for JSON and multipart; unknown streaming
            # request framing is refused rather than buffered without a bound.
            if self.headers.get('Transfer-Encoding'):
                return self.send_error(411)
            length = self.headers.get('Content-Length', '0')
            if not length.isascii() or not length.isdecimal() or int(length) > MAX_BODY:
                return self.send_error(413)
            connection = http.client.HTTPConnection(upstream.hostname, upstream.port or 80, timeout=120)
            started = False
            try:
                connection.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
                nominated = {v.strip().lower() for v in self.headers.get('Connection', '').split(',')}
                for key, value in self.headers.items():
                    if key.lower() not in HOP | nominated:
                        connection.putheader(key, value)
                connection.putheader('Connection', 'close')
                connection.endheaders()
                remaining = int(length)
                while remaining:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk: raise ConnectionError('incomplete request')
                    connection.send(chunk); remaining -= len(chunk)
                response = connection.getresponse()
                self.send_response(response.status)
                nominated = {v.strip().lower() for v in (response.getheader('Connection') or '').split(',')}
                for key, value in response.getheaders():
                    if key.lower() not in HOP | nominated:
                        self.send_header(key, value)
                self.send_header('Connection', 'close'); self.end_headers(); started = True
                if self.command != 'HEAD':
                    while chunk := response.read1(65536):
                        self.wfile.write(chunk); self.wfile.flush()
            except (OSError, http.client.HTTPException):
                if not started: self.send_error(502)
            finally:
                connection.close(); self.close_connection = True

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--api', required=True)
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    if not (args.root / 'index.html').is_file(): parser.error('build index.html is missing')
    ThreadingHTTPServer(('0.0.0.0', args.port), handler(args.root, args.api)).serve_forever()


if __name__ == '__main__': main()
