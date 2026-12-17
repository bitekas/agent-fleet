#!/usr/bin/env python3
"""fakemodel.py - a scripted OpenAI-compatible chat-completions endpoint on loopback.

The fixture contract.test.py (beside this file) runs the pinned opencode binary
against, at zero spend: no request leaves loopback and every key is a fake. The
harness's M-numbered facts were measured with this file against opencode 2.5.1.
Usage:

    python3 -I fakemodel.py <port> <request-log>

opencode config that routes a session here (provider block is the deprecated
`provider` key, which 2.5.1 honours):

    "provider": {"fake": {"npm": "@ai-sdk/openai-compatible", "name": "Fake",
                 "env": ["FAKE_API_KEY"],
                 "options": {"baseURL": "http://127.0.0.1:<port>/v1"},
                 "models": {"m1": {"name": "Fake m1", "tool_call": true,
                                   "limit": {"context": 20000, "output": 2000}}}}},
    "model": "fake/m1", "small_model": "fake/m1"

The LAST USER TEXT drives the answer:
  SLEEP <n>            sleep n seconds before answering (a long model call)
  CALL <tool> <json>   answer with one tool call, arguments verbatim
  TOKENS <n>           report n prompt tokens (n above the trigger -> auto-compaction)
  BADSUMMARY           when asked for a compaction summary, answer off-template
  HTTP401              answer 401 with OpenAI's invalid_api_key error body
  HTTP429PROJECT       answer 429 with OpenAI's project_spend_limit_exceeded body
  HTTP429KEY           answer 429 with OpenAI's api_key_spend_limit_exceeded body
The three HTTP triggers are checked first and answer every request whose last
user text holds one, the error bodies copied from OpenAI's spend-limit guide
(ERRORS below); they are how the test drives opencode's provider-failure path.
After a tool result (last message role=tool): "DONE-AFTER-TOOL <first 120 chars>".
A compaction request ("You MUST summarize the conversation" or "Update the existing
checkpoint"): the filled summary template, unless BADSUMMARY appears in the history.
Anything else: "ECHO <first 60 chars of the last user text>".
Every request is appended to <request-log> as one JSON line.
"""
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]
LOCK, SEQ = threading.Lock(), [0]
SUMMARY = ("## Objective\n- fixture\n\n## Requirements\n- (none)\n\n## Decisions\n- (none)\n\n"
           "## Work State\n### Completed\n- (none)\n\n### Active\n- (none)\n\n### Blocked\n- (none)\n\n"
           "## Next Move\n1. (none)\n\n## Relevant Files\n- (none)\n\n## Important Context\n- (none)")
ASKS_SUMMARY = re.compile(r"You MUST summarize the conversation|Update the existing checkpoint")
ERRORS = {
    "HTTP401": (401, {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error",
                                "code": "invalid_api_key"}}),
    "HTTP429PROJECT": (429, {"error": {"message": "Project spend limit exceeded", "type": "insufficient_quota",
                                       "code": "project_spend_limit_exceeded"}}),
    "HTTP429KEY": (429, {"error": {"message": "API key spend limit exceeded", "type": "insufficient_quota",
                                   "code": "api_key_spend_limit_exceeded"}}),
}
ERROR_TRIGGER = re.compile(r"\b(" + "|".join(ERRORS) + r")\b")


def text_of(m):
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return ""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send_json({"object": "list", "data": [{"id": "m1", "object": "model"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("content-length", "0"))) or b"{}")
        msgs = req.get("messages", [])
        with LOCK:
            SEQ[0] += 1
            k = SEQ[0]
        last = msgs[-1] if msgs else {}
        ut = text_of(next((m for m in reversed(msgs) if m.get("role") == "user"), {}))
        history = " ".join(text_of(m) for m in msgs)
        tools = [t.get("function", {}).get("name") for t in req.get("tools") or []]
        m = ERROR_TRIGGER.search(ut)
        if m:
            status, body = ERRORS[m.group(1)]
            rec = {"k": k, "t": time.time(), "n_msgs": len(msgs), "roles": [x.get("role") for x in msgs],
                   "tools": tools, "tail": [{"role": x.get("role"), "text": text_of(x)[:200]} for x in msgs[-6:]],
                   "answer": {"status": status, "error": m.group(1)}}
            with LOCK, open(LOG, "a") as f:
                f.write(json.dumps(rec) + "\n")
            self.send_json(body, status)
            return
        m = re.search(r"SLEEP (\d+)", ut)
        delay = int(m.group(1)) if m and last.get("role") == "user" else 0
        m = re.search(r"TOKENS (\d+)", ut)
        ptok = int(m.group(1)) if m else 100
        call, reply = None, None
        if last.get("role") == "tool":
            reply = "DONE-AFTER-TOOL " + text_of(last)[:120].replace("\n", " | ")
        elif ASKS_SUMMARY.search(ut):
            reply = "no template here" if "BADSUMMARY" in history else SUMMARY
        else:
            m = re.search(r"CALL (\S+) (\{.*\})", ut, re.S)
            if m and last.get("role") == "user":
                call = (m.group(1), m.group(2).strip())
            else:
                reply = "ECHO " + ut[:60].replace("\n", " ")
        rec = {"k": k, "t": time.time(), "n_msgs": len(msgs), "roles": [x.get("role") for x in msgs],
               "tools": tools,
               "tail": [{"role": x.get("role"), "text": text_of(x)[:200]} for x in msgs[-6:]],
               "system": " ".join(text_of(x) for x in msgs if x.get("role") == "system")[:400],
               "answer": {"call": call, "reply": reply, "delay": delay, "prompt_tokens": ptok}}
        with LOCK, open(LOG, "a") as f:
            f.write(json.dumps(rec) + "\n")
        if delay:
            time.sleep(delay)
        usage = {"prompt_tokens": ptok, "completion_tokens": 5, "total_tokens": ptok + 5}
        tool_calls = [{"index": 0, "id": f"call_{k}", "type": "function",
                       "function": {"name": call[0], "arguments": call[1]}}] if call else None
        if not req.get("stream"):
            msg = {"role": "assistant", "content": reply or ""}
            if tool_calls:
                msg["tool_calls"] = [{key: v for key, v in tool_calls[0].items() if key != "index"}]
            self.send_json({"id": f"c{k}", "object": "chat.completion", "created": int(time.time()),
                            "model": "m1", "usage": usage, "choices": [
                                {"index": 0, "message": msg, "finish_reason": "tool_calls" if call else "stop"}]})
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.end_headers()

        def chunk(delta, finish=None, use=None):
            d = {"id": f"c{k}", "object": "chat.completion.chunk", "created": int(time.time()), "model": "m1",
                 "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            if use:
                d["usage"] = use
            self.wfile.write(b"data: " + json.dumps(d).encode() + b"\n\n")
            self.wfile.flush()

        if call:
            chunk({"role": "assistant", "tool_calls": tool_calls})
            chunk({}, "tool_calls", usage)
        else:
            chunk({"role": "assistant", "content": reply})
            chunk({}, "stop", usage)
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
