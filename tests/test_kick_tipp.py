# Kick-Tipp-Automatik im Push-Bot – ohne Netz, mit Datei-Quelle.
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import push_bot as pb

ANSTOSS = 1797685200000  # 19.12.2026 14:00 Berlin
STUNDE = 3600000


class KickTipp(unittest.TestCase):
    def quelle(self, daten):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(daten, f); f.close()
        return pb.DateiQuelle(f.name)

    def test_oeffnet_runde_fuers_naechste_spiel(self):
        q = self.quelle({})
        getan = pb.kick_auto(q, {"next": {"id": "g1", "kickoff": ANSTOSS}, "done": []}, jetzt_ms=ANSTOSS - 48 * STUNDE)
        self.assertEqual(q.get("kickRounds", "g1"), {"season": "2026/27", "kickoff": ANSTOSS})
        self.assertEqual(len(getan), 1)

    def test_keine_runde_nach_anpfiff(self):
        q = self.quelle({})
        pb.kick_auto(q, {"next": {"id": "g1", "kickoff": ANSTOSS}, "done": []}, jetzt_ms=ANSTOSS + 1)
        self.assertIsNone(q.get("kickRounds", "g1"))

    def test_verlegter_anstoss_wird_angepasst(self):
        q = self.quelle({"kickRounds": {"g1": {"season": "2026/27", "kickoff": ANSTOSS}}})
        pb.kick_auto(q, {"next": {"id": "g1", "kickoff": ANSTOSS + 2 * STUNDE}, "done": []}, jetzt_ms=ANSTOSS - STUNDE)
        self.assertEqual(q.get("kickRounds", "g1")["kickoff"], ANSTOSS + 2 * STUNDE)
        self.assertEqual(q.get("kickRounds", "g1")["season"], "2026/27")

    def test_wertet_endstand_und_korrigiert(self):
        q = self.quelle({"kickRounds": {"g1": {"season": "2026/27", "kickoff": ANSTOSS}}})
        pb.kick_auto(q, {"next": None, "done": [{"id": "g1", "home": 2, "away": 1}]}, jetzt_ms=ANSTOSS + 2 * STUNDE)
        r = q.get("kickRounds", "g1")["result"]
        self.assertEqual((r["home"], r["away"]), (2, 1))
        self.assertIsInstance(r["updatedAt"], int)
        # gleicher Stand: nichts tun
        self.assertEqual(pb.kick_auto(q, {"next": None, "done": [{"id": "g1", "home": 2, "away": 1}]}, jetzt_ms=ANSTOSS + 3 * STUNDE), [])
        # OpenLigaDB bessert nach
        pb.kick_auto(q, {"next": None, "done": [{"id": "g1", "home": 2, "away": 2}]}, jetzt_ms=ANSTOSS + 4 * STUNDE)
        self.assertEqual(q.get("kickRounds", "g1")["result"]["away"], 2)

    def test_ohne_runde_oder_vor_anpfiff_keine_wertung(self):
        q = self.quelle({"kickRounds": {"g1": {"season": "2026/27", "kickoff": ANSTOSS}}})
        pb.kick_auto(q, {"next": None, "done": [{"id": "g1", "home": 1, "away": 0}, {"id": "g9", "home": 3, "away": 0}]},
                     jetzt_ms=ANSTOSS - STUNDE)
        self.assertNotIn("result", q.get("kickRounds", "g1"))
        self.assertIsNone(q.get("kickRounds", "g9"))

    def test_saison(self):
        self.assertEqual(pb.saison(ANSTOSS), "2026/27")
        self.assertEqual(pb.saison(1778938200000), "2025/26")  # Mai 2026


if __name__ == "__main__":
    unittest.main()
