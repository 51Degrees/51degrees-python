# *********************************************************************
# This Original Work is copyright of 51 Degrees Mobile Experts Limited.
# Copyright 2026 51 Degrees Mobile Experts Limited, Davidson House,
# Forbury Square, Reading, Berkshire, United Kingdom RG1 3EU.
#
# This Original Work is licensed under the European Union Public Licence
# (EUPL) v.1.2 and is subject to its terms as set out below.
#
# If a copy of the EUPL was not distributed with this file, You can obtain
# one at https://opensource.org/licenses/EUPL-1.2.
#
# The 'Compatible Licences' set out in the Appendix to the EUPL (as may be
# amended by the European Commission) shall be deemed incompatible for
# the purposes of the Work and the provisions of the compatibility
# clause in Article 5 of the EUPL shall not apply.
#
# If using the Work as, or as part of, a network application, by
# including the attribution notice(s) required under Article 5 of the EUPL
# in the end user terms of the application under an appropriate heading,
# such notice(s) shall fulfill the requirements of that article.
# *********************************************************************

"""Two stand-in HTTP servers on local ports, for the redirect tests. The
first answers every request with a redirect to the same path on the
second, which answers 200 and keeps each request that reaches it."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class RedirectServers:
    """Use as a context manager. ``first_url`` is the address of the server
    that redirects, ``second_url`` that of the one it points to, and
    ``second_requests`` the requests the second server received, as
    method and path."""

    def __init__(self, status):
        self.status = status
        self.second_requests = []
        self._second = ThreadingHTTPServer(
            ("127.0.0.1", 0), self._second_handler())
        self._first = ThreadingHTTPServer(
            ("127.0.0.1", 0), self._first_handler())
        self.first_url = "http://127.0.0.1:{0}".format(
            self._first.server_address[1])
        self.second_url = "http://127.0.0.1:{0}".format(
            self._second.server_address[1])
        self._threads = []

    def __enter__(self):
        for server in (self._first, self._second):
            thread = threading.Thread(target=server.serve_forever,
                                      daemon=True)
            thread.start()
            self._threads.append(thread)
        return self

    def __exit__(self, *args):
        for server in (self._first, self._second):
            server.shutdown()
            server.server_close()
        return False

    def _first_handler(self):
        servers = self

        class Redirect(BaseHTTPRequestHandler):

            def answer(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                self.send_response(servers.status)
                self.send_header("Location", servers.second_url + self.path)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        return Redirect

    def _second_handler(self):
        servers = self

        class Target(BaseHTTPRequestHandler):

            def answer(self):
                servers.second_requests.append((self.command, self.path))
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                body = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        return Target
