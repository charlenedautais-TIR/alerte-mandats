"""Alerte mandats FFTA : signale les nouveaux mandats par notification (ntfy.sh)."""
import hashlib, json, os, re, sys, time
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
import autres

URL = "https://www.ffta.fr/competitions"
DEPTS = [d.strip().upper() for d in os.getenv("DEPARTEMENTS", "").split(",") if d.strip()]
if DEPTS == ["TOUS"]:
    DEPTS = [f"{n:02}" for n in range(1, 96) if n != 20] + ["2A", "2B", "971", "972", "973", "974", "976", "988"]
PRIORITE = [d.strip() for d in os.getenv("PRIORITE", "75,77,78,91,92,93,94,95").split(",")]
DISCIPLINES = [d.strip().lower() for d in os.getenv("DISCIPLINES", "").split(",") if d.strip()]
TOPIC = os.getenv("NTFY_TOPIC", "")
VUS = Path("vus.json")
SITES_CLUBS_FICHIER = Path("sites_clubs.json")
web = requests.Session()
web.headers["User-Agent"] = "AlerteMandats/1.0 (usage personnel)"

def charger_sites_clubs():
    if not SITES_CLUBS_FICHIER.exists():
        return {}
    try:
        data = json.loads(SITES_CLUBS_FICHIER.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

SITES_CLUBS = charger_sites_clubs()

def nettoyer_site_club(url):
    if not url:
        return ""
    url = str(url).strip()
    if url.startswith("http://"):
        url = "https://" + url[7:]
    if not url.startswith("https://"):
        return ""
    hote = urlparse(url).netloc.lower()
    if not hote or "ffta.fr" in hote or "inscriptarc.fr" in hote:
        return ""
    return url

def page(url, params=None):
    for essai in range(3):
        try:
            r = web.get(url, params=params, timeout=30)
            r.raise_for_status()
            break
        except requests.RequestException:
            if essai == 2:
                raise
            time.sleep(10)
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
    """Tous les concours, avec ou sans mandat."""
    epreuve = None
    for lien in soup.find_all("a", href=True):
        href, texte = urljoin(base, lien["href"]), lien.get_text(" ", strip=True)
        if "/epreuve/" in href and texte and texte != "Détail":
            if epreuve:
                yield epreuve
            titre = lien.find_parent(["h2", "h3"]) or lien
            date = titre.find_previous(string=re.compile(r"^\s*(Le|Du) \d"))
            discipline = titre.find_next(string=lambda t: t.strip() != "" and t.strip() != texte)
            epreuve = {
                "id": "ffta-" + href.rstrip("/").split("/")[-1],
                "titre": texte,
                "lien": href,
                "date": date.strip() if date else "",
                "discipline": discipline.strip() if discipline else "",
                "mandat": "",
                "site": "",
            }
        elif "documents_epreuves" in href and epreuve:
            epreuve["mandat"] = href
        elif epreuve and not epreuve["site"]:
            candidat = nettoyer_site_club(href)
            if candidat and not candidat.lower().endswith(".pdf"):
                epreuve["site"] = candidat
    if epreuve:
        yield epreuve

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
                                         for m in (autres.cd94(*page(s["url"]), s["discipline"]) if s.get("format") == "cd94"
                                                   else autres.liste(*page(s["url"])) if s.get("format") == "liste"
                                                   else autres.tableaux(*page(s["url"])))]
    mandats, lues = {}, set()
    for source, lire in sources.items():
        try:
            trouves = list(lire())
        except (Exception, SystemExit) as erreur:  # une panne ne bloque pas les autres sources
            print(f"{source} : échec ({erreur})")
            continue
        print(f"{source} : {len(trouves)} concours lus")
        if trouves:
            lues.add(source)
        for m in trouves:
            filtre = f"{m['discipline']} {m['titre']}".lower()
            if not DISCIPLINES or any(d in filtre for d in DISCIPLINES):
                cle = m.get("id") or "c-" + hashlib.sha1(
                    f"{source}|{m['titre']}|{m['date']}|{m['discipline']}".encode()).hexdigest()[:10]
                site = nettoyer_site_club(
                    m.get("site") or m.get("club_url") or m.get("url_club") or m.get("site_club")
                ) or nettoyer_site_club(SITES_CLUBS.get(cle, ""))
                mandats.setdefault(cle, {
                    **m,
                    "id": cle,
                    "source": source,
                    "favori": m["departement"] in PRIORITE,
                    "site": site,
                })
    return mandats, lues

def notifier(titre, message, lien, favori=False):
    if not TOPIC:
        print(f"{titre}\n{message}\n{lien}\n")
        return
    requests.post("https://ntfy.sh/", timeout=30, json={
        "topic": TOPIC, "priority": 4 if favori else 3, "title": titre, "message": message, "click": lien,
    }).raise_for_status()

def localiser(concours):
    """Ajoute les coordonnées de la commune (geo.api.gouv.fr), en réutilisant celles déjà trouvées."""
    fichier, connus = Path("docs/mandats.json"), {}
    if fichier.exists():
        connus = {m.get("commune"): m["position"]
                  for m in json.loads(fichier.read_text(encoding="utf-8")) if m.get("position")}
    for m in concours.values():
        separateur = " à " if m["id"].startswith("ffta-") else " - "
        ville = m["titre"].rsplit(separateur, 1)[-1].strip() if separateur in m["titre"] else ""
        if not ville or not m["departement"]:
            continue
        cle = m["commune"] = f"{m['departement']}|{ville.upper()}"
        if cle not in connus:
            try:
                r = web.get("https://geo.api.gouv.fr/communes", timeout=30, params={
                    "nom": ville, "codeDepartement": m["departement"], "fields": "centre", "limit": 1})
                r.raise_for_status()
                trouve = r.json()
                connus[cle] = trouve[0]["centre"]["coordinates"][::-1] if trouve else None
                time.sleep(0.1)
            except requests.RequestException as erreur:
                print(f"Localisation impossible pour {ville} : {erreur}")
                continue
        if connus[cle]:
            m["position"] = connus[cle]

def nommer(concours):
    fichier, connus = Path("docs/mandats.json"), {}
    if fichier.exists():
        connus = {str(m.get("position")): m["ville"]
                  for m in json.loads(fichier.read_text(encoding="utf-8")) if m.get("ville")}
    for m in concours.values():
        if not m.get("position") or m.get("commune"):
            continue
        cle = str(m["position"])
        if cle not in connus:
            try:
                r = web.get("https://geo.api.gouv.fr/communes", timeout=30,
                            params={"lat": m["position"][0], "lon": m["position"][1], "fields": "nom"})
                r.raise_for_status()
                connus[cle] = r.json()[0]["nom"] if r.json() else ""
            except requests.RequestException as erreur:
                print(f"Commune introuvable : {erreur}")
                continue
        if connus[cle]:
            m["ville"] = connus[cle]

def main():
    concours, lues = collecter()
    if not lues:
        sys.exit("Aucune source lisible : vérifiez la connexion ou les filtres.")
    Path("docs").mkdir(exist_ok=True)
    localiser(concours)
    nommer(concours)
    Path("docs/mandats.json").write_text(json.dumps(list(concours.values()), ensure_ascii=False), encoding="utf-8")
    etat = json.loads(VUS.read_text()) if VUS.exists() else {}
    if not isinstance(etat, dict) or "envoyes" not in etat:
        notifier("Alertes au choix activées", "Choisissez vos concours avec le bouton Suivre.", URL)
        etat = {"envoyes": []}
    envoyes = set(etat["envoyes"])

    def sauver():
        VUS.write_text(json.dumps({"envoyes": sorted(envoyes)}))

    fichier = Path("docs/suivis.txt")
    suivis = fichier.read_text(encoding="utf-8").split() if fichier.exists() else []
    print(f"{len(suivis)} concours suivis")
    for cle in suivis:
        m = concours.get(cle)
        if m and m["mandat"] and f"{cle} {m['mandat']}" not in envoyes:
            notifier(f"Mandat disponible : {m['titre']}", f"{m['date']} - {m['discipline']}",
                     m["mandat"])
            envoyes.add(f"{cle} {m['mandat']}")
            sauver()
    sauver()

if __name__ == "__main__":
    main()
