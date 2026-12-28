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
