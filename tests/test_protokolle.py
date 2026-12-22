"""Dieses Repository ist öffentlich: Protokolle des Push-Bots dürfen keine persönlichen Daten enthalten. Nur erfundene Daten."""
import ast, contextlib, io, json, os, sys, tempfile, unittest
W = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(W, "scripts"))
import push_bot


class Quelle:
    def __init__(self, d): self.d = d
    def get(self, c, i): return self.d.get(c, {}).get(i)
    def all(self, c): return dict(self.d.get(c, {}))
    def set(self, c, i, x, merge=False): self.d.setdefault(c, {})[i] = x


class Seite:
    def __init__(self, r): self.r = r
    def evaluate(self, *_): return self.r


class Protokolle(unittest.TestCase):
    def test_log_nennt_keine_namen_titel_oder_fehlertexte(self):
        baum = ast.parse(open(os.path.join(W, "scripts", "push_bot.py"), encoding="utf-8").read())
        verboten = {"name", "sid", "u", "s", "r", "rows", "sub", "users", "text", "fehler"}
        for k in ast.walk(baum):
            if not (isinstance(k, ast.Call) and getattr(k.func, "id", "") == "log"):
                continue
            for arg in k.args:
                erlaubt = {id(x) for c in ast.walk(arg) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "len" for x in ast.walk(c)}
                for x in ast.walk(arg):
                    if isinstance(x, ast.Name) and x.id in verboten and id(x) not in erlaubt:
                        zeile = ast.get_source_segment(open(os.path.join(W, "scripts", "push_bot.py"), encoding="utf-8").read(), k)
                        if x.id == "r" and 'r[\'mail\'] else' in zeile: continue      # nur ja/nein
                        if x.id == "text" and "Fehleralarm" in zeile: continue        # nur Fehlerarten und Zahlen
                        self.fail(f"Zeile {k.lineno}: log() gibt „{x.id}“ aus: {zeile[:120]}")
                    if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "str":
                        self.fail(f"Zeile {k.lineno}: log() gibt einen Rohtext aus")

    def test_testpush_verraet_weder_namen_noch_kennung(self):
        q = Quelle({"users": {"a": {"name": "Erfundene Person"}}, "push": {"geheime-kennung": {"uid": "a", "sub": {}}}, "config": {}})
        alt, push_bot.vapid = push_bot.vapid, lambda q: ("p", "q")
        aus = io.StringIO()
        try:
            with contextlib.redirect_stdout(aus):
                push_bot.testpush(q, "erfundene", sender=lambda *a: "ok")
                push_bot.testpush(q, "Niemand", sender=lambda *a: "ok")
        finally:
            push_bot.vapid = alt
        self.assertIn("Test an Handy 1: ok", aus.getvalue())
        for x in ("Erfundene", "geheime", "Niemand"):
            self.assertNotIn(x, aus.getvalue())

    def test_fehlerart_ohne_inhalt(self):
        try:
            raise ValueError("Erfundene Person hat Karte genommen")
        except ValueError as e:
            t = push_bot.fehlerart(e)
        self.assertTrue(t.startswith("ValueError (")); self.assertNotIn("Erfundene", t)

    def test_empfaenger_kommt_aus_der_ereignisdatei(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"inputs": {"test_an": " Kalle "}}, f)
        alt = os.environ.get("GITHUB_EVENT_PATH"); os.environ["GITHUB_EVENT_PATH"] = f.name
        try: self.assertEqual(push_bot.test_empfaenger(), "Kalle")
        finally:
            os.unlink(f.name)
            if alt is None: del os.environ["GITHUB_EVENT_PATH"]
            else: os.environ["GITHUB_EVENT_PATH"] = alt
        self.assertNotIn("TESTPUSH", open(os.path.join(W, ".github/workflows/push.yml"), encoding="utf-8").read())

    def test_runde_wird_einmalig_uebernommen(self):
        r = {"owners": ["Anna", "Ben "], "seats": [{"o": "Anna", "r": 1, "s": 2}], "mail": "a@example.org"}
        q, aus = Quelle({}), io.StringIO()
        with contextlib.redirect_stdout(aus):
            self.assertTrue(push_bot.runde_sichern(q, Seite(dict(r))))
            self.assertFalse(push_bot.runde_sichern(q, Seite({"owners": ["X"], "seats": [1], "mail": ""})))
        self.assertEqual(q.d["config"]["runde"]["namen"], ["anna", "ben"])
        self.assertEqual(q.d["config"]["runde"]["owners"][0], "Anna")
        for x in ("Anna", "Ben", "example.org"):
            self.assertNotIn(x, aus.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(push_bot.runde_sichern(Quelle({}), Seite(None)))


if __name__ == "__main__":
    unittest.main()
