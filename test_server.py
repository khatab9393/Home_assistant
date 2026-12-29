"""Run:  python -m unittest      (uses a stand-in for Ollama, so no model is needed)"""
import json
import os
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import server
from facts import FACTS, look_up

MODELS = {"nomic-embed-text": ["embedding"], "qwen2.5:3b": ["completion"],
          "qwen2.5vl:7b": ["completion", "vision"], "qwen3.5:2b": ["completion", "vision", "thinking"]}


class FakeOllama(BaseHTTPRequestHandler):
    seen, mode, stopped = [], "ok", threading.Event()
    sees = '{"foods": [{"state": "raw", "food": "chicken", "form": "pieces"}]}'

    def out(self, obj, code=200):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())

    def do_GET(self):
        self.out({"models": [{"name": n, "size": 1} for n in MODELS]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            return self.out({"capabilities": MODELS[body["model"]]})
        FakeOllama.seen.append(body)
        if self.mode == "small card" and "num_gpu" in body["options"]:
            return self.out({"error": "unable to allocate CUDA0 buffer"}, 500)
        if self.mode == "fail":
            return self.out({"error": "out of memory"}, 500)
        if not body["stream"]:
            return self.out({"message": {"content": self.sees}, "done": True})
        self.send_response(200)
        self.end_headers()
        try:
            for i in range(200 if self.mode == "long" else 3):
                self.wfile.write(json.dumps({"message": {"content": f"w{i} "}}).encode() + b"\n")
                self.wfile.flush()
                time.sleep(.02)
            self.wfile.write(b'{"message":{"content":""},"done":true,"done_reason":"stop"}\n')
        except ConnectionError:
            FakeOllama.stopped.set()

    def log_message(self, *a):
        pass


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        cls.app = server.Server(("127.0.0.1", 0), server.Handler)
        for s in (cls.fake, cls.app):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        server.OLLAMA = f"http://127.0.0.1:{cls.fake.server_address[1]}"
        cls.url = f"http://127.0.0.1:{cls.app.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        for s in (cls.fake, cls.app):
            s.shutdown()
            s.server_close()

    def setUp(self):
        gpu = mock.patch.object(server, "ALL_ON_GPU", {"num_gpu": 99})
        gpu.start()
        self.addCleanup(gpu.stop)
        FakeOllama.seen.clear()
        FakeOllama.mode = "ok"
        FakeOllama.stopped.clear()

    def call(self, path, body=None, **headers):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def ask(self, *messages, **more):
        code, raw = self.call("/api/chat", {"appliance": "fridge", "messages": list(messages), **more})
        return code, [json.loads(x) for x in raw.splitlines()]

    def test_streams_words_then_done(self):
        code, lines = self.ask({"role": "user", "content": "milk?"})
        self.assertEqual(code, 200)
        self.assertEqual([x.get("text") for x in lines[:3]], ["w0 ", "w1 ", "w2 "])
        self.assertEqual(lines[-1], {"done": True, "cut": False})

    def test_one_small_photo_model_kept_loaded_without_thinking(self):
        self.ask({"role": "user", "content": "milk?"})
        body = FakeOllama.seen[-1]
        self.assertEqual(body["model"], "qwen3.5:2b")
        self.assertEqual(body["keep_alive"], server.KEEP_ALIVE)
        self.assertIs(body["think"], False)

    def test_follow_up_still_carries_the_photo(self):
        self.ask({"role": "user", "content": "", "image": "data:image/jpeg;base64,OLD"},
                 {"role": "assistant", "content": "Tomatoes."},
                 {"role": "user", "content": "this one", "image": "data:image/jpeg;base64,NEW"},
                 {"role": "assistant", "content": "Milk."},
                 {"role": "user", "content": "how long?"})
        images = [m.get("images") for m in FakeOllama.seen[-1]["messages"]]
        self.assertEqual(images, [None, None, None, ["NEW"], None, None])
        self.assertIn("NEW", str(FakeOllama.seen[-1]["messages"]))

    def test_warm_up_uses_the_same_context_size(self):
        self.assertEqual(self.call("/api/warm", {"appliance": "oven"})[0], 200)
        self.ask({"role": "user", "content": "milk"})
        warm, real = FakeOllama.seen
        self.assertEqual(warm["options"]["num_ctx"], real["options"]["num_ctx"])

    def test_falls_back_when_the_graphics_card_is_too_small(self):
        FakeOllama.mode = "small card"
        self.assertEqual(self.ask({"role": "user", "content": "milk"})[0], 200)
        self.assertEqual(["num_gpu" in b["options"] for b in FakeOllama.seen], [True, False])
        self.ask({"role": "user", "content": "milk"})
        self.assertEqual(len(FakeOllama.seen), 3)  # it doesn't try the big setting again

    def test_answers_must_follow_the_appliance_format(self):
        self.ask({"role": "user", "content": "x"})
        self.assertIn("shelf", FakeOllama.seen[-1]["format"]["required"])

    def test_photo_is_identified_first_then_gets_matching_facts(self):
        _, raw = self.call("/api/chat", {"appliance": "oven", "messages": [{"role": "user", "content": "", "image": "x,PIC"}]})
        self.assertEqual(json.loads(raw.splitlines()[0]), {"seen": ["raw chicken pieces"]})
        final = FakeOllama.seen[-1]
        self.assertIn("35-45 min", final["messages"][-1]["content"])
        self.assertNotIn("60-75", final["messages"][-1]["content"])
        self.assertEqual(final["format"]["properties"]["temp"]["enum"], [200])

    def test_unreadable_photo_reply_still_gets_an_answer(self):
        with mock.patch.object(FakeOllama, "sees", '{"foods": [{"st'):
            code, lines = self.ask({"role": "user", "content": "", "image": "x,PIC"})
        self.assertEqual((code, lines[-1]["done"]), (200, True))

    def test_follow_up_gets_facts_without_fixing_settings(self):
        self.ask({"role": "user", "content": "raw chicken"}, {"role": "assistant", "content": "{}"},
                 {"role": "user", "content": "and if I freeze it?"})
        body = FakeOllama.seen[-1]
        self.assertIn("Raw poultry", body["messages"][-1]["content"])
        self.assertGreater(len(body["format"]["properties"]["place"]["enum"]), 1)

    def test_fan_mode_follow_up_lowers_the_temperature(self):
        self.ask({"role": "user", "content": "chicken pieces"}, {"role": "assistant", "content": "{}"},
                 {"role": "user", "content": "And if I use fan mode?"}, appliance="oven")
        form = FakeOllama.seen[-1]["format"]["properties"]
        self.assertEqual((form["temp"]["enum"], form["mode"]["enum"]), ([180], ["Fan"]))

    def test_other_languages_get_the_same_facts(self):
        self.ask({"role": "user", "content": "كم يوم يبقى الدجاج النيء؟"})
        final = FakeOllama.seen[-1]
        self.assertIn("Raw poultry: 1-2 days", final["messages"][-1]["content"])
        self.assertEqual(final["format"]["properties"]["shelf"]["enum"], ["Bottom"])
        self.assertIn("tips", final["format"]["required"])  # written by the model, in that language

    def test_says_when_there_is_no_checked_fact(self):
        with mock.patch.object(FakeOllama, "sees", '{"foods": [{"state": "raw", "food": "durian"}]}'):
            self.assertEqual(self.ask({"role": "user", "content": "durian"})[1][0], {"unchecked": True})
        self.assertNotIn({"unchecked": True}, self.ask({"role": "user", "content": "milk"})[1])

    def test_failure_halfway_is_reported_inside_the_answer(self):
        real = server.ask

        def fail_second(body):
            if body["stream"]:
                raise server.AppError("out of memory")
            return real(body)
        with mock.patch.object(server, "ask", fail_second):
            code, raw = self.call("/api/chat", {"appliance": "oven", "messages": [{"role": "user", "content": "", "image": "x,P"}]})
        self.assertEqual([json.loads(x) for x in raw.splitlines()], [{"seen": ["raw chicken pieces"]}, {"error": "out of memory"}])

    def test_a_missing_label_is_not_reported(self):
        shirt = {"colour": "black", "fabric": "unknown", "garment": "shirt"}
        for label, seen in (("none", ["black shirt"]), ("100% wool", ["black shirt", "a label saying 100% wool"])):
            with mock.patch.object(FakeOllama, "sees", json.dumps({"clothes": [shirt], "label": label})):
                _, raw = self.call("/api/chat", {"appliance": "washer", "messages": [{"role": "user", "image": "x,P"}]})
            self.assertEqual(json.loads(raw.splitlines()[0]), {"seen": seen})

    def test_several_foods_show_the_facts_word_for_word(self):
        with mock.patch.object(FakeOllama, "sees", json.dumps({"foods": [
                {"food": "mango", "state": "ready to eat"}, {"food": "raspberries", "state": "ready to eat"}]})):
            _, lines = self.ask({"role": "user", "content": "", "image": "x,PIC"})
        self.assertEqual(lines[0], {"seen": ["mango", "raspberries"]})
        self.assertEqual(len(lines[1]["tips"]), 2)
        self.assertEqual(json.loads(lines[1]["text"])["place"], "Mixed")
        self.assertEqual(len(FakeOllama.seen), 1)  # nothing left for the model to work out

    def test_choosing_a_model(self):
        self.ask({"role": "user", "content": "x"}, model="qwen2.5vl:7b")
        self.assertEqual(FakeOllama.seen[-1]["model"], "qwen2.5vl:7b")
        self.ask({"role": "user", "content": "x"}, model="not-installed")
        self.assertEqual(FakeOllama.seen[-1]["model"], "qwen3.5:2b")
        with mock.patch.dict(os.environ, HOME_HELPER_MODEL="mine"), \
                mock.patch.dict(MODELS, mine=["completion", "vision"]):
            self.ask({"role": "user", "content": "x"})
        self.assertEqual(FakeOllama.seen[-1]["model"], "mine")

    def test_ollama_error_is_an_error_not_an_answer(self):
        FakeOllama.mode = "fail"
        code, lines = self.ask({"role": "user", "content": "x"})
        self.assertEqual(code, 502)
        self.assertIn("out of memory", lines[0]["error"])

    def test_ollama_not_running(self):
        with mock.patch.object(server, "OLLAMA", "http://127.0.0.1:9"):
            code, lines = self.ask({"role": "user", "content": "x"})
            self.assertEqual(code, 503)
            self.assertIn("isn't running", lines[0]["error"])
            self.assertFalse(json.loads(self.call("/api/status")[1])["ok"])

    def test_bad_requests(self):
        self.assertEqual(self.ask()[0], 400)
        self.assertEqual(self.ask({"role": "system", "content": "x"})[0], 400)
        self.assertEqual(self.call("/api/chat", {"appliance": "toaster"})[0], 400)
        self.assertEqual(self.call("/nope")[0], 404)

    def test_other_websites_are_refused(self):
        self.assertEqual(self.call("/api/chat", {}, Origin="https://example.com")[0], 403)
        self.assertEqual(self.call("/", Host="evil.example")[0], 403)
        self.assertEqual(self.call("/api/status", Origin=self.url)[0], 200)

    def test_closing_the_page_stops_the_model(self):
        FakeOllama.mode = "long"
        req = urllib.request.Request(self.url + "/api/chat", data=json.dumps(
            {"appliance": "oven", "messages": [{"role": "user", "content": "x"}]}).encode())
        r = urllib.request.urlopen(req, timeout=10)
        r.readline()
        r.close()
        self.assertTrue(FakeOllama.stopped.wait(5))

    def test_a_taken_port_is_skipped(self):
        taken = self.app.server_address[1]
        with mock.patch("builtins.print"):
            s = server.start(taken)
        self.addCleanup(s.server_close)
        self.assertNotEqual(s.server_address[1], taken)


class FactsTest(unittest.TestCase):
    def check(self, appliance, text, count, **settings):
        facts, allowed, _ = look_up(appliance, text)
        self.assertEqual(len(facts), count, f"{text}: {facts}")
        for k, v in settings.items():
            self.assertEqual(allowed.get(k), v, text)

    def test_matching(self):
        self.check("fridge", "How long does raw chicken last?", 1, place=["Fridge"], shelf=["Bottom"])
        self.check("fridge", "cooked chicken", 1, shelf=["Middle"])
        self.check("fridge", "uncooked chicken", 1, shelf=["Bottom"])
        self.check("fridge", "strawberries", 1, shelf=["Drawer"])  # not "raw"
        self.assertIn("Eggplant", look_up("fridge", "eggplant")[0][0])  # not "egg"
        self.check("fridge", "what is the price", 0)               # not "rice"
        self.check("fridge", "mangoes ; limes ; raspberries", 3, shelf=["Drawer"])
        self.assertTrue(look_up("fridge", "mangoes ; limes")[2])
        self.assertFalse(look_up("fridge", "limes ; raspberries")[2])
        self.check("oven", "Whole chicken, 1.5 kg", 1, temp=[200])
        self.check("oven", "chicken breast", 1)
        self.check("oven", "salmon in fan mode", 2, temp=[180], mode=["Fan"])
        self.check("oven", "grilled salmon", 1)
        self.check("oven", "salmon on the grill", 1, temp=None)    # not covered by the facts
        self.check("washer", "White cotton towels", 2, temp=[60])
        self.check("washer", "black wool sweater", 1, spin=[400], cycle=["Wool", "Hand wash"])
        self.check("washer", "wool ; a label saying hand wash with care", 1, cycle=["Hand wash"])
        self.check("washer", "black jeans", 2, temp=[30], spin=[800])
        self.check("washer", "white shirt and black shirt", 2, spin=None)

    def test_cooking_time_follows_the_weight(self):
        for question, time in (("Whole chicken, 1.5 kg", "60-75 min"), ("whole chicken 2 kg", "80-95 min"), ("Roast lamb, 2kg", "90 min"),
                               ("1500 g whole chicken", "60-75 min"), ("Two salmon fillets", "12-15 min"), ("chicken pieces", "35-45 min")):
            with self.subTest(question):
                facts, allowed, split = look_up("oven", question)
                self.assertEqual(allowed["time"], [time])
                self.assertIn(time, facts[0])
                self.assertNotIn("per extra", facts[0])
                self.assertFalse(split)
        for question in ("whole chicken", "roast beef", "frozen pizza", "salmon and roast potatoes"):  # no single right time
            with self.subTest(question):
                self.assertNotIn("time", look_up("oven", question)[1])

    def test_every_setting_is_one_the_page_can_show(self):
        for appliance, entries in FACTS.items():
            for _, _, settings, fact in entries:
                for field, values in settings.items():
                    allowed = server.SCHEMAS[appliance]["properties"][field]["enum"]
                    self.assertLessEqual(set(values), set(allowed), fact)


if __name__ == "__main__":
    unittest.main()
