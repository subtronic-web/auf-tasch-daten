#!/usr/bin/env python3
"""Auf Tasch – Push-Bot (läuft alle 5 Minuten auf GitHub).

Ablauf:
 1. Liest aus Firebase, welche Handys Push wollen (Sammlung push/).
 2. Öffnet die echte App (hansa-tasch.web.app) unsichtbar im Bot-Modus und rechnet
    für jedes Handy mit genau derselben Logik wie „Neu für dich“ aus, was neu ist.
 3. Schickt die Mitteilungen raus und merkt sich in pushstate/, was schon verschickt ist.

Geheimnis: FIREBASE_SA = Inhalt der Dienstkonto-Schlüsseldatei (JSON) aus der Firebase-Konsole.
Der Push-Schlüssel (VAPID) wird beim ersten Lauf selbst erzeugt und in Firebase abgelegt.
"""
import base64, json, os, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo

APP_URL = os.environ.get("APP_URL", "https://hansa-tasch.web.app/")
CHROME = os.environ.get("CHROME", "/usr/bin/google-chrome")
CONTACT = "https://hansa-tasch.web.app"
MAX_EINZELN = 3          # bis zu 3 einzelne Mitteilungen, sonst eine Sammel-Mitteilung
BERLIN = ZoneInfo("Europe/Berlin")


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- Datenquelle
class FirestoreQuelle:
    def __init__(self):
        import firebase_admin
        from firebase_admin import credentials, firestore
        sa = os.environ.get("FIREBASE_SA", "").strip()
        if not sa:
            sys.exit("FIREBASE_SA fehlt (GitHub › Settings › Secrets › Actions).")
        firebase_admin.initialize_app(credentials.Certificate(json.loads(sa)))
        self.db = firestore.client()

    def get(self, col, doc):
        sn = self.db.collection(col).document(doc).get()
        return sn.to_dict() if sn.exists else None

    def all(self, col):
        return {d.id: d.to_dict() for d in self.db.collection(col).stream()}

    def set(self, col, doc, data, merge=False):
        self.db.collection(col).document(doc).set(data, merge=merge)

    def delete(self, col, doc):
        self.db.collection(col).document(doc).delete()

    def where_eq(self, col, feld, wert):
        return {d.id: d.to_dict() for d in self.db.collection(col).where(feld, "==", wert).stream()}

    def jetzt_stempel(self):
        from firebase_admin import firestore
        return firestore.SERVER_TIMESTAMP


class DateiQuelle:
    """Für Tests: alles liegt in einer JSON-Datei {sammlung: {doc: daten}}."""
    def __init__(self, pfad):
        self.pfad = pfad
        self.d = json.load(open(pfad, encoding="utf-8"))

    def get(self, col, doc):
        return self.d.get(col, {}).get(doc)

    def all(self, col):
        return dict(self.d.get(col, {}))

    def set(self, col, doc, data, merge=False):
        c = self.d.setdefault(col, {})
        c[doc] = {**c.get(doc, {}), **data} if merge else data
        self._save()

    def delete(self, col, doc):
        self.d.get(col, {}).pop(doc, None)
        self._save()

    def where_eq(self, col, feld, wert):
        return {k: v for k, v in self.d.get(col, {}).items() if (v or {}).get(feld) == wert}

    def jetzt_stempel(self):
        return int(time.time() * 1000)

    def _save(self):
        json.dump(self.d, open(self.pfad, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- Schlüssel
def vapid(q):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    st = q.get("pushstate", "_vapid")
    if st and st.get("priv") and st.get("pub"):
        pub = st["pub"]
        if (q.get("config", "push") or {}).get("pub") != pub:
            q.set("config", "push", {"pub": pub})
        return st["priv"], pub
    k = ec.generate_private_key(ec.SECP256R1())
    priv = base64.urlsafe_b64encode(k.private_numbers().private_value.to_bytes(32, "big")).decode().rstrip("=")
    raw = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    pub = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    q.set("pushstate", "_vapid", {"priv": priv, "pub": pub, "ts": int(time.time() * 1000)})
    q.set("config", "push", {"pub": pub})
    log("Neuer Push-Schlüssel erzeugt.")
    return priv, pub


# ---------------------------------------------------------------- Senden
# AUF-19: Nur an die Server der bekannten Push-Dienste senden (Android/Chrome, iPhone/Safari,
# Firefox, Edge). Gleiche Liste wie in firestore.rules der App – doppelt hält besser.
PUSH_HOSTS = {"fcm.googleapis.com", "web.push.apple.com", "updates.push.services.mozilla.com"}
PUSH_HOST_ENDUNGEN = (".notify.windows.com",)


def erlaubter_endpunkt(url):
    from urllib.parse import urlsplit
    if not isinstance(url, str) or len(url) > 4096 or any(c.isspace() for c in url):
        return False
    try:
        teile = urlsplit(url)
        port = teile.port
    except ValueError:
        return False
    host = (teile.hostname or "").lower()
    if teile.scheme != "https" or teile.username or teile.password or port not in (None, 443):
        return False
    if not teile.path or teile.path == "/":
        return False
    return host in PUSH_HOSTS or any(host.endswith(e) and len(host) > len(e) for e in PUSH_HOST_ENDUNGEN)


def sende(sub, payload, priv):
    from pywebpush import webpush, WebPushException
    if not erlaubter_endpunkt((sub or {}).get("endpoint")):
        log("  Push-Adresse nicht erlaubt – übersprungen.")
        return "ungueltig"
    try:
        webpush(subscription_info=sub, data=json.dumps(payload, ensure_ascii=False),
                vapid_private_key=priv, vapid_claims={"sub": CONTACT}, ttl=6 * 3600,
                headers={"Urgency": "normal"}, timeout=15)
        return "ok"
    except WebPushException as e:
        code = getattr(e.response, "status_code", None)
        if code in (404, 410):
            return "weg"
        log("  Fehler beim Senden:", code, str(e)[:200])
        return "fehler"


def mitteilungen(rows, badge, leise=False):
    def eine(r, tag):
        p = {"title": r["t"], "body": r["s"], "tag": tag, "badge": badge,
             "keys": r["keys"], "chat": r["chat"], "silent": leise}
        if r["url"]:
            p["url"] = r["url"]
        else:
            p.update(act=r["act"], a=r["a"], b=r["b"])
        return p
    if len(rows) <= MAX_EINZELN:
        return [eine(r, (r["chat"] and "chat-" + r["chat"]) or (r["keys"][0] if r["keys"] else r["t"])[:60])
                for r in rows]
    n = sum(r["n"] for r in rows)
    return [{"title": f"Auf Tasch: {n} Neuigkeiten", "tag": "sammel", "badge": badge,
             "body": " · ".join(r["t"] for r in rows[:4]) + (" …" if len(rows) > 4 else ""),
             "keys": [k for r in rows for k in r["keys"]], "act": "nav", "a": "start", "b": None, "silent": leise}]


def nachtruhe(nset, jetzt):
    an = nset.get("nacht", True) if isinstance(nset, dict) else True
    return bool(an) and (jetzt.hour >= 23 or jetzt.hour < 7)


# ---------------------------------------------------------------- Statistik
# Nur Zahlen, keine Namen oder Inhalte: wie viele Mitteilungen raus sind, angekommen, nicht angekommen, nach Art.
ARTEN = {"karte": "Karte frei", "gesuch": "Karte gesucht", "anstoss": "Anstoß", "abpfiff": "Abpfiff", "erinn": "Erinnerung",
         "anreise": "Anreise", "auto": "Mitfahrt", "zug": "Zug", "chat": "Chat", "meine": "Meine Karte", "bericht": "Spielbericht",
         "pk": "Pressekonferenz", "hl": "Highlights", "news": "News", "kogge": "Kogge", "vvk": "Vorverkauf"}
ALARM_AB = 5   # ab so vielen gleichen Fehlern am Tag bekommt der Admin eine Push-Mitteilung
FEHLERNAMEN = {"save": "Speichern ging nicht", "perm": "Speichern abgelehnt", "version": "Alte App-Version beim Speichern",
               "js": "Programmfehler in der App", "net": "Daten nicht geladen", "slow": "Langsamer Start"}


def zaehlen(z, rows, ergebnis):
    z["sent"] += 1
    if ergebnis == "ok":
        z["ok"] += 1
        for r in rows:
            art = ARTEN.get(r.get("cat") or "", "Sonstiges")
            z["byType"][art] = z["byType"].get(art, 0) + (r.get("n") or 1)
    else:
        z["fail"] += 1


def statistik_schreiben(q, datum, z):
    if not z["sent"]:
        return
    alt = q.get("pushStats", datum) or {}
    typen = dict(alt.get("byType") or {})
    for k, v in z["byType"].items():
        typen[k] = typen.get(k, 0) + v
    q.set("pushStats", datum, {"date": datum, "sent": (alt.get("sent") or 0) + z["sent"], "ok": (alt.get("ok") or 0) + z["ok"],
                               "fail": (alt.get("fail") or 0) + z["fail"], "byType": typen, "alarm": alt.get("alarm") or []})


def fehler_alarm(q, subs, users, priv, datum, sender=sende):
    """Häuft sich ein Fehler heute, bekommt der Admin einmal am Tag je Fehlerart eine Mitteilung."""
    summe = {}
    for e in q.where_eq("statsErrors", "date", datum).values():
        summe[e.get("code")] = summe.get(e.get("code"), 0) + int(e.get("count") or 0)
    st = q.get("pushStats", datum) or {"date": datum, "sent": 0, "ok": 0, "fail": 0, "byType": {}}
    schon = set(st.get("alarm") or [])
    neu = [c for c, n in summe.items() if n >= ALARM_AB and c in FEHLERNAMEN and c != "slow" and c not in schon]
    if not neu:
        return []
    admins = {sid: s for sid, s in subs.items() if (users.get(s.get("uid", "")) or {}).get("role") == "admin"}
    text = " · ".join(f"„{FEHLERNAMEN[c]}“ {summe[c]}×" for c in neu)
    for sid, s in admins.items():
        sender(s["sub"], {"title": "Auf Tasch: Fehler gehäuft", "body": text + " heute – Details in der Statistik",
                          "tag": "fehleralarm", "keys": [], "chat": None, "act": "nav", "a": "statistik", "b": None}, priv)
    q.set("pushStats", datum, {**st, "alarm": sorted(schon | set(neu))})
    log("Fehleralarm an Admin:", text)
    return neu


# ---------------------------------------------------------------- Kick-Tipp
# Öffnet die Tipprunde fürs nächste Heimspiel und wertet beendete Spiele mit dem
# Endstand aus OpenLigaDB – dieselbe Quelle, die die App bei den vergangenen Spielen zeigt.
# Der Bot schreibt mit dem Dienstkonto, die Firestore-Regeln gelten für ihn nicht.
KICK_PLAN_JS = """()=>{const out={next:null,done:[]};const g=GAMES[0];
 if(g&&g.time&&!g.end)out.next={id:g.id,kickoff:berlinMs(g.start,g.time)};
 for(const [id,r] of Object.entries(RESULTS)){if(r&&Number.isInteger(r.home)&&Number.isInteger(r.away))out.done.push({id,home:r.home,away:r.away})}
 return out}"""


def _ms(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, datetime):
        return int(v.timestamp() * 1000)
    if hasattr(v, "timestamp"):
        return int(v.timestamp() * 1000)
    return None


def _zeit(ms, q):
    if isinstance(q, DateiQuelle):
        return int(ms)
    return datetime.fromtimestamp(ms / 1000, tz=ZoneInfo("UTC"))


def saison(ms):
    d = datetime.fromtimestamp(ms / 1000, tz=BERLIN)
    j = d.year if d.month >= 7 else d.year - 1
    return f"{j}/{str(j + 1)[2:]}"


def kick_auto(q, plan, jetzt_ms=None):
    """plan = {"next": {"id","kickoff"} | None, "done": [{"id","home","away"}]}"""
    jetzt_ms = jetzt_ms or int(time.time() * 1000)
    getan = []
    n = plan.get("next")
    if n and n.get("kickoff") and n["kickoff"] > jetzt_ms:
        r = q.get("kickRounds", n["id"])
        if not r:
            q.set("kickRounds", n["id"], {"season": saison(n["kickoff"]), "kickoff": _zeit(n["kickoff"], q)})
            getan.append(f"Tipprunde {n['id']} geöffnet")
        elif not r.get("result"):
            alt = _ms(r.get("kickoff"))
            if alt and alt > jetzt_ms and alt != n["kickoff"]:
                q.set("kickRounds", n["id"], {"kickoff": _zeit(n["kickoff"], q)}, merge=True)
                getan.append(f"Anpfiff {n['id']} angepasst")
    for d in plan.get("done") or []:
        r = q.get("kickRounds", d["id"])
        if not r:
            continue
        k = _ms(r.get("kickoff"))
        # Gewertet wird, sobald OpenLigaDB das Spiel als beendet meldet (nur dann steht es in RESULTS).
        if not k or jetzt_ms < k:
            continue
        alt = r.get("result") or {}
        if alt.get("home") == d["home"] and alt.get("away") == d["away"]:
            continue
        q.set("kickRounds", d["id"], {"result": {"home": d["home"], "away": d["away"], "updatedAt": q.jetzt_stempel()}}, merge=True)
        getan.append(f"Endstand {d['id']} {d['home']}:{d['away']} " + ("korrigiert" if alt else "gewertet"))
    for t in getan:
        log("Kick-Tipp:", t)
    return getan


# ---------------------------------------------------------------- Hauptlauf
def lauf(q, sender=sende, jetzt=None):
    jetzt = jetzt or datetime.now(BERLIN)
    priv, pub = vapid(q)
    subs = q.all("push")
    if not subs:
        log("Noch kein Handy für Push angemeldet.")
    users = q.all("users")
    daten = {
        "app": q.get("tasch", "app") or {},
        "karten": q.all("karten"),
        "zusatz": q.all("zusatz"),
        "chatMessages": q.all("chatMessages"),
        "travelPlans": q.all("travelPlans"),
        "travelOffers": q.all("travelOffers"),
        "travelCutovers": q.all("travelCutovers"),
    }
    from playwright.sync_api import sync_playwright
    bericht = {}
    zahl = {"sent": 0, "ok": 0, "fail": 0, "byType": {}}
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME) if os.path.exists(CHROME) else p.chromium.launch()
        pg = b.new_page()
        fehler = []
        pg.on("pageerror", lambda e: fehler.append(str(e)))
        # Keine echte Anmeldung bei Firebase, kein Service Worker
        pg.route("**/*", lambda r: r.abort() if ("firebasejs" in r.request.url or r.request.url.endswith("/sw.js")) else r.continue_())
        pg.add_init_script("window.__PUSHBOT=" + json.dumps({"data": daten}, ensure_ascii=False) + ";")
        pg.goto(APP_URL + ("&" if "?" in APP_URL else "?") + "pushbot=1", wait_until="domcontentloaded", timeout=60000)
        try:
            pg.wait_for_function("window.PUSHBOT_READY===true", timeout=60000)
        except Exception:
            ok = pg.evaluate("typeof window.pushBotRows")
            if ok != "function":
                log("Die Live-App hat den Push-Bot-Modus noch nicht (erst V2.4 hochladen). Ende.")
                b.close()
                return {}
            raise
        try:
            kick_auto(q, pg.evaluate(KICK_PLAN_JS))
        except Exception as e:
            log("Kick-Tipp-Automatik übersprungen:", str(e)[:200])
        for sid, s in subs.items():
            u = users.get(s.get("uid", ""))
            if not u:
                log(f"{sid}: kein Zugang mehr → Abo gelöscht")
                q.delete("push", sid); q.delete("pushstate", sid)
                bericht[sid] = "gelöscht"
                continue
            st = q.get("pushstate", sid) or {}
            nseen = set(st.get("nseen") or []) | set(s.get("seenApp") or []) if st.get("nseen") is not None else None
            seen = dict(st.get("seen") or {})
            for g, ts in (s.get("chatApp") or {}).items():
                seen[g] = max(seen.get(g, 0) or 0, ts or 0)
            res = pg.evaluate("u=>window.pushBotRows(u)", {
                "uid": s["uid"], "name": u.get("name", ""), "role": u.get("role", ""), "owner": u.get("owner"),
                "nset": s.get("nset") or {}, "nseen": sorted(nseen) if nseen is not None else None, "seen": seen})
            name = u.get("name", "?")
            if res["init"]:
                q.set("pushstate", sid, {"nseen": res["nseen"], "seen": res["seen"], "last": int(time.time() * 1000)})
                log(f"{name}: neu angemeldet – aktueller Stand gemerkt, nix verschickt")
                bericht[sid] = "start"
                continue
            rows = res["rows"]
            if not rows:
                bericht[sid] = 0
                continue
            if nachtruhe(s.get("nset") or {}, jetzt):
                log(f"{name}: {len(rows)} neu, aber Nachtruhe – kommt ab 7 Uhr")
                bericht[sid] = "nacht"
                continue
            ergebnis = "ok"
            ms = mitteilungen(rows, res["badge"], bool((s.get("nset") or {}).get("leise")))
            for i, m in enumerate(ms):
                ergebnis = sender(s["sub"], m, priv)
                zaehlen(zahl, rows if len(ms) == 1 else [rows[i]], ergebnis)
                if ergebnis != "ok":
                    break
            if ergebnis == "weg":
                log(f"{name}: Push-Adresse gibt’s nicht mehr → Abo gelöscht")
                q.delete("push", sid); q.delete("pushstate", sid)
                bericht[sid] = "gelöscht"
                continue
            if ergebnis == "ok":
                ns = set(res["nseen"]) | {k for r in rows for k in r["keys"]}
                se = dict(res["seen"])
                for r in rows:
                    if r["chat"]:
                        se[r["chat"]] = max(se.get(r["chat"], 0) or 0, r["chatTs"])
                q.set("pushstate", sid, {"nseen": sorted(ns), "seen": se, "last": int(time.time() * 1000)})
                log(f"{name}: {len(rows)} neu → verschickt: " + " | ".join(r["t"] for r in rows))
                bericht[sid] = len(rows)
            else:
                bericht[sid] = "fehler"
        if fehler:
            log("JS-Fehler in der App:", fehler[:3])
        b.close()
    datum = jetzt.strftime("%Y-%m-%d")
    try:
        statistik_schreiben(q, datum, zahl)
        fehler_alarm(q, subs, users, priv, datum, sender)
    except Exception as e:  # Statistik darf den Versand nie stören
        log("Statistik/Alarm übersprungen:", str(e)[:200])
    return bericht


def testpush(q, name, sender=sende):
    """Einmalige Test-Mitteilung an alle Handys der Person `name` (ignoriert Nachtruhe, ändert keinen Stand)."""
    priv, pub = vapid(q)
    users = q.all("users")
    n = 0
    for sid, s in q.all("push").items():
        u = users.get(s.get("uid", ""), {})
        if name.lower() not in (u.get("name", "") or "").lower():
            continue
        m = {"title": "Auf Tasch: Test", "body": "Wenn du das liest, klappt Push. Die Zahl am App-Symbol sollte 1 zeigen.",
             "tag": "test", "badge": 1, "keys": [], "chat": None, "act": "nav", "a": "start", "b": None}
        e = sender(s["sub"], m, priv)
        log(f"Test an {u.get('name', '?')} ({sid}): {e}")
        n += 1
    if not n:
        log(f"Kein angemeldetes Handy für „{name}“ gefunden.")


if __name__ == "__main__":
    quelle = DateiQuelle(sys.argv[1]) if len(sys.argv) > 1 else FirestoreQuelle()
    if os.environ.get("TESTPUSH", "").strip():
        testpush(quelle, os.environ["TESTPUSH"].strip())
    else:
        lauf(quelle)
