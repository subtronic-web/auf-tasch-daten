#!/usr/bin/env python3
"""Auf Tasch – einmaliges Nachholen für die ganze Saison 2026/27.

Sucht für alle schon gespielten Heim- und Auswärtsspiele, was dem Medien-Bot fehlt,
weil er nur die letzten Tage anschaut:
  - Spielbericht (fch.de) mit Zuschauerzahl, Torfolge, Aufstellung, Schiri
  - Vorbericht (fch.de)
  - PK vor und nach dem Spiel (Hansa-TV auf YouTube, über die Kanal-Suche)

Schreibt NUR nachtrag.json – medien.json bleibt unberührt, bis David die Liste freigibt.
Aufruf: python3 scripts/nachholen.py spielplan.json medien.json nachtrag.json
"""
import datetime as dt
import html
import json
import re
import sys
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
FCH = "https://www.fch.de"
HANSATV = "UCj2W-sOPG-ryou81NOvgKPg"
SAISON_START = "2026-07-01"
HEUTE = dt.date.today()
STOP = {"fc", "sc", "sg", "sv", "tsv", "ssv", "msv", "tsg", "vfb", "vfl", "ii", "rot", "weiss", "1", "04", "1899",
        "sonnenhof", "fortuna", "preussen", "viktoria", "kickers", "alemannia"}
FEHLER = []


def get(url, timeout=25):
    url = urllib.parse.quote(url, safe=":/?=&%#+@,;")
    hd = {"User-Agent": UA, "Accept-Language": "de-DE,de;q=0.9"}
    if "youtube.com" in url:
        hd["Cookie"] = "SOCS=CAI; CONSENT=YES+cb"
    req = urllib.request.Request(url, headers=hd)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def norm(t):
    t = html.unescape(str(t or "")).lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return t


def keywords(opp):
    toks = [w for w in re.split(r"[^a-z0-9]+", norm(opp)) if len(w) >= 4 and w not in STOP]
    return toks or [w for w in re.split(r"[^a-z0-9]+", norm(opp)) if len(w) >= 4]


def mentions(text, opp):
    t = norm(text)
    return any(k in t for k in keywords(opp))


def day(s):
    return dt.date.fromisoformat(s[:10])


def strip_tags(h):
    h = re.sub(r"<script.*?</script>|<style.*?</style>", " ", h, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


TORFOLGE = r"Tor(?:er)?folgen?:?"
INFO_ENDE = r"(?=\s+(?:Zuschauer:|Schiedsrichter(?:in)?:|" + TORFOLGE + r"|Gelb|Rot|‹|zurück)|$)"


def ist_spielbericht(body):
    return bool(re.search(TORFOLGE, body) or re.search(r"Zuschauer:\s*[\d.]+", body))


def infoblock(body):
    out = {}
    m = re.search(r"Zuschauer:\s*([\d][\d.]*)", body)
    if m:
        out["zus"] = m.group(1).strip(".")
    m = re.search(r"FCH:\s*(.+?)" + INFO_ENDE, body)
    if m:
        out["xi"] = m.group(1).strip()
    m = re.search(r"Schiedsrichter(?:in)?:\s*(.+?)" + INFO_ENDE, body)
    if m:
        out["schiri"] = m.group(1).strip()
    m = re.search(TORFOLGE + r"\s*(.+?)(?:\s+‹|\s+zurück|$)", body)
    if m:
        out["torfolge"] = m.group(1).strip()[:300]
    return out


ARTIKEL = {}


def artikel(url):
    if url not in ARTIKEL:
        h = get(url)
        m = re.search(r'og:title" content="([^"]+)"', h) or re.search(r"<h2[^>]*>(.*?)</h2>", h, flags=re.S)
        titel = strip_tags(m.group(1)) if m else ""
        text = strip_tags(h)
        i = text.find(titel) if titel else -1
        j = text.find("‹ zurück", i if i >= 0 else 0)
        ARTIKEL[url] = text[i if i >= 0 else 0: j if j > 0 else None]
    return ARTIKEL[url]


ERGEBNIS = re.compile(r"\b\d{1,2}:\d{1,2}\b|punkt|sieg|unterlieg|verlier|niederlage|endet|remis|ausgleich|moral|baden|feier|erfolg|pleite|enttaeusch", re.I)


VOR = r"auf nach|will|zu gast|empfaengt|alle infos"


def nach_spiel_titel(t):
    return bool(ERGEBNIS.search(norm(t)))


def kategorie(t):
    t = norm(t)
    if "ticket-info" in t or "vorverkauf" in t:
        return "Tickets"
    if "fan-info" in t:
        return "Fan-Infos"
    return ""


# ---------------------------------------------------------------- Spiele
plan = json.load(open(sys.argv[1], encoding="utf-8"))
MED = json.load(open(sys.argv[2], encoding="utf-8"))
OUT = sys.argv[3]
SPIELE = [{"start": g["start"][:10], "opp": g["opp"], "aw": False} for g in plan.get("spiele", []) if g.get("start") and g.get("opp")]
try:
    for m in json.loads(get("https://api.openligadb.de/getmatchdata/bl3/2026")):
        t1, t2 = m.get("team1") or {}, m.get("team2") or {}
        if t2.get("teamId") == 102 and m.get("matchDateTime"):
            SPIELE.append({"start": m["matchDateTime"][:10], "opp": t1.get("teamName") or "", "aw": True})
except Exception as e:
    FEHLER.append(f"OpenLigaDB: {e}"[:200])
VORBEI = sorted([g for g in SPIELE if SAISON_START <= g["start"] and day(g["start"]) < HEUTE], key=lambda g: g["start"])


def fehlt(g):
    s = MED.get("spiele", {}).get(g["start"], {})
    return not (s.get("nachbericht") and s.get("zus") and s.get("pkVor") and s.get("pkNach"))


OFFEN = [g for g in VORBEI if fehlt(g)]

# ---------------------------------------------------------------- fch.de News, Seite für Seite zurück bis Saisonstart
NEWS = []
try:
    for page in range(1, 60):
        h = get(f"{FCH}/news.html" + (f"?page_n7={page}" if page > 1 else ""))
        neu = 0
        for blk in re.findall(r'<div class="newsholder.*?</p>', h, flags=re.S):
            m_url = re.search(r'<h3><a href="([^"]+)">(.*?)</a></h3>', blk, flags=re.S)
            m_dt = re.search(r'<span class="date">(\d{2})\.(\d{2})\.(\d{4})', blk)
            if not (m_url and m_dt):
                continue
            d, mo, y = m_dt.groups()
            url = urllib.parse.urljoin(FCH + "/", m_url.group(1))
            if any(n["url"] == url for n in NEWS):
                continue
            NEWS.append({"titel": strip_tags(m_url.group(2)), "url": url, "datum": f"{y}-{mo}-{d}",
                         "teaser": strip_tags(blk.split("</h3>", 1)[-1])})
            neu += 1
        if not neu or (NEWS and NEWS[-1]["datum"] < "2026-07-20"):
            break
except Exception as e:
    FEHLER.append(f"fch.de News: {e}"[:200])

ERG = {}
for g in OFFEN:
    s = {"opp": g["opp"]}
    if g["aw"]:
        s["aw"] = True
    d = day(g["start"])
    try:
        for n in NEWS:
            nd = day(n["datum"])
            if "nachbericht" not in s and d <= nd <= d + dt.timedelta(days=2) and not kategorie(n["titel"]):
                body = artikel(n["url"])
                if mentions(body, g["opp"]) and ist_spielbericht(body):
                    s["nachbericht"] = {"titel": n["titel"], "url": n["url"]}
                    s.update(infoblock(body))
        for n in sorted(NEWS, key=lambda n: n["datum"]):
            nd = day(n["datum"])
            if "nachbericht" not in s and d <= nd <= d + dt.timedelta(days=1) and not kategorie(n["titel"]):
                if mentions(artikel(n["url"])[:1500], g["opp"]) and nach_spiel_titel(n["titel"]) and not re.search(VOR, norm(n["titel"])):
                    s["nachbericht"] = {"titel": n["titel"], "url": n["url"]}
                    s.update(infoblock(artikel(n["url"])))
        for n in NEWS:
            nd = day(n["datum"])
            kurz = n["titel"] + " " + n["teaser"]
            if "vorbericht" not in s and d - dt.timedelta(days=4) <= nd <= d and not kategorie(n["titel"]) and (not nach_spiel_titel(n["titel"]) or re.search(VOR, norm(n["titel"]))) and not re.search(r"einladung|fanclub|gewinnspiel|verlosung", norm(n["titel"])):
                if mentions(kurz, g["opp"]) and n["url"] != (s.get("nachbericht") or {}).get("url") and not ist_spielbericht(artikel(n["url"])):
                    s["vorbericht"] = {"titel": n["titel"], "url": n["url"]}
    except Exception as e:
        FEHLER.append(f"Bericht {g['start']}: {e}"[:200])
    ERG[g["start"]] = s

# ---------------------------------------------------------------- PK über die Kanal-Suche von Hansa-TV
def yt_suche(q):
    h = get(f"https://www.youtube.com/channel/{HANSATV}/search?query=" + urllib.parse.quote(q))
    out = []
    for m in re.finditer(r'"videoId":"([\w-]{11})".{0,1500}?"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', h, flags=re.S):
        vid, titel = m.group(1), json.loads('"' + m.group(2) + '"')
        if vid not in [o[0] for o in out]:
            out.append((vid, titel))
    return out


DATUM = {}


def video_datum(vid):
    if vid not in DATUM:
        h = get("https://www.youtube.com/watch?v=" + vid)
        m = (re.search(r'"(?:uploadDate|publishDate)":\{?"?(?:simpleText":")?(\d{4}-\d{2}-\d{2})', h)
             or re.search(r'(?:uploadDate|datePublished)" content="(\d{4}-\d{2}-\d{2})', h))
        if m:
            DATUM[vid] = m.group(1)
        else:
            m = re.search(r'"dateText":\{"simpleText":"[^"]*?(\d{2})\.(\d{2})\.(\d{4})', h)
            DATUM[vid] = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""
            if not m:
                FEHLER.append(f"Videodatum fehlt: {vid}")
    return DATUM[vid]


for g in OFFEN:
    s = ERG[g["start"]]
    d = day(g["start"])
    try:
        kandidaten = []
        for kw in keywords(g["opp"])[:1]:
            for q in ("PK " + kw, "Pressekonferenz " + kw):
                for v in yt_suche(q):
                    if v not in kandidaten:
                        kandidaten.append(v)
        for vid, titel in kandidaten:
                t = norm(titel)
                if ("pk" not in t.split() and "pk " not in t and "pressekonferenz" not in t) or not mentions(titel, g["opp"]):
                    continue
                vd = video_datum(vid)
                if not vd or not (d - dt.timedelta(days=5) <= day(vd) <= d + dt.timedelta(days=2)):
                    continue
                # Heim: „Rostock vs. Gegner“, auswärts: „Gegner vs. Rostock“
                tt = t.replace("f.c. hansa ", "hansa ")
                if " vs" in tt and g["aw"] == ("rostock vs" in tt):
                    continue
                nach = "nach dem spiel" in t or ("vor dem spiel" not in t and day(vd) >= d)
                if nach and "pkNach" not in s:
                    s["pkNach"] = vid
                    s.setdefault("pruefen", []).append(f"PK nach: {titel} ({vd})")
                elif not nach and "pkVor" not in s:
                    s["pkVor"] = vid
                    s.setdefault("pruefen", []).append(f"PK vor: {titel} ({vd})")
    except Exception as e:
        FEHLER.append(f"PK {g['start']}: {e}"[:200])

json.dump({"stand": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ"), "spiele_vorbei": len(VORBEI),
           "news_gelesen": len(NEWS), "spiele": ERG, "fehler": FEHLER},
          open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"{len(OFFEN)} Spiele geprüft, {len(NEWS)} News gelesen, Fehler: {FEHLER}")
