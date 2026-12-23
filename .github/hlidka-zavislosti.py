#!/usr/bin/env python3
"""Hlídka zranitelných závislostí (V3 bezpečnostního dohledu,
platform/docs/BEZPECNOST-DOHLED.md).

Čte závislosti projektu a hlásí upozornění HIGH a CRITICAL, která nejsou
v `.github/prijata-rizika.txt`. Nic neinstaluje: npm čte jen lockfile,
.NET potřebuje `dotnet restore`.

Proměnné prostředí:
  NPM     adresáře s package-lock.json oddělené mezerou (relativně ke kořeni)
  DOTNET  .sln/.slnx k prověření, oddělené mezerou

  NALEZY_SOUBOR  kam zapsat nálezy pro `.github/nahlas.py`

Výstup: markdown na stdout. Kód 0 = klid, 3 = nález, 1 = kontrola
neproběhla. Kontrola, která neproběhla, se nesmí tvářit jako klid.

Proč jen HIGH/CRITICAL a proč seznam přijatých rizik: upozornění, se kterým
se vědomě nic nedělá, by drželo poplach pořád zapnutý a naučilo by ho
ignorovat. Přijetí se proto zapisuje se svým důvodem a hlídka ho přeskočí;
když přijaté upozornění z projektu zmizí, řekne to, ať se seznam neplní
mrtvými řádky.
"""
import json
import os
import pathlib
import subprocess
import sys
import urllib.request

VAZNE = {"high", "critical"}


def bez_prihlaseni(vektor):
    return "/AV:N/" in vektor and "/PR:N/" in vektor + "/"


def vektor_z_githubu(ghsa):
    """NuGet CVSS nevypisuje a npm ho někdy nechá prázdné. Co se nedočte,
    není prokázané „bez přihlášení" a drží se lhůty podle závažnosti."""
    req = urllib.request.Request(f"https://api.github.com/advisories/{ghsa}")
    if os.environ.get("GH_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GH_TOKEN']}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.load(r)
        vektory = [v.get("vector_string") for v in (d.get("cvss_severities") or {}).values() if v]
        return any(bez_prihlaseni(v) for v in vektory if v)
    except (OSError, ValueError, AttributeError):
        return False


def prijata():
    soubor = pathlib.Path(".github/prijata-rizika.txt")
    ids = {}
    if soubor.exists():
        for radek in soubor.read_text().splitlines():
            cast = radek.split("#", 1)
            ghsa = cast[0].strip()
            if ghsa:
                ids[ghsa] = cast[1].strip() if len(cast) > 1 else ""
    return ids


def spust(prikaz, cwd="."):
    return subprocess.run(prikaz, cwd=cwd, capture_output=True, text=True)


def npm(adresar):
    """Vrátí {ghsa: (balíček, závažnost, rozsah, jde zneužít bez přihlášení)}."""
    r = spust(["npm", "audit", "--package-lock-only", "--omit=dev", "--json"], adresar)
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"npm audit v {adresar}: nečitelný výstup\n{r.stderr[-800:]}")
    if "error" in data:
        raise RuntimeError(f"npm audit v {adresar}: {data['error']}")
    nalezy = {}
    for jmeno, zranitelnost in data.get("vulnerabilities", {}).items():
        for via in zranitelnost.get("via", []):
            # Řetězec znamená „zranitelné přes jiný balíček" — samotné
            # upozornění je u toho balíčku jako slovník a započte se tam.
            if isinstance(via, dict) and via.get("severity") in VAZNE:
                ghsa = via.get("url", "").rstrip("/").split("/")[-1] or str(via.get("source"))
                vektor = (via.get("cvss") or {}).get("vectorString")
                nalezy[ghsa] = (via.get("name", jmeno), via["severity"], via.get("range", ""),
                                bez_prihlaseni(vektor) if vektor else vektor_z_githubu(ghsa))
    return nalezy


def dotnet(sln):
    r = spust(["dotnet", "restore", sln])
    if r.returncode != 0:
        raise RuntimeError(f"dotnet restore {sln} selhal\n{r.stdout[-800:]}{r.stderr[-400:]}")
    r = spust(["dotnet", "list", sln, "package", "--vulnerable", "--include-transitive", "--format", "json"])
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"dotnet list {sln}: nečitelný výstup\n{r.stdout[-800:]}{r.stderr[-400:]}")
    if data.get("problems"):
        raise RuntimeError(f"dotnet list {sln}: {data['problems']}")
    nalezy = {}
    for projekt in data.get("projects", []):
        for fw in projekt.get("frameworks", []) or []:
            for druh in ("topLevelPackages", "transitivePackages"):
                for balicek in fw.get(druh, []) or []:
                    for v in balicek.get("vulnerabilities", []):
                        if v["severity"].lower() in VAZNE:
                            ghsa = v["advisoryurl"].rstrip("/").split("/")[-1]
                            nalezy[ghsa] = (balicek["id"], v["severity"].lower(), balicek["resolvedVersion"],
                                            vektor_z_githubu(ghsa))
    return nalezy


def main():
    prijate = prijata()
    vsechny = {}
    chyby = []
    zdroje = [("npm", d, npm) for d in os.environ.get("NPM", "").split()] + \
             [("nuget", s, dotnet) for s in os.environ.get("DOTNET", "").split()]
    if not zdroje:
        print("**Hlídka nemá co kontrolovat** — nastav `NPM` nebo `DOTNET`.")
        return 1
    for druh, kde, fce in zdroje:
        try:
            for ghsa, udaj in fce(kde).items():
                vsechny[ghsa] = (druh, kde) + udaj
        except (RuntimeError, OSError) as e:
            chyby.append(str(e))

    nove = {g: u for g, u in vsechny.items() if g not in prijate}
    zmizele = [g for g in prijate if g not in vsechny]

    if os.environ.get("NALEZY_SOUBOR"):
        seznam = [{"klic": g, "zavaznost": zav, "bez_prihlaseni": bez,
                   "text": f"{jmeno} {rozsah} ({druh} {kde}): {g}"}
                  for g, (druh, kde, jmeno, zav, rozsah, bez) in
                  sorted(nove.items(), key=lambda x: (x[1][3] != "critical", x[0]))]
        with open(os.environ["NALEZY_SOUBOR"], "w") as f:
            json.dump({"nalezy": seznam[:100], "celkem": len(seznam), "chyby": [c[:500] for c in chyby]},
                      f, ensure_ascii=False)

    print("Zkontrolováno: " + ", ".join(f"{d} `{k}`" for d, k, _ in zdroje))
    print()
    if nove:
        print("| upozornění | závažnost | balíček | kde | rozsah / verze |")
        print("|---|---|---|---|---|")
        for g, (druh, kde, jmeno, zav, rozsah, _) in sorted(nove.items()):
            odkaz = f"[{g}](https://github.com/advisories/{g})" if g.startswith("GHSA-") else g
            print(f"| {odkaz} | {zav} | {jmeno} | {druh} `{kde}` | {rozsah} |")
        print()
    for chyba in chyby:
        print("**Kontrola neproběhla:**")
        print("```")
        print(chyba)
        print("```")
    prijato_ted = [g for g in prijate if g in vsechny]
    if prijato_ted:
        print("Přijatá rizika, pořád přítomná: " + ", ".join(f"{g} ({prijate[g]})" for g in prijato_ted))
    if zmizele:
        print("Přijatá rizika, která už v projektu nejsou — smaž je z `.github/prijata-rizika.txt`: " + ", ".join(zmizele))
    if not nove and not chyby:
        print("Klid: žádné HIGH/CRITICAL mimo přijatá rizika.")
    if chyby:
        return 1
    return 3 if nove else 0


if __name__ == "__main__":
    sys.exit(main())
