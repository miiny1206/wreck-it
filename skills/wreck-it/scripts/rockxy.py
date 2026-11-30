#!/usr/bin/env python3
"""Call one Rockxy MCP tool from the shell (when rockxy-mcp isn't registered as an MCP server).
Rockxy is a macOS HTTP(S) debugging proxy; set ROCKXY_MCP if its MCP binary lives elsewhere.

  rockxy.py list                                  # tool names + one-line description
  rockxy.py <tool> ['<json args>']                # e.g. rockxy.py search_flows '{"query":"login"}'
  rockxy.py schema <tool>                         # input schema of one tool

Prints the tool's text content; exits 1 if the tool reported an error.
"""
import json
import os
import subprocess
import sys

SERVER = os.environ.get("ROCKXY_MCP", "/Applications/Rockxy.app/Contents/MacOS/rockxy-mcp")


def rpc(proc, msg):
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    if "id" not in msg:
        return None
    for line in proc.stdout:
        reply = json.loads(line)
        if reply.get("id") == msg["id"]:
            return reply
    sys.exit("rockxy-mcp closed without answering")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    proc = subprocess.Popen([SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        rpc(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "wreck-it", "version": "1"}}})
        rpc(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        cmd = sys.argv[1]
        if cmd in ("list", "schema"):
            tools = rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
            if cmd == "list":
                for t in tools:
                    print(f"{t['name']}: {t.get('description', '').splitlines()[0][:120]}")
            else:
                tool = next((t for t in tools if t["name"] == sys.argv[2]), None)
                print(json.dumps(tool, indent=2) if tool else f"no tool {sys.argv[2]}")
            return

        args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
        reply = rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": cmd, "arguments": args}})
        if "error" in reply:
            sys.exit(json.dumps(reply["error"]))
        result = reply["result"]
        for part in result.get("content", []):
            print(part.get("text", json.dumps(part)))
        if result.get("isError"):
            sys.exit(1)
    finally:
        proc.stdin.close()
        proc.terminate()


if __name__ == "__main__":
    main()
