#!/usr/bin/env python3
"""Auf Tasch: baut live.json – wo kann ich das nächste Hansa-Spiel sehen oder hören? (AUF-20)

Quellen (alle ohne Zugangsschlüssel, kostenlos):
  - OpenLigaDB 3. Liga: alle Hansa-Spiele (Heim und Auswärts) der nächsten 14 Tage mit Anstoß
  - sportschau.de/streams: Live-Video- und Audiostreams der ARD-Sender (NDR, WDR, BR, MDR, ...)
    mit Direktlink zum Spiel und Sendebeginn
  - ARD-Programm (programm-api.ard.de, ca. 6 Tage voraus): offizielles Fernsehprogramm aller ARD-Sender.
    Zweite Quelle für Free-TV: Ein Sender wird nur eingetragen, wenn er das Spiel zur Anstoßzeit wirklich
    im Programm hat (Link: Livestream des Senders in der ARD-Mediathek). Ein von Hand „geplant“
    eingetragener Sender, dessen Programm zur Anstoßzeit etwas anderes zeigt, fliegt raus.
  - fest: MagentaSport (Pay-TV, alle 380 Spiele der 3. Liga) und das offizielle Hansa-Fanradio (fch.de)

Von Hand Eingetragenes (z. B. Landespokal mit Hansa.TV-Stream) bleibt erhalten und wird ergänzt.
Fällt eine Quelle aus, laufen die anderen weiter. Liefert keine Quelle etwas, bleibt live.json
unverändert – der alte Zeitstempel löst dann in der App den Hinweis „evtl. nicht mehr aktuell“ aus.

Aufruf: python3 scripts/build_live.py live.json [streams.html] [openligadb.json] [ard-programm.json]
(die optionalen Dateien ersetzen den Abruf – für Tests)
"""
import datetime as dt
import html
import json
import re
import sys
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
BERLIN = ZoneInfo("Europe/Berlin")
FANRADIO = {"name": "Hansa-Fanradio", "kurz": "Fanradio", "url": "https://www.fch.de/news-media/fanradio-podcast.html"}
MAGENTA = {"name": "MagentaSport", "art": "pay", "allgemein": True, "url": "https://www.magentasport.de/fussball/3-liga"}
SENDER = (("ndr.de", "NDR"), ("wdr.de", "WDR"), ("br.de", "BR"), ("mdr.de", "MDR"), ("hr-", "HR"), ("swr.de", "SWR"),
          ("rbb", "rbb"), ("sr.de", "SR"), ("radiobremen", "Radio Bremen"), ("sportschau.de", "ARD"))
AUDIO_NAME = {"NDR": ("NDR 1 Radio MV", "NDR Audio")}
# ARD-Programm: Kennung -> Anzeigename (wie bei sportschau.de)
EPG_SENDER = {"daserste": "Das Erste", "ndr": "NDR", "wdr": "WDR", "br": "BR", "mdr": "MDR", "hr": "HR", "swr": "SWR",
              "rbb": "rbb", "sr": "SR", "radiobremen": "Radio Bremen", "one": "ONE"}
FEHLER = []


def get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "de-DE,de;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def words(t):
    t = html.unescape(str(t or "")).lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("é", "e")):
        t = t.replace(a, b)
    generic = {"hansa", "rostock", "tsv", "ssv", "vfb", "vfl", "tsg", "fsv", "spvgg", "sg", "sc", "fc", "sv", "ii", "u23"}
    return {w for w in re.split(r"[^a-z0-9]+", t) if len(w) >= 3 and not w.isdigit() and w not in generic}


def same_game(a, b):
    """Gleiches Datum und gemeinsamer Gegner-Namensteil – nie nur das Datum."""
    return a["datum"] == b["datum"] and bool(words(a["heim"] + " " + a["gast"]) & words(b["heim"] + " " + b["gast"]))


def hansa(name):
    return "Hansa" if "hansa" in name.lower() and "rostock" in name.lower() else name.strip()


def sender(url):
    for key, name in SENDER:
        if key in url:
            return name
    return "ARD"


# ---------------------------------------------------------------- OpenLigaDB: alle Hansa-Spiele
def openliga(raw, heute, bis):
    out = []
    for m in json.loads(raw):
        t1, t2 = m.get("team1") or {}, m.get("team2") or {}
        if 102 not in (t1.get("teamId"), t2.get("teamId")) or not m.get("matchDateTime"):
            continue
        d, z = m["matchDateTime"][:10], m["matchDateTime"][11:16]
        if not (heute <= d <= bis):
            continue
        grp = (m.get("group") or {}).get("groupName") or ""
        out.append({"datum": d, "zeit": z if z != "00:00" else "", "heim": hansa(t1.get("teamName") or ""),
                    "gast": hansa(t2.get("teamName") or ""), "auswaerts": t2.get("teamId") == 102,
                    "wettbewerb": "3. Liga" + (" · " + grp if grp else "")})
    return out


# ---------------------------------------------------------------- sportschau.de: ARD-Streams mit Direktlink
def sportschau(raw):
    t = html.unescape(raw)
    found = {}
    for m in re.finditer(r'"title":"(?:3\. Liga live(?: hören)?\s*:\s*)?([^"]*?Hansa Rostock[^"]*?)"', t):
        title = m.group(1)
        if "_" in title or " gegen " not in title:
            continue
        # Zum Titel gehören die nächsten Angaben danach (Sendezeit, Link) und der Sendebeginn direkt davor
        nach, vor = t[m.end():m.end() + 3000], t[max(0, m.start() - 1500):m.start()]
        b = re.search(r'"broadcastedOnDateTime":"([^"]+)"', nach)
        lk = re.search(r'"link":"(https://[^"$]+?(?:audiostream|livestream)[^"$]*?\.html)', nach)
        if not (b and lk):
            continue
        url = lk.group(1)
        art = "audio" if "audiostream" in url else "stream"
        av = re.findall(r'"availFromDateTime":"([^"]+)"', vor)
        a = re.match(r"(.+)", av[-1]) if av else None
        start = dt.datetime.strptime(b.group(1).replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z").astimezone(BERLIN)
        heim, gast = [hansa(x) for x in title.split(" | ")[0].split(" gegen ", 1)]
        key = (start.date().isoformat(), heim, gast, url)
        if key in found:
            continue
        found[key] = {"datum": start.date().isoformat(), "zeit": start.strftime("%H:%M"), "heim": heim, "gast": gast,
                      "art": art, "url": url, "sender": sender(url),
                      "streamStart": (dt.datetime.strptime(a.group(1).replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z")
                                      .astimezone(BERLIN).isoformat(timespec="minutes") if a else "")}
    return list(found.values())


# ---------------------------------------------------------------- ARD-Programm: zweite Quelle für Free-TV
def ard_programm(raw):
    """Sendungen eines Tages aus programm-api.ard.de -> Liste {sender, start, ende, text, url}."""
    out = []
    for ch in json.loads(raw).get("channels") or []:
        name = EPG_SENDER.get(ch.get("id"))
        if not name:
            continue
        url = "https://www.ardmediathek.de/live/" + ch["crid"] if re.match(r"^[A-Za-z0-9_-]+$", ch.get("crid") or "") else ""
        for slot in ch.get("timeSlots") or []:
            for e in slot:
                try:
                    a = dt.datetime.fromisoformat(e["broadcastedOn"]).astimezone(BERLIN)
                    b = dt.datetime.fromisoformat(e["broadcastEnd"]).astimezone(BERLIN)
                except Exception:
                    continue
                text = " ".join(str(e.get(k) or "") for k in ("title", "subline", "coreTitle", "coreSubline"))
                out.append({"sender": name, "start": a, "ende": b, "text": text, "url": url})
    return out


def anstoss(spiel):
    if not spiel.get("zeit"):
        return None
    return dt.datetime.fromisoformat(spiel["datum"] + "T" + spiel["zeit"]).replace(tzinfo=BERLIN)


def zeigt_spiel(e, spiel):
    """Sendung läuft zum Anstoß und nennt Hansa und den Gegner."""
    k = anstoss(spiel)
    if not k or not (e["start"] <= k + dt.timedelta(minutes=15) and e["ende"] > k):
        return False
    t = e["text"].lower()
    gegner = spiel["gast"] if spiel["heim"] == "Hansa" else spiel["heim"]
    return ("hansa" in t or "rostock" in t) and bool(words(gegner) & words(e["text"]))


def mit_programm(spiele, programm):
    """Free-TV laut ARD-Programm ergänzen; widerlegte „geplant“-Einträge entfernen."""
    for x in spiele:
        k = anstoss(x)
        tag = [e for e in programm if k and e["start"].date().isoformat() == x["datum"]]
        if not tag:
            continue  # Programm für den Tag (noch) nicht da – nichts entscheiden
        senden = {}
        for e in tag:
            if zeigt_spiel(e, x):
                senden.setdefault(e["sender"], e["url"])
        if "NDR" in senden:
            senden.pop("Radio Bremen", None)  # übernimmt nur das NDR-Programm – doppelt
        bekannt = {e["sender"] for e in tag}
        tv = []
        for t in x.get("tv", []):
            n = t.get("name")
            if t.get("geplant") and n in bekannt and n not in senden:
                continue  # Sender zeigt zur Anstoßzeit etwas anderes
            if n in senden and t.get("geplant"):
                t = {k2: v for k2, v in t.items() if k2 != "geplant"}
                if t.get("allgemein") and senden[n]:
                    t["url"] = senden[n]
                    t.pop("allgemein", None)
            tv.append(t)
        for n, url in senden.items():
            if url and not any(t.get("name") == n for t in tv):
                tv.insert(sum(1 for t in tv if t.get("art") == "free"), {"name": n, "art": "free", "url": url})
        x["tv"] = tv
        if any(t.get("art") == "free" for t in tv):
            x.pop("tvOffen", None)
    return spiele


def merge(alt, spiele, streams, heute):
    # Vorhandenes (auch von Hand Eingetragenes) behalten, Vergangenes ab gestern verwerfen
    out = [dict(x) for x in alt if x.get("datum", "") >= heute]
    for s in spiele:
        hit = next((x for x in out if same_game(x, s)), None)
        if hit:
            for k in ("zeit", "wettbewerb"):
                if s.get(k) and not hit.get(k):
                    hit[k] = s[k]
        else:
            out.append({**s, "tv": [], "stream": [], "audio": []})
    for st in streams:
        hit = next((x for x in out if same_game(x, st)), None)
        if not hit:
            hit = {"datum": st["datum"], "zeit": st["zeit"], "heim": st["heim"], "gast": st["gast"],
                   "auswaerts": st["gast"] == "Hansa", "wettbewerb": "3. Liga", "tv": [], "stream": [], "audio": []}
            out.append(hit)
        if st["streamStart"] and (not hit.get("streamStart") or st["streamStart"] < hit["streamStart"]):
            hit["streamStart"] = st["streamStart"]  # frühester Sendebeginn (Audio beginnt oft vor dem Video)
        if st["art"] == "audio":
            name, kurz = AUDIO_NAME.get(st["sender"], (st["sender"] + " Audio", st["sender"] + " Audio"))
            hit["audio"] = [a for a in hit.get("audio", []) if not (a.get("name") == name and a.get("url") != st["url"])]
            if not any(a.get("url") == st["url"] for a in hit["audio"]):
                hit["audio"].insert(0, {"name": name, "kurz": kurz, "url": st["url"]})
        else:
            # Direktlink ersetzt die geplante/allgemeine Angabe desselben Senders
            hit["tv"] = [t for t in hit.get("tv", []) if t.get("name") != st["sender"]]
            hit["stream"] = [t for t in hit.get("stream", []) if t.get("name") != st["sender"]]
            hit["tv"].insert(0, {"name": st["sender"], "art": "free", "url": st["url"]})
            hit.pop("tvOffen", None)
    for x in out:
        x.setdefault("tv", []), x.setdefault("stream", []), x.setdefault("audio", [])
        # Fanradio immer über die offizielle Vereinsseite (nicht radio.de)
        x["audio"] = [a for a in x["audio"] if "fanradio" not in (a.get("name", "") + a.get("kurz", "")).lower()] + [dict(FANRADIO)]
        if "3. Liga" in x.get("wettbewerb", "") and not any(t.get("name") == "MagentaSport" for t in x["tv"]):
            x["tv"].append(dict(MAGENTA))
        for t in x["tv"] + x["stream"] + x["audio"]:
            # Startseite statt Spielseite (z. B. ardmediathek.de/) als allgemeinen Link kennzeichnen
            if t.get("name") == "MagentaSport" or re.match(r"^https://[^/]+/?$", t.get("url", "")):
                t["allgemein"] = True
        if not any(t.get("art") == "free" for t in x["tv"]) and not x["stream"] and x["datum"] > heute:
            x["tvOffen"] = True
        for lst in ("tv", "stream", "audio"):
            x[lst] = [t for t in x[lst] if re.match(r"^https://[^\s\"'<>]+$", t.get("url", ""))]
    return sorted(out, key=lambda x: (x["datum"], x.get("zeit", "")))


def main():
    out_path = sys.argv[1]
    try:
        alt = json.load(open(out_path, encoding="utf-8"))
    except Exception:
        alt = {}
    now = dt.datetime.now(BERLIN)
    heute, bis = now.date().isoformat(), (now.date() + dt.timedelta(days=14)).isoformat()
    spiele, streams = [], []
    try:
        raw = open(sys.argv[3], encoding="utf-8").read() if len(sys.argv) > 3 else get(f"https://api.openligadb.de/getmatchdata/bl3/{now.year if now.month >= 7 else now.year - 1}")
        spiele = openliga(raw, heute, bis)
    except Exception as e:
        FEHLER.append(f"OpenLigaDB: {e}")
    try:
        raw = open(sys.argv[2], encoding="utf-8").read() if len(sys.argv) > 2 else get("https://www.sportschau.de/streams")
        streams = [s for s in sportschau(raw) if heute <= s["datum"] <= bis]
    except Exception as e:
        FEHLER.append(f"sportschau: {e}")
    programm = []
    try:
        if len(sys.argv) > 4:
            programm = ard_programm(open(sys.argv[4], encoding="utf-8").read())
        else:
            tage = sorted({s["datum"] for s in spiele} | {x.get("datum", "") for x in alt.get("spiele", []) if heute <= x.get("datum", "") <= bis})
            for d in tage:
                try:
                    programm += ard_programm(get("https://programm-api.ard.de/program/api/program?day=" + d + "&channelIds=" + ",".join(EPG_SENDER)))
                except urllib.error.HTTPError as e:
                    if e.code != 404:  # 404 = Programm für den Tag noch nicht veröffentlicht
                        raise
    except Exception as e:
        FEHLER.append(f"ARD-Programm: {e}")
    if any(f.startswith("OpenLigaDB") for f in FEHLER) and any(f.startswith("sportschau") for f in FEHLER):
        print("Keine Quelle erreichbar – live.json bleibt unverändert:", FEHLER, file=sys.stderr)
        return 0
    neu = {"stand": now.isoformat(timespec="seconds"),
           "hinweis": "Automatisch erzeugt (scripts/build_live.py). tv.art: free = kostenlos, pay = Abo. geplant = noch nicht vom Sender bestätigt. "
                      "allgemein = Link führt auf eine Übersichtsseite. tvOffen = Free-TV noch unklar. streamStart = Sendebeginn.",
           "quellen": ["OpenLigaDB", "sportschau.de/streams", "ARD-Programm", "fch.de Fanradio"],
           "fehler": FEHLER,
           "spiele": mit_programm(merge(alt.get("spiele", []), spiele, streams, heute), programm)}
    if {k: v for k, v in neu.items() if k != "stand"} == {k: v for k, v in alt.items() if k != "stand"} and alt.get("stand", "")[:10] == heute:
        return 0  # nichts Neues, Stand heute schon gesetzt – kein unnötiger Commit
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(neu, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
