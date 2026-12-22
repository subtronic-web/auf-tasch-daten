# Push-Statistik und Fehleralarm – ohne Netz, mit Datei-Quelle.
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import push_bot as pb


class PushStatistik(unittest.TestCase):
    def quelle(self, daten):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(daten, f); f.close()
        return pb.DateiQuelle(f.name)

    def test_zaehlen(self):
        z = {"sent": 0, "ok": 0, "fail": 0, "byType": {}}
        pb.zaehlen(z, [{"cat": "karte", "n": 1}, {"cat": "chat", "n": 2}], "ok")
        pb.zaehlen(z, [{"cat": "anstoss"}], "fehler")
        self.assertEqual((z["sent"], z["ok"], z["fail"]), (2, 1, 1))
        self.assertEqual(z["byType"], {"Karte frei": 1, "Chat": 2})

    def test_statistik_addiert_und_ohne_namen(self):
        q = self.quelle({"pushStats": {"2026-12-14": {"sent": 3, "ok": 3, "fail": 0, "byType": {"Chat": 3}}}})
        pb.statistik_schreiben(q, "2026-12-14", {"sent": 2, "ok": 1, "fail": 1, "byType": {"Chat": 1}})
        d = q.get("pushStats", "2026-12-14")
        self.assertEqual((d["sent"], d["ok"], d["fail"], d["byType"]["Chat"]), (5, 4, 1, 4))
        self.assertNotIn("uid", json.dumps(d))

    def test_alarm_nur_admin_und_einmal(self):
        gesendet = []
        q = self.quelle({
            "users": {"a": {"name": "Admin A", "role": "admin"}, "b": {"name": "Person B", "role": "dk"}},
            "statsErrors": {"x1": {"date": "2026-12-14", "code": "version", "count": 3}, "x2": {"date": "2026-12-14", "code": "version", "count": 2},
                            "x3": {"date": "2026-12-14", "code": "net", "count": 1}, "x4": {"date": "2026-12-13", "code": "js", "count": 9}}})
        subs = {"s1": {"uid": "a", "sub": {"endpoint": "https://fcm.googleapis.com/x"}}, "s2": {"uid": "b", "sub": {"endpoint": "https://fcm.googleapis.com/y"}}}
        users = q.all("users")
        neu = pb.fehler_alarm(q, subs, users, "k", "2026-12-14", lambda sub, m, p: gesendet.append((sub["endpoint"], m)) or "ok")
        self.assertEqual(neu, ["version"])
        self.assertEqual(len(gesendet), 1)
        self.assertTrue(gesendet[0][0].endswith("/x"))
        self.assertIn("5×", gesendet[0][1]["body"])
        self.assertEqual(gesendet[0][1]["a"], "statistik")
        self.assertEqual(pb.fehler_alarm(q, subs, users, "k", "2026-12-14", lambda *a: gesendet.append(a) or "ok"), [])
        self.assertEqual(len(gesendet), 1)


if __name__ == "__main__":
    unittest.main()
