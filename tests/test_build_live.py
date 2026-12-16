# AUF-20: Regressionstests für den Live-Bot – nur synthetische Daten, kein Netzabruf.
import importlib.util, json, os, unittest

spec = importlib.util.spec_from_file_location("bl", os.path.join(os.path.dirname(__file__), "..", "scripts", "build_live.py"))
bl = importlib.util.module_from_spec(spec); spec.loader.exec_module(bl)


def eintrag(titel, url, start, avail):
    return ('{"live":{"availFromDateTime":"%s"},"meta":{"title":"%s","broadcastedOnDateTime":"%s"},'
            '"pluginData":{"sharing@web":{"link":"%s$params$"}}}' % (avail, titel, start, url))


SEITE = "<html>" + "".join([
    eintrag("3. Liga live hören: Fortuna Köln gegen Hansa Rostock",
            "https://www1.wdr.de/sport/fussball/dritte-liga/audiostream-fortuna-koeln-gegen-hansa-rostock-3-liga-100.html",
            "2026-12-05T13:00:00+0000", "2026-12-05T12:40:00Z"),
    eintrag("3. Liga live hören: Fortuna Köln gegen Hansa Rostock",
            "https://www.ndr.de/radiomv/sendungen/hansa/fortuna-koeln-gegen-hansa-rostock,audiostream-fortuna-koeln-gegen-hansa-rostock-100.html",
            "2026-12-05T13:00:00+0000", "2026-12-05T12:45:00Z"),
    eintrag("3. Liga live hören: Hansa Rostock gegen SC Verl",
            "https://www.ndr.de/radiomv/sendungen/hansa/hansa-rostock-gegen-sc-verl,audiostream-hansa-rostock-gegen-sc-verl-100.html",
            "2026-12-13T18:30:00+0000", "2026-12-13T18:15:00Z"),
    eintrag("3. Liga live : Hansa Rostock gegen Preußen Münster",
            "https://www.ndr.de/sport/fussball/dritteliga/hansa-rostock-gegen-preussen-muenster,livestream-hansa-rostock-preussen-muenster-100.html",
            "2026-12-19T13:00:00+0000", "2026-12-19T12:55:00Z"),
    eintrag("3. Liga live : 1860 München gegen Hansa Rostock",
            "https://www.br.de/sport/fussball/3-liga/livestream-1860-muenchen-gegen-hansa-rostock-100.html",
            "2026-10-03T12:00:00+0000", "2026-10-03T11:50:00Z"),
    eintrag("3. Liga live : SC Verl gegen Arminia Bielefeld", "https://www.wdr.de/x,livestream-verl-bielefeld-100.html",
            "2026-12-13T18:30:00+0000", "2026-12-13T18:25:00Z"),
]) + "</html>"


def spiel(d, z, h, g):
    return {"datum": d, "zeit": z, "heim": h, "gast": g, "auswaerts": g == "Hansa", "wettbewerb": "3. Liga · x. Spieltag"}


class LiveBot(unittest.TestCase):
    def bau(self, alt=(), spiele=(), heute="2026-10-01"):
        return bl.merge(list(alt), list(spiele), bl.sportschau(SEITE), heute)

    def finde(self, out, d):
        return next(x for x in out if x["datum"] == d)

    def test_fortuna_wdr_ndr_magenta(self):
        x = self.finde(self.bau(), "2026-12-05")
        namen = [a["name"] for a in x["audio"]]
        self.assertIn("WDR Audio", namen); self.assertIn("NDR 1 Radio MV", namen)
        self.assertTrue(all("audiostream" in a["url"] for a in x["audio"] if a["name"] != "Hansa-Fanradio"))
        self.assertEqual([t["name"] for t in x["tv"] if t["art"] == "pay"], ["MagentaSport"])
        self.assertTrue(x["auswaerts"]); self.assertEqual(x["zeit"], "14:00")
        self.assertEqual(x["streamStart"], "2026-12-05T13:40+01:00")

    def test_verl_und_muenster_ndr(self):
        out = self.bau()
        verl = self.finde(out, "2026-12-13")
        self.assertEqual(verl["gast"], "SC Verl")
        self.assertTrue(any("sc-verl" in a["url"] for a in verl["audio"]))
        self.assertFalse(any("bielefeld" in json.dumps(x) for x in out), "fremdes Spiel am selben Tag darf nicht auftauchen")
        m = self.finde(out, "2026-12-19")
        self.assertEqual(m["tv"][0]["name"], "NDR"); self.assertIn("livestream", m["tv"][0]["url"])
        self.assertNotIn("tvOffen", m)

    def test_direktlink_ersetzt_geplante_mediathek(self):
        alt = [{**spiel("2026-12-19", "14:00", "Hansa", "SC Preußen Münster"),
                "tv": [{"name": "NDR", "art": "free", "geplant": True, "url": "https://www.ardmediathek.de/"}], "stream": [], "audio": []}]
        m = self.finde(self.bau(alt), "2026-12-19")
        ndr = [t for t in m["tv"] if t["name"] == "NDR"]
        self.assertEqual(len(ndr), 1); self.assertNotIn("geplant", ndr[0]); self.assertIn("livestream", ndr[0]["url"])

    def test_br_auswaertsspiel(self):
        x = self.finde(self.bau(), "2026-10-03")
        self.assertEqual((x["heim"], x["gast"], x["tv"][0]["name"]), ("1860 München", "Hansa", "BR"))

    def test_hansatv_landespokal_bleibt_und_fanradio_offiziell(self):
        alt = [{"datum": "2026-11-18", "zeit": "18:00", "heim": "SV Gützkow", "gast": "Hansa", "wettbewerb": "Landespokal MV",
                "tv": [], "stream": [{"name": "Hansa.TV", "url": "https://www.youtube.com/@hansatv/live"}],
                "audio": [{"name": "Hansa-Fanradio", "kurz": "Fanradio", "url": "https://www.radio.de/s/hansa-fanradio"}]}]
        x = self.finde(self.bau(alt, heute="2026-11-01"), "2026-11-18")
        self.assertEqual(x["stream"][0]["name"], "Hansa.TV")
        self.assertFalse(any(t["name"] == "MagentaSport" for t in x["tv"]), "Landespokal läuft nicht bei MagentaSport")
        self.assertEqual([a["url"] for a in x["audio"]], ["https://www.fch.de/news-media/fanradio-podcast.html"])

    def test_vergangenes_faellt_raus_und_nur_https(self):
        alt = [{**spiel("2026-09-01", "14:00", "Hansa", "VfB Stuttgart II"), "tv": [], "stream": [], "audio": []},
               {**spiel("2026-12-20", "14:00", "Hansa", "Testgegner"), "tv": [{"name": "X", "art": "free", "url": "javascript:alert(1)"}], "stream": [], "audio": []}]
        out = bl.merge(alt, [], [], "2026-12-16")
        self.assertEqual([x["datum"] for x in out], ["2026-12-20"])
        self.assertFalse(any(t["name"] == "X" for t in out[0]["tv"]))

    def test_openligadb_heim_und_auswaerts(self):
        raw = json.dumps([
            {"matchDateTime": "2026-12-19T14:00:00", "group": {"groupName": "18. Spieltag"},
             "team1": {"teamId": 102, "teamName": "FC Hansa Rostock"}, "team2": {"teamId": 1, "teamName": "SC Preußen Münster"}},
            {"matchDateTime": "2027-01-24T13:30:00", "group": {"groupName": "19. Spieltag"},
             "team1": {"teamId": 5, "teamName": "TSG Hoffenheim II"}, "team2": {"teamId": 102, "teamName": "FC Hansa Rostock"}},
            {"matchDateTime": "2026-12-19T14:00:00", "team1": {"teamId": 7, "teamName": "A"}, "team2": {"teamId": 8, "teamName": "B"}}])
        s = bl.openliga(raw, "2026-12-16", "2027-01-30")
        self.assertEqual([(x["heim"], x["gast"], x["auswaerts"]) for x in s],
                         [("Hansa", "SC Preußen Münster", False), ("TSG Hoffenheim II", "Hansa", True)])


# Zweite Quelle: ARD-Programm (synthetisch, Aufbau wie programm-api.ard.de)
def sendung(start, ende, titel, sub=""):
    return {"broadcastedOn": start, "broadcastEnd": ende, "title": titel, "subline": sub}


PROGRAMM_1219 = json.dumps({"channels": [
    {"id": "ndr", "crid": "Tk5EUg", "timeSlots": [[sendung("2026-12-19T14:00:00+01:00", "2026-12-19T16:00:00+01:00",
                                                         "Sportclub live - 3. Liga: Hansa Rostock - Preußen Münster")]]},
    {"id": "mdr", "crid": "TURS", "timeSlots": [[sendung("2026-12-19T14:00:00+01:00", "2026-12-19T14:45:00+01:00",
                                                         "Sport im Osten", "Fußball live: F.C. Hansa Rostock - SC Preußen Münster")]]},
    {"id": "radiobremen", "crid": "UkI", "timeSlots": [[sendung("2026-12-19T14:00:00+01:00", "2026-12-19T16:00:00+01:00",
                                                                "Sportclub live - 3. Liga: Hansa Rostock - Preußen Münster")]]},
    {"id": "wdr", "crid": "V0RS", "timeSlots": [[sendung("2026-12-19T13:55:00+01:00", "2026-12-19T16:00:00+01:00",
                                                         "Sport im Westen live: Fußball 3. Liga, MSV Duisburg - Alemannia Aachen")]]},
    {"id": "br", "crid": "QlI", "timeSlots": [[sendung("2026-12-19T23:15:00+01:00", "2026-12-19T23:45:00+01:00",
                                                       "Blickpunkt Sport", "Hansa Rostock - Preußen Münster (Zusammenfassung)")]]},
]})


class ZweiteQuelle(unittest.TestCase):
    def lauf(self, tv, programm=PROGRAMM_1219):
        alt = [{**spiel("2026-12-19", "14:00", "Hansa", "SC Preußen Münster"), "tv": tv, "stream": [], "audio": []}]
        out = bl.merge(alt, [], bl.sportschau(SEITE), "2026-12-16")
        out = bl.mit_programm(out, bl.ard_programm(programm))
        return next(x for x in out if x["datum"] == "2026-12-19" and "Münster" in x["gast"])["tv"]

    def test_mdr_kommt_aus_programm_ndr_direktlink_bleibt(self):
        tv = self.lauf([])
        self.assertEqual([t["name"] for t in tv], ["NDR", "MDR", "MagentaSport"])
        self.assertIn("livestream-hansa-rostock-preussen-muenster", tv[0]["url"], "sportschau-Direktlink hat Vorrang")
        self.assertEqual(tv[1]["url"], "https://www.ardmediathek.de/live/TURS")
        self.assertNotIn("geplant", tv[1])

    def test_falsches_geplant_fliegt_raus(self):
        tv = self.lauf([{"name": "WDR", "art": "free", "geplant": True, "url": "https://www.ardmediathek.de/"}])
        self.assertNotIn("WDR", [t["name"] for t in tv], "WDR zeigt zur Anstoßzeit Duisburg – Aachen")

    def test_geplant_wird_bestaetigt(self):
        tv = self.lauf([{"name": "MDR", "art": "free", "geplant": True, "url": "https://www.ardmediathek.de/", "allgemein": True}])
        mdr = [t for t in tv if t["name"] == "MDR"]
        self.assertEqual(len(mdr), 1)
        self.assertNotIn("geplant", mdr[0]); self.assertNotIn("allgemein", mdr[0])
        self.assertEqual(mdr[0]["url"], "https://www.ardmediathek.de/live/TURS")

    def test_zusammenfassung_am_abend_zaehlt_nicht(self):
        self.assertNotIn("BR", [t["name"] for t in self.lauf([])])

    def test_radio_bremen_doppelt_zu_ndr_entfaellt(self):
        self.assertNotIn("Radio Bremen", [t["name"] for t in self.lauf([])])

    def test_ohne_programm_bleibt_geplant(self):
        tv = self.lauf([{"name": "WDR", "art": "free", "geplant": True, "url": "https://www.ardmediathek.de/"}],
                       programm=json.dumps({"channels": []}))
        self.assertIn("WDR", [t["name"] for t in tv], "kein Programm für den Tag -> nichts entscheiden")

    def test_auswaertsspiel_br(self):
        prog = json.dumps({"channels": [{"id": "br", "crid": "QlI", "timeSlots": [[sendung(
            "2027-01-16T13:55:00+01:00", "2027-01-16T16:00:00+01:00", "Blickpunkt Sport live", "3. Liga: FC Ingolstadt 04 - Hansa Rostock")]]}]})
        alt = [{**spiel("2027-01-16", "14:00", "FC Ingolstadt 04", "Hansa"), "tv": [], "stream": [], "audio": []}]
        x = bl.mit_programm(bl.merge(alt, [], [], "2027-01-10"), bl.ard_programm(prog))[0]
        self.assertEqual([t["name"] for t in x["tv"]][:1], ["BR"])
        self.assertNotIn("tvOffen", x)

    def test_anderer_gegner_zaehlt_nicht(self):
        prog = json.dumps({"channels": [{"id": "ndr", "crid": "Tk5EUg", "timeSlots": [[sendung(
            "2026-12-19T14:00:00+01:00", "2026-12-19T16:00:00+01:00", "Sportclub live", "Hansa Rostock II - Lübeck")]]}]})
        self.assertEqual([t["name"] for t in self.lauf([], prog)], ["NDR", "MagentaSport"],
                         "NDR nur über den sportschau-Direktlink, nicht über die falsche Sendung")


if __name__ == "__main__":
    unittest.main()
