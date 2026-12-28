"""Alerte mandats FFTA : signale les nouveaux mandats par notification (ntfy.sh)."""
import json, os, re, sys, time
from pathlib import Path
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
import autres

URL = "https://www.ffta.fr/competitions"
DEPTS = [d.strip().upper() for d in os.getenv("DEPARTEMENTS", "75,77,78,91,92,93,94,95,50,14,61").split(",")]
PRIORITE = [d.strip() for d in os.getenv("PRIORITE", "75,77,78,91,92,93,94,95").split(",")]
DISCIPLINES = [d.strip().lower() for d in os.getenv("DISCIPLINES", "").split(",") if d.strip()]
TOPIC = os.getenv("NTFY_TOPIC", "")
VUS = Path("vus.json")
web = requests.Session()
web.headers["User-Agent"] = "AlerteMandats/1.0 (usage personnel)"

def page(url, params=None):
    r = web.get(url, params=params, timeout=30)
    r.raise_for_status()
    time.sleep(2)  # on ménage le site de la fédération
    return BeautifulSoup(r.text, "html.parser"), r.url

def filtres():
    """Le formulaire n'utilise pas le numéro du département : on lit ses options."""
    soup, _ = page(URL)
    for select in soup.find_all("select"):
        options = {o.get_text(" ", strip=True).lstrip("* "): o.get("value") for o in select.find_all("option")}
        trouves = [(d, v) for d in DEPTS for t, v in options.items() if re.match(rf"{d}\s*-", t)]
        if trouves:
            return select["name"], trouves
    sys.exit("Filtre département introuvable : le site a peut-être changé.")

def extraire(soup, base):
    epreuve = None
    for lien in soup.find_all("a", href=True):
        href, texte = urljoin(base, lien["href"]), lien.get_text(" ", strip=True)
        if "/epreuve/" in href and texte and texte != "Détail":
            titre = lien.find_parent(["h2", "h3"]) or lien
            date = titre.find_previous(string=re.compile(r"^\s*(Le|Du) \d"))
            discipline = titre.find_next(string=lambda s: s.strip() != "" and s.strip() != texte)
            epreuve = {"titre": texte, "lien": href,
                       "date": date.strip() if date else "",
                       "discipline": discipline.strip() if discipline else ""}
        elif "documents_epreuves" in href and epreuve:
            yield {**epreuve, "mandat": href}

def ffta():
    nom, valeurs = filtres()
    for dept, valeur in valeurs:
        url, params = URL, {nom: valeur}
        for _ in range(20):  # garde-fou de pagination
            soup, base = page(url, params)
            yield from ({**m, "departement": dept} for m in extraire(soup, base))
            suivant = soup.select_one('a[rel~="next"]')
            if not suivant:
                break
            url, params = urljoin(base, suivant["href"]), None

def inscript():
    soup, base = page("https://www.inscriptarc.fr/competitions")
    return autres.inscriptarc(soup, base, DEPTS)

def collecter():
    sources = {"FFTA": ffta, "Inscript'Arc": inscript}
    for s in json.loads(Path("sources.json").read_text(encoding="utf-8")):
        sources[s["nom"]] = lambda s=s: [{**m, "departement": s.get("departement", "")}
                                         for m in autres.tableaux(*page(s["url"]))]
    mandats, lues = {}, set()
    for source, lire in sources.items():
        try:
            trouves = list(lire())
        except (Exception, SystemExit) as erreur:  # une panne ne bloque pas les autres sources
            print(f"{source} : échec ({erreur})")
            continue
        print(f"{source} : {len(trouves)} mandats lus")
        if trouves:
            lues.add(source)
        for m in trouves:
            filtre = f"{m['discipline']} {m['titre']}".lower()
            if not DISCIPLINES or any(d in filtre for d in DISCIPLINES):
                mandats.setdefault(m["mandat"], {**m, "source": source,
                                               "favori": m["departement"] in PRIORITE})
    return mandats, lues

def notifier(titre, message, lien, favori=False):
    if not TOPIC:
        print(f"{titre}\n{message}\n{lien}\n")
        return
    requests.post("https://ntfy.sh/", timeout=30, json={
        "topic": TOPIC, "priority": 4 if favori else 3, "title": titre, "message": message, "click": lien,
    }).raise_for_status()

def main():
    mandats, lues = collecter()
    if not lues:
        sys.exit("Aucune source lisible : vérifiez la connexion ou les filtres.")
    Path("docs").mkdir(exist_ok=True)
    Path("docs/mandats.json").write_text(json.dumps(list(mandats.values()), ensure_ascii=False), encoding="utf-8")
    etat = json.loads(VUS.read_text()) if VUS.exists() else {"sources": [], "vus": []}
    if isinstance(etat, list):  # ancien format : seule la FFTA était suivie
        etat = {"sources": ["FFTA"], "vus": etat}
    vus = set(etat["vus"])
    # Ancien format : noms de sources seuls, suivis alors pour la Normandie.
    connues = {z for n in etat["sources"]
               for z in ([n] if ":" in n else [f"{n}:{d}" for d in ("50", "14", "61", "")])}

    def sauver():
        VUS.write_text(json.dumps({"sources": sorted(connues), "vus": sorted(vus)}))

    # Une source ou un département suivi pour la première fois est mémorisé sans rafale d'alertes.
    zone = lambda m: f"{m['source']}:{m['departement']}"
    ajoutes = [cle for cle, m in mandats.items() if zone(m) not in connues and cle not in vus]
    vus.update(ajoutes)
    for source in lues:
        connues.update(f"{source}:{d}" for d in DEPTS + [""])
    connues.update(zone(m) for m in mandats.values())
    if ajoutes:
        notifier("Nouvelles zones suivies", f"{len(ajoutes)} mandats déjà en ligne.", URL)
    # Les mandats d'Île-de-France partent en premier, avec une priorité haute.
    for cle, m in sorted(mandats.items(), key=lambda x: not x[1]["favori"]):
        if cle not in vus:
            etoile = "★ " if m["favori"] else ""
            notifier(f"{etoile}Nouveau mandat : {m['titre']}",
                     f"{m['date']} - {m['discipline']} ({m['source']})", cle, m["favori"])
            vus.add(cle)
            sauver()
    sauver()

if __name__ == "__main__":
    main()
