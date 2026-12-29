"""Home Helper: ask your fridge, oven or washing machine, answered by a model on your own computer.

Run:  python server.py      then open the address it prints (normally http://localhost:8000)
Needs Python 3.9+ and Ollama with one model that can read photos. No packages to install.

Optional settings (environment variables):
  HOME_HELPER_MODEL   use this Ollama model for everything
  HOME_HELPER_PORT    port to use (default 8000; the next free one is used if it is taken)
  OLLAMA_URL          where Ollama runs (default http://127.0.0.1:11434)
"""
import json
import os
import re
import socket
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from facts import FAN, NA, look_up, use_fan

HERE = os.path.dirname(os.path.abspath(__file__))
# 127.0.0.1, not "localhost": on Windows that name tries IPv6 first and adds about 2 s to every call.
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
KEEP_ALIVE = "30m"            # keep the model loaded between questions
MAX_BODY = 25 * 1024 * 1024
# The same options on every call: Ollama reloads the model when num_ctx changes.
OPTIONS = {"temperature": 0.1, "num_ctx": 4096, "num_predict": 400}
# Ollama's cautious estimate leaves a third of the model on the processor even when it all fits on a 4 GB
# graphics card. Asking for every layer about doubles the speed; ask() drops this if the card is too full.
ALL_ON_GPU = {"num_gpu": 99}
# One small model for text *and* photos, so nothing is swapped in and out of the GPU. Best first.
PREFERRED = ("qwen3.5:2b", "qwen2.5vl:3b", "gemma3", "qwen2.5vl", "llava", "minicpm-v", "moondream")

RULES = (
    "Use the facts you are given; they are correct and beat your own memory. Never contradict them. "
    "Only write about the items in the question or photo. Never invent details you can't see. "
    "If there is no fact for something, give the usual safe advice and never mention that a fact is missing. "
    "Fields: answer is one plain sentence that settles the question and agrees with the settings. "
    "tips are 2 to 4 short, specific sentences that add something new. "
    "Use 'Not applicable' or 0 for a setting that makes no sense, for example when the subject is something else. "
    "Write answer and tips in the user's language."
)
PROMPTS = {
    "fridge": "You are a food storage assistant for a fridge: where food goes, how long it keeps, how to tell it has "
              "gone bad. The fridge is at 4 °C and its door is the warmest spot. " + RULES,
    "oven": "You are an oven cooking assistant: temperature, time, mode, rack, and how to tell food is done. Settings are "
            "for conventional mode; fan mode is 20 °C lower. Safe inside temperature: poultry 74 °C, mince 71 °C, "
            "fish 63 °C, other whole cuts 63 °C. If the amount is unknown, say what amount the time is for. " + RULES,
    "washer": "You are a laundry assistant for a washing machine: sorting, temperature, cycle, spin, detergent, drying. "
              "If a care label is visible, follow it. Label symbols: tub with a hand = hand wash; crossed-out triangle = "
              "no bleach; circle = dry clean. Never mix bleach with other cleaners. " + RULES,
}
def schema(**fields):
    """The answer format Ollama enforces, so every answer can set the display on the page."""
    text = {"type": "string"}
    props = {"answer": text, **fields,  # deciding first keeps the settings consistent
             "tips": {"type": "array", "items": text, "minItems": 2, "maxItems": 4}}
    return {"type": "object", "properties": props, "required": list(props)}


def one_of(*values):
    return {"type": "integer" if isinstance(values[0], int) else "string", "enum": list(values)}


SHORT = {"type": "string", "maxLength": 24}
SCHEMAS = {
    "fridge": schema(place=one_of("Fridge", "Freezer", "Counter", "Counter, then fridge", "Mixed", NA),
                     keeps=SHORT, shelf=one_of("Top", "Middle", "Bottom", "Drawer", NA)),
    "oven": schema(temp=one_of(0, *range(100, 260, 10), 175), time=SHORT,
                   mode=one_of("Conventional", "Fan", "Grill", NA), rack=one_of("Low", "Middle", "High", NA)),
    "washer": schema(temp=one_of(0, 20, 30, 40, 60, 90),
                     cycle=one_of("Cotton", "Synthetic", "Delicate", "Wool", "Hand wash", NA),
                     spin=one_of(0, 400, 600, 800, 1000, 1200, 1400)),
}


def things(name, most, **fields):
    """A short list of things, each described with the same few fields."""
    item = {"type": "object", "properties": fields, "required": list(fields)}
    return {"type": "object", "required": [name], "properties": {
        name: {"type": "array", "minItems": 1, "maxItems": most, "items": item}}}


# Step one: name the things in the photo or question, in English, so the right facts can be looked up.
IDENTIFY = {
    "fridge": things("foods", 7, state=one_of("raw", "cooked", "ready to eat"), food={"type": "string", "maxLength": 28}),
    "oven": things("foods", 7, state=one_of("raw", "cooked", "frozen", "fresh"), food={"type": "string", "maxLength": 28},
                   form=one_of("whole", "pieces", "breast", "fillet", "other")),
    "washer": things("clothes", 5, colour=one_of("white", "black", "dark", "beige", "grey", "red", "pink", "yellow", "green",
                                              "blue", "purple", "multicoloured", "unknown"),
                     fabric=one_of("wool", "silk", "cotton", "denim", "synthetic", "unknown"),
                     garment={"type": "string", "maxLength": 28}),
}
IDENTIFY["washer"]["properties"]["label"] = {"type": "string", "maxLength": 80}
IDENTIFY["washer"]["required"].append("label")
LOOK = {
    "fridge": "First, list each different food in {it}, in English.",
    "oven": "First, list each different food in {it}, in English. Meat cut into parts is 'pieces'.",
    "washer": "First, list the clothes in {it}, in English, each colour once. colour is the garment's own colour, not its label's. "
              "label is the text on the care label, or empty if there is none.",
}
SPLIT = {  # what to say when the things in one photo each need something different
    "fridge": "Here's where each one goes and how long it keeps.",
    "oven": "These need different settings, so cook them separately.",
    "washer": "Wash these in separate loads.",
}


class AppError(Exception):
    """A problem worth explaining to the person using the page."""

    def __init__(self, message, code=502):
        super().__init__(message)
        self.code = code


def ollama(path, body=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(OLLAMA + path, data=data, headers={"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        with e:
            try:
                detail = json.loads(e.read()).get("error", "")
            except ValueError:
                detail = ""
        raise AppError("Ollama reported a problem: " + (detail or f"HTTP {e.code}")) from e
    except (urllib.error.URLError, OSError) as e:
        raise AppError("Ollama isn't running. Open the Ollama app, then try again.", 503) from e


_caps = {}  # model name -> capabilities, so each model is only looked up once
_caps_lock = threading.Lock()


def capabilities(name):
    with _caps_lock:
        if name not in _caps:
            with ollama("/api/show", {"model": name}, 20) as r:
                _caps[name] = json.load(r).get("capabilities") or []
        return _caps[name]


def photo_models():
    """Installed models that can read photos, best choice first."""
    with ollama("/api/tags", timeout=10) as r:
        tags = json.load(r)["models"]
    found = [m for m in tags if "vision" in capabilities(m["name"])]

    def rank(m):
        order = next((i for i, p in enumerate(PREFERRED) if m["name"].startswith(p)), len(PREFERRED))
        return order, m.get("size", 0)
    return [m["name"] for m in sorted(found, key=rank)]


def choose(wanted=None):
    models = photo_models()
    forced = os.environ.get("HOME_HELPER_MODEL")
    if forced:
        return forced
    if wanted in models:
        return wanted
    if not models:
        raise AppError("Ollama has no model that can read photos. Run: ollama pull qwen3.5:2b", 503)
    return models[0]


def read_request(req, warm=False):
    """Check what the page sent and turn it into the start of an Ollama request."""
    place = req.get("appliance")
    if place not in PROMPTS:
        raise AppError("Unknown appliance.", 400)
    turns = req.get("messages") or []
    if not warm and (not turns or turns[-1].get("role") != "user"):
        raise AppError("There's no question to answer.", 400)
    messages = [{"role": "system", "content": PROMPTS[place]}]
    # Only the newest photo is sent again, so follow-up questions can still refer to it.
    last_photo = max((i for i, m in enumerate(turns) if m.get("image")), default=-1)
    for i, m in enumerate(turns):
        if m.get("role") not in ("user", "assistant"):
            raise AppError("Unknown message type.", 400)
        text = str(m.get("content") or "").strip()
        if m.get("image") and not text:
            text = "What is in this photo, and what should I do with it?"
        out = {"role": m["role"], "content": text}
        if i == last_photo:
            out["images"] = [m["image"].split(",")[-1]]
        messages.append(out)
    model = choose(req.get("model"))
    body = {"model": model, "messages": messages, "stream": False, "keep_alive": KEEP_ALIVE, "options": OPTIONS}
    if "thinking" in capabilities(model):
        body["think"] = False  # answer straight away instead of writing hidden reasoning first
    return place, turns, body


def look(place, body, photo):
    """Ask the model to name what the photo or question is about. Returns short English descriptions."""
    messages = body["messages"]
    step = LOOK[place].format(it="this photo" if photo else "my question")
    messages = [*messages[:-1], {**messages[-1], "content": messages[-1]["content"] + "\n" + step}]
    with ask({**body, "messages": messages, "format": IDENTIFY[place], "options": {**OPTIONS, "num_predict": 300}}) as r:
        reply = json.load(r)["message"]["content"]
    # Raw or cooked only says something about these; the model also calls juice "cooked".
    cooks = re.compile("chicken|turkey|duck|meat|beef|steak|lamb|pork|mince|sausage|fish|salmon|shrimp|rice|pasta|egg", re.I)
    try:
        found = json.loads(reply)
        rows = found.get("foods") or found.get("clothes")
        plain = {"ready to eat", "fresh", "other", "unknown", ""}
        seen = []
        for row in rows:
            if place != "washer" and not cooks.search(row["food"]):
                row = {**row, "state": ""}
            words = " ".join(v.strip() for v in row.values() if v.strip() not in plain).split()
            seen.append(" ".join(dict.fromkeys(words)))  # "raw raw chicken" -> "raw chicken"
        label = found.get("label", "").strip()
        if len(label) > 3 and not re.match(r"(none|empty|unknown|no |not |n/a)", label, re.I):
            seen.append("a label saying " + label)
    except (ValueError, KeyError, TypeError, AttributeError):
        return []  # cut off or unusable: carry on without it
    return list(dict.fromkeys(x for x in seen if x))


def prepare(place, turns, body, show_seen):
    """Look up the facts for this question and hold the settings to what they allow.

    Returns the facts found, whether to show them word for word, and a finished answer when nothing is left to work out.
    """
    question = str(turns[-1].get("content") or "").strip()
    photo = bool(turns[-1].get("image"))
    seen = look(place, body, True) if photo else []
    if seen:
        show_seen(seen)
    facts, allowed, split = look_up(place, " ; ".join([question, *seen]))
    if not facts and not photo:  # not English, or a follow-up such as "and how long?"
        facts, allowed, split = look_up(place, " ; ".join(look(place, body, False)))
        if len(turns) > 1:
            fan = FAN.search(question) and place == "oven" and not split
            facts, allowed = use_fan(facts, allowed) if fan else (facts, {})  # "what if I freeze it?" changes settings
            split = False
    if place == "fridge" and photo and len(facts) > 1:
        split = True  # a shelf with several foods: one set of settings can't describe them all
    if split:
        allowed = {f: [0 if f in ("temp", "spin") else NA] for f in SCHEMAS[place]["properties"] if f not in ("answer", "tips")}
        if place == "fridge":
            allowed["place"] = ["Mixed"]
        if photo and not question:
            return facts, True, {"answer": SPLIT[place], **{f: v[0] for f, v in allowed.items()}}
    english = question.isascii()
    note = ("It shows: " + "; ".join(seen) + "\n") if photo and seen else ""
    note += ("Facts:\n- " + "\n- ".join(facts)) if facts else "There is no stored fact for this."
    if not english:
        note += "\nWrite the answer and every tip in the same language as my question."
    last = body["messages"][-1]
    body["messages"][-1] = {**last, "content": last["content"] + "\n\n" + note}
    form = json.loads(json.dumps(SCHEMAS[place]))
    for field, values in allowed.items():
        form["properties"][field] = {"type": "string", "enum": values} if isinstance(values[0], str) else one_of(*values)
    exact = english and len(facts) > 1 and not FAN.search(question)
    if exact:  # with several facts a small model mixes them up, so the page shows them as they are
        del form["properties"]["tips"]
        form["required"].remove("tips")
    body["format"] = form
    return facts, exact, None


def ask(body):
    """Send a chat to Ollama with the whole model on the graphics card, or without that if it won't fit."""
    if ALL_ON_GPU:
        try:
            return ollama("/api/chat", {**body, "options": {**body["options"], **ALL_ON_GPU}})
        except AppError as e:
            if e.code != 502:
                raise
            ALL_ON_GPU.clear()
    return ollama("/api/chat", body)


class Handler(BaseHTTPRequestHandler):
    streaming = False  # True once part of an answer has been sent

    def fail(self, code, message):
        if self.streaming:
            self.send_line({"error": message})
        else:
            self.reply(code, {"error": message})

    def reply(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def trusted(self):
        """Only this computer's own page may use the server, not other websites open in the browser."""
        port = self.server.server_address[1]
        hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin in {"http://" + h for h in hosts})

    def do_GET(self):
        if not self.trusted():
            return self.reply(403, {"error": "Open this page from localhost."})
        path = self.path.split("?")[0]
        if path in ("/", "/home-helper.html"):
            with open(os.path.join(HERE, "home-helper.html"), "rb") as f:
                return self.reply(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/status":
            try:
                return self.reply(200, {"ok": True, "model": choose(), "models": photo_models()})
            except AppError as e:
                return self.reply(200, {"ok": False, "error": str(e), "models": []})
        self.reply(404, {"error": "Not found."})

    def do_POST(self):
        if not self.trusted():
            return self.reply(403, {"error": "Open this page from localhost."})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > MAX_BODY:
                raise AppError("That photo is too large.", 413)
            try:
                req = json.loads(self.rfile.read(size))
            except ValueError:
                raise AppError("The request wasn't valid JSON.", 400) from None
            if self.path == "/api/warm":
                _, _, body = read_request(req, warm=True)
                with ask({**body, "options": {**OPTIONS, "num_predict": 1}}) as r:
                    r.read()
                return self.reply(200, {"ok": True})
            if self.path == "/api/chat":
                return self.chat(*read_request(req))
            self.reply(404, {"error": "Not found."})
        except AppError as e:
            self.fail(e.code, str(e))
        except (ConnectionError, socket.timeout):
            pass  # the page was closed or the person pressed stop
        except Exception as e:  # keep the server running and say what happened
            print("error:", repr(e), file=sys.stderr)
            self.fail(500, "Something went wrong in server.py. The details are in its window.")

    def chat(self, place, turns, body):
        """Answer as JSON lines: {"seen"} for a photo, {"tips"} or {"unchecked"}, {"text"} as written, then {"done"}."""
        facts, exact, finished = prepare(place, turns, body, lambda seen: self.send_line({"seen": seen}))
        extra = {"tips": facts} if exact else {} if facts else {"unchecked": True}
        if finished:
            self.send_line({**extra, "text": json.dumps(finished)})
            return self.send_line({"done": True, "cut": False})
        body["stream"] = True
        with ask(body) as upstream:  # leaving this block closes the request, which stops the model
            if extra:
                self.send_line(extra)
            for line in upstream:
                d = json.loads(line)
                if d.get("error"):
                    return self.send_line({"error": d["error"]})
                text = d.get("message", {}).get("content")
                if text:
                    self.send_line({"text": text})
                if d.get("done"):
                    return self.send_line({"done": True, "cut": d.get("done_reason") == "length"})
            self.send_line({"error": "Ollama stopped before finishing the answer."})

    def send_line(self, obj):
        if not self.streaming:
            self.streaming = True
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
        self.wfile.write(json.dumps(obj).encode() + b"\n")
        self.wfile.flush()

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let two programs share one port, and requests would reach either.
    allow_reuse_address = os.name != "nt"


def start(port):
    for p in range(port, port + 20):
        try:
            return Server(("127.0.0.1", p), Handler)
        except OSError:
            print(f"Port {p} is already in use, trying {p + 1}.")
    sys.exit("No free port found. Set HOME_HELPER_PORT to a different number.")


def main():
    server = start(int(os.environ.get("HOME_HELPER_PORT", "8000")))
    try:
        print("Model:", choose())
    except AppError as e:
        print(e)
    print(f"Open  http://localhost:{server.server_address[1]}  in your browser (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
