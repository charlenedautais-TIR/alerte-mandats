import hashlib
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
MANDATS_PATH = Path(os.environ.get("MANDATS_PATH", "docs/mandats.json"))


def sb_request(method: str, path: str, payload=None):
    url = f"{SUPABASE_URL}/rest/v1/{path.lstrip('/')}"
    headers = {
        "apikey": SUPABASE_SERVICE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_KEY}",
        "Content-Type": "application/json",
    }
    if method in ("POST", "PATCH"):
        headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = resp.read().decode("utf-8")
        return json.loads(body) if body else None


def charger_mandats() -> dict[str, dict]:
    items = json.loads(MANDATS_PATH.read_text(encoding="utf-8"))
    par_id = {}
    for m in items:
        cid = str(m.get("id") or "")
        if cid:
            par_id[cid] = m
    return par_id


def empreinte_concours(m: dict) -> str:
    socle = json.dumps(
        {
            "date": m.get("date", ""),
            "mandat": m.get("mandat", ""),
            "statut": m.get("statut", ""),
            "titre": m.get("titre", ""),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(socle.encode("utf-8")).hexdigest()


def envoyer_ntfy(topic: str, titre: str, message: str, lien: str = ""):
    if not topic:
        return
    headers = {
        "Title": titre[:120],
        "Tags": "bow_and_arrow",
    }
    if lien.startswith("https://"):
        headers["Click"] = lien
    req = urllib.request.Request(
        f"https://ntfy.sh/{urllib.parse.quote(topic.strip())}",
        data=message.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15):
        pass


def envoyer_whatsapp_callmebot(phone: str, apikey: str, message: str):
    if not phone or not apikey:
        return
    query = urllib.parse.urlencode({
        "phone": phone.strip(),
        "apikey": apikey.strip(),
        "text": message[:1000],
    })
    url = f"https://api.callmebot.com/whatsapp.php?{query}"
    with urllib.request.urlopen(url, timeout=20):
        pass


def main():
    mandats = charger_mandats()
    profils = sb_request("GET", "profils?select=code,ntfy_topic,whatsapp_phone,whatsapp_apikey") or []
    suivis = sb_request("GET", "suivis?select=profil_code,concours_id") or []
    etats = sb_request("GET", "alerte_etats?select=profil_code,concours_id,empreinte") or []

    suivis_par_profil: dict[str, list[str]] = {}
    for s in suivis:
        suivis_par_profil.setdefault(s["profil_code"], []).append(s["concours_id"])

    etats_map = {(e["profil_code"], e["concours_id"]): e["empreinte"] for e in etats}

    for p in profils:
        code = p["code"]
        ids = suivis_par_profil.get(code, [])
        if not ids:
            continue

        alertes = []
        nouveaux_etats = []
        for cid in ids:
            m = mandats.get(cid)
            if not m:
                continue
            fp = empreinte_concours(m)
            ancien = etats_map.get((code, cid))
            if ancien != fp:
                raison = "Nouveau mandat" if m.get("mandat") else "Mise à jour"
                alertes.append(f"- {m.get('titre', cid)} ({m.get('date', '')}) : {raison}")
                nouveaux_etats.append({
                    "profil_code": code,
                    "concours_id": cid,
                    "empreinte": fp,
                })

        if not alertes:
            continue

        premier = mandats.get(nouveaux_etats[0]["concours_id"], {})
        lien = premier.get("mandat") or premier.get("lien") or ""
        texte = f"Concours suivis ({code}) :\n" + "\n".join(alertes)

        if p.get("ntfy_topic"):
            envoyer_ntfy(p["ntfy_topic"], "Alerte concours tir à l'arc", texte, lien)
        if p.get("whatsapp_phone") and p.get("whatsapp_apikey"):
            envoyer_whatsapp_callmebot(p["whatsapp_phone"], p["whatsapp_apikey"], texte)

        sb_request("POST", "alerte_etats", nouveaux_etats)


if __name__ == "__main__":
    main()
