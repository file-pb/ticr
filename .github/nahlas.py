#!/usr/bin/env python3
"""Nálezy hlídky → jedno GitHub issue, které se samo zavře.

Společné pro `sken-image` a `hlidka-zavislosti`; ve všech projektech je to
tentýž soubor. Fronta údržby jsou otevřená issues se štítkem `bezpecnost`
(platform/docs/BEZPECNOST-DOHLED.md, oddíl Fronta).

Proměnné prostředí:
  NADPIS   nadpis issue; podle něj se pozná už otevřené
  RADA     co s nálezem
  NALEZY   {"nalezy": [{"klic", "zavaznost", "bez_prihlaseni", "text"}],
            "celkem": počet před zkrácením, "chyby": ["co neproběhlo"]}
  GH_TOKEN a GITHUB_*, které dává Actions

Termín běží od prvního výskytu nálezu a platí nejbližší. První výskyty nese
samo issue ve skrytém řádku, takže je další běh neposune. Tělo ukazuje
aktuální stav, komentář přibude jen při změně nálezů.

Zavře jen kontrola, která celá proběhla a nic nenašla. Prázdné nebo nečitelné
NALEZY znamenají, že hlídka nedoběhla, a to je nález. Dřívější nálezy, které
se teď neověřily, v issue zůstanou.

Texty nálezů píšou cizí lidé, proto jdou do issue jako kód. Repozitář může být
veřejný, proto se bere jen issue založené Actions: cizí issue se stejným
nadpisem by jinak nález spolklo.

Kód 0 = klid, 1 = nález (běh skončí červeně).
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

STITEK = "bezpecnost"
BARVA, POPIS = "b60205", "Díry, verze, závislosti, image"
BOT = "github-actions[bot]"
NEPROBEHLO = "neproběhlo"
NEJVYS = 100
ZNACKA = re.compile(r"^<!-- fronta: (\{.*\}) -->$", re.M)


def api(metoda, cesta, data=None):
    req = urllib.request.Request(
        f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}{cesta}", method=metoda,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Accept": "application/vnd.github+json", "Content-Type": "application/json",
                 "Authorization": f"Bearer {os.environ['GH_TOKEN']}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def otevrene(nadpis):
    strana = 1
    while True:
        davka = api("GET", f"/issues?state=open&per_page=100&page={strana}")
        for i in davka:
            if i["title"] == nadpis and i["user"]["login"] == BOT and "pull_request" not in i:
                return i
        if len(davka) < 100:
            return None
        strana += 1


def zaloz_stitek():
    try:
        api("GET", f"/labels/{STITEK}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        api("POST", "/labels", {"name": STITEK, "color": BARVA, "description": POPIS})


def lhuta(n):
    """Dny do termínu podle tabulky Údržba v platform/docs/BEZPECNOST-DOHLED.md."""
    z = n["zavaznost"]
    if z in ("critical", NEPROBEHLO) or (z == "high" and n.get("bez_prihlaseni")):
        return 1
    return 7 if z in ("high", "neznámá") else 30


def precti():
    """Vrátí (nálezy, počet před zkrácením, jsou neúplné?)."""
    try:
        d = json.loads(os.environ.get("NALEZY", ""))
        nalezy = [{"klic": str(n["klic"]), "text": str(n["text"]), "zavaznost": str(n["zavaznost"]),
                   "bez_prihlaseni": bool(n.get("bez_prihlaseni"))} for n in d["nalezy"]]
        celkem, chyby = int(d.get("celkem", len(nalezy))), [str(c) for c in d["chyby"]]
    except (ValueError, KeyError, TypeError):
        nalezy, celkem, chyby = [], 0, ["hlídka nedoběhla, stav je neznámý, ne dobrý"]
    nalezy += [{"klic": f"{NEPROBEHLO} {i}", "text": f"Kontrola neproběhla: {c}", "zavaznost": NEPROBEHLO}
               for i, c in enumerate(chyby, 1)]
    return nalezy, celkem + len(chyby), bool(chyby)


def drivejsi(telo):
    """{klíč: [první výskyt, dny, závažnost]} ze skrytého řádku. Poslední
    výskyt: píše ho skript na konec, text nálezu ho předběhnout nemůže."""
    vse = ZNACKA.findall((telo or "").replace("\r\n", "\n"))
    try:
        return {k: [date.fromisoformat(od).isoformat(), int(dni), str(z)]
                for k, (od, dni, z) in json.loads(vse[-1])["nalezy"].items()}
    except (IndexError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def jako_kod(text):
    t = re.sub(r"\s+", " ", text).replace("`", "'").replace("<!--", "").strip()
    return f"`{t[:300]}`"


def sestav(nalezy, celkem, neuplne, stare, rada, beh):
    dnes = datetime.now(timezone.utc).date().isoformat()
    ted, polozky = {}, []
    for n in nalezy:
        if n["klic"] in ted:
            continue
        od = min(dnes, stare.get(n["klic"], [dnes])[0])
        ted[n["klic"]] = [od, lhuta(n), n["zavaznost"]]
        zav = n["zavaznost"] + (" bez přihlášení" if n.get("bez_prihlaseni") else "")
        polozky.append((n["klic"], n["text"], zav))
    if neuplne:
        for klic, udaj in stare.items():
            if klic not in ted and udaj[2] != NEPROBEHLO:
                ted[klic] = udaj
                polozky.append((klic, klic, f"{udaj[2]}, teď neověřeno"))

    def termin(klic):
        od, dni, _ = ted[klic]
        return (date.fromisoformat(od) + timedelta(days=dni)).isoformat()

    polozky.sort(key=lambda p: (termin(p[0]), ted[p[0]][2] not in ("critical", NEPROBEHLO), p[0]))
    if len(polozky) > NEJVYS:
        celkem += len(polozky) - len(nalezy)
        polozky = polozky[:NEJVYS]
        ted = {p[0]: ted[p[0]] for p in polozky}
    radky = [f"- {jako_kod(text)} ({zav}, od {ted[klic][0]}, do {termin(klic)})" for klic, text, zav in polozky]
    if celkem > len(polozky):
        radky.append(f"- a další, celkem {celkem}")
    skryte = json.dumps({"nalezy": ted}, ensure_ascii=False).replace("--", "\\u002d\\u002d")
    telo = "\n".join([f"Termín: {min(termin(k) for k in ted)}", "", *radky, "", rada,
                      "Čistá kontrola tohle issue sama zavře. Ručně ho nezavírej.", "",
                      f"Poslední běh: {beh}", "", f"<!-- fronta: {skryte} -->"])
    return telo, ted


def main():
    nadpis, rada = os.environ["NADPIS"], os.environ["RADA"]
    beh = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    nalezy, celkem, neuplne = precti()
    issue = otevrene(nadpis)

    if not nalezy:
        if issue:
            api("PATCH", f"/issues/{issue['number']}", {"state": "closed", "state_reason": "completed"})
            api("POST", f"/issues/{issue['number']}/comments", {"body": f"Čistá kontrola, zavírám. {beh}"})
        print("::notice::Klid." + (f" Zavřeno #{issue['number']}." if issue else ""))
        return 0

    zaloz_stitek()
    stare = drivejsi(issue["body"]) if issue else {}
    telo, ted = sestav(nalezy, celkem, neuplne, stare, rada, beh)
    if not issue:
        issue = api("POST", "/issues", {"title": nadpis, "body": telo, "labels": [STITEK]})
        print(f"::warning::Otevřeno #{issue['number']}.")
        return 1
    stitky = sorted({s["name"] for s in issue["labels"]} | {STITEK})
    api("PATCH", f"/issues/{issue['number']}", {"body": telo, "labels": stitky})
    zmena = [f"- přibylo: {jako_kod(k)} ({u[2]})" for k, u in ted.items() if k not in stare]
    zmena += [f"- změna závažnosti: {jako_kod(k)} {stare[k][2]} → {u[2]}"
              for k, u in ted.items() if k in stare and stare[k][2] != u[2]]
    # Neúplná kontrola nic nevyvrátila; co z těla vypadlo, vytlačil jen strop.
    zmena += [f"- zmizelo: {jako_kod(k)}" for k in stare if k not in ted and not neuplne]
    if zmena:
        api("POST", f"/issues/{issue['number']}/comments",
            {"body": "Nález se změnil.\n\n" + "\n".join(zmena) + f"\n\n{telo.splitlines()[0]}\n{beh}"})
    print(f"::warning::Upraveno #{issue['number']}, " + ("nález se změnil." if zmena else "beze změny."))
    return 1


if __name__ == "__main__":
    sys.exit(main())
