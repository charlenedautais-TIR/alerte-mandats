"""Sources hors FFTA : tableaux des comités et Inscript'Arc."""
import re
from datetime import date, datetime
from urllib.parse import urljoin

MOT = re.compile(r"mandat|invitation", re.I)
JOUR = re.compile(r"\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2}")

def passe(texte):
    jours = [datetime.strptime(j, "%d/%m/%Y" if "/" in j else "%Y-%m-%d").date() for j in JOUR.findall(texte)]
    return bool(jours) and max(jours) < date.today()

def tableaux(soup, base):
    """Lit tout tableau dont les en-têtes nomment l'épreuve et un lien Mandat ou Invitation."""
    for table in soup.find_all("table"):
        entetes = []
        for tr in table.find_all("tr"):
            cases = tr.find_all(["td", "th"])
            textes = [c.get_text(" ", strip=True) for c in cases]
            if any("épreuve" in t.lower() for t in textes) and any(t.lower().startswith("date") for t in textes):
                entetes = [t.lower() for t in textes]
                continue
            ligne = dict(zip(entetes, textes))
            champ = lambda mot: next((v for k, v in ligne.items() if mot in k), "")
            jours = " - ".join(dict.fromkeys(v for k, v in ligne.items() if k.startswith("date") and v))
            if not ligne or passe(jours):
                continue
            if not champ("épreuve"):
                continue
            mandat = next((urljoin(base, a["href"]) for a in tr.find_all("a", href=True)
                           if MOT.fullmatch(a.get_text(strip=True))), "")
            yield {"titre": f"{champ('épreuve')} - {champ('lieu')}", "date": jours,
                   "discipline": champ("discipline"), "lien": base, "mandat": mandat}

def inscriptarc(soup, base, depts):
    """Le département se déduit du numéro d'affiliation du club organisateur."""
    for a in soup.find_all("a", href=True):
        if a.get_text(strip=True).lower() != "mandat":
            continue
        for bloc in a.parents:
            texte = bloc.get_text(" ", strip=True)
            clubs = re.findall(r"Affiliation FFTA n°\s*(\d{7})", texte)
            if clubs:
                break
        else:
            continue
        titre = bloc.find(["h1", "h2", "h3", "h4", "h5"])
        dept = clubs[0][2:4]
        jours = " - ".join(JOUR.findall(texte))
        if len(clubs) == 1 and titre and dept in depts and not passe(jours):
            yield {"titre": titre.get_text(" ", strip=True), "date": jours, "discipline": "",
                   "lien": base, "mandat": urljoin(base, a["href"])}

MOIS = ["jan", "f[ée]v", "mars", "avr", "mai", "juin", "juil", "ao[ûu]t", "sept", "oct", "nov", "d[ée]c"]

def jours_en_lettres(texte):
    """« 31 Octobre et 1 Novembre 2026 » devient « 2026-10-31 - 2026-11-01 »."""
    mois, an, jours = 0, 0, []
    for jour, nom, annee in reversed(re.findall(r"\b(\d{1,2})(?:er)?\b(?:\s+([^\W\d]+))?(?:\s+(20\d\d))?", texte)):
        an = int(annee) if annee else an
        mois = next((i for i, m in enumerate(MOIS, 1) if re.match(m, nom.lower())), mois)
        if mois and an:
            jours.append(date(an, mois, int(jour)).isoformat())
    return " - ".join(dict.fromkeys(sorted(jours)))

def cd94(soup, base, discipline):
    """Blocs « titre, Date, Lieu, Mandat, Maps » du comité du Val-de-Marne."""
    for a in soup.find_all("a", href=True):
        if a.get_text(strip=True) != "Mandat":
            continue
        morceaux = []
        for texte in a.find_all_previous(string=True, limit=60):
            if texte.strip() in ("Mandat", "Maps", "Inscriptions", "Contact"):
                break
            if texte.strip() and texte not in a.strings:
                morceaux.append(texte.strip())
        bloc = " ".join(" ".join(reversed(morceaux)).split())
        trouve = re.search(r"^(.*?)\s*Date\s*:\s*(.*?)(?:\s*Lieu\s*:|$)", bloc)
        if not trouve:
            continue
        titre, jours = trouve[1], jours_en_lettres(trouve[2])
        if not titre or not jours or passe(jours):
            continue
        m = {"titre": titre, "date": jours, "discipline": discipline, "lien": base,
             "mandat": urljoin(base, a["href"])}
        carte = a.find_next("a", string=re.compile(r"^\s*Maps\s*$"))
        gps = carte and re.search(r"destination=(-?[\d.]+),(?:%20|\s)*(-?[\d.]+)", carte["href"])
        if gps:
            m["position"] = [float(gps[1]), float(gps[2])]
        yield m

DISCIPLINES = [(r"beursault", "Tir beursault"), (r"campagne", "Tir en campagne"), (r"nature", "Tir Nature"),
               (r"\b3d\b", "Tir 3d"), (r"18 ?m|salle", "Tir à 18m"), (r"\btae\b|extérieur", "Tir à l'arc extérieur")]

def liste(soup, base):
    """Pages sans format commun : chaque lien « Mandat » avec la date de sa ligne."""
    for a in soup.find_all("a", href=True):
        if not re.fullmatch(r"mandats?", a.get_text(strip=True), re.I):
            continue
        bloc = a.find_parent("tr") or a.find_parent(["li", "p"])
        if not bloc:
            continue
        if len(bloc.find_all("a", string=re.compile(r"^\s*mandats?\s*$", re.I))) > 1:
            ligne = []
            for voisin in a.previous_siblings:
                if voisin.name == "br" or (voisin.name == "a" and re.fullmatch(r"\s*mandats?\s*", voisin.get_text(), re.I)):
                    break
                ligne.append(voisin.get_text(" ", strip=True))
            texte = " ".join(" ".join(reversed(ligne)).split())
        else:
            texte = " ".join(bloc.get_text(" ", strip=True).split())
        chiffres = re.findall(r"(\d\d)/(\d\d)/(20\d\d|\d\d)", texte)
        if chiffres:
            jours = " - ".join(sorted({f"{2000 + int(an) % 100}-{mo}-{j}" for j, mo, an in chiffres}))
        else:
            jours = jours_en_lettres(texte)
        if not jours or passe(jours):
            continue
        titre = re.sub(r"\d\d/\d\d/(20)?\d\d|\b(mandats?|résultats?|classement|règlement)\b|_\d+_", " ", texte, flags=re.I)
        discipline = next((nom for motif, nom in DISCIPLINES if re.search(motif, texte, re.I)), "")
        yield {"titre": " ".join(titre.split())[:90], "date": jours, "discipline": discipline,
               "lien": base, "mandat": urljoin(base, a["href"])}
