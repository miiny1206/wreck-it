"""mitmdump addon: one JSON line per request, for film.py and for the proof of "nothing was sent".

  mitmdump -p 8080 -s wire_log.py --set wire_out=<dir>/wire.jsonl [--set wire_stub='exponea|bloomreach|klaviyo']

wire_stub: a host regex answered here with 200 {"success": true} instead of reaching the real service, so
a test run never writes into a real project (the request is still logged, marked stub=true). Leave it
empty for cases that need real delivery; those cases usually belong to QA on a real phone.
Each line: ts, method, host, path, scheme, status, req (first 4 KB of the body), resp (first 2 KB), stub.
"""
import json
import re
import time

from mitmproxy import ctx, http

LIMIT_REQ, LIMIT_RESP = 4096, 2048


class WireLog:
    def load(self, loader):
        loader.add_option("wire_out", str, "wire.jsonl", "JSONL output path")
        loader.add_option("wire_stub", str, "", "regex of hosts to answer locally")

    def _text(self, msg, limit):
        try:
            return (msg.get_text(strict=False) or "")[:limit]
        except Exception:
            return ""

    def request(self, flow: http.HTTPFlow):
        flow.metadata["ts"] = time.time()
        stub = ctx.options.wire_stub
        if stub and re.search(stub, flow.request.pretty_host):
            flow.metadata["stub"] = True
            flow.response = http.Response.make(200, b'{"success": true}', {"Content-Type": "application/json"})

    def response(self, flow: http.HTTPFlow):
        self._write(flow, flow.response.status_code if flow.response else None)

    def error(self, flow: http.HTTPFlow):
        self._write(flow, f"ERR {flow.error}" if flow.error else "ERR")

    def _write(self, flow, status):
        r = flow.request
        line = {"ts": flow.metadata.get("ts", time.time()), "method": r.method, "host": r.pretty_host,
                "path": r.path, "scheme": r.scheme, "status": status, "req": self._text(r, LIMIT_REQ),
                "resp": self._text(flow.response, LIMIT_RESP) if flow.response else "",
                "stub": bool(flow.metadata.get("stub"))}
        with open(ctx.options.wire_out, "a") as f:
            f.write(json.dumps(line) + "\n")


addons = [WireLog()]
