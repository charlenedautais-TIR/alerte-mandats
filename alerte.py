#!/usr/bin/env python3
"""Surveille les mandats de concours et envoie des alertes ntfy par profil via Supabase."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

CODES_DOM_TOM = {
    "971", "972", "973", "974", "975", "976", "977", "978",
    "986", "987", "988",
}

DEFAULT_MANDATS_PATH = Path("docs/mandats.json")
DEFAULT_NTFY_BASE_URL = "https://ntfy.sh"


def normaliser_dept(valeur: Any) -> str:
    return str(valeur or "").strip().upper()


def extraire_dept(concours: dict[str, Any]) -> str:
    for champ in ("departement", "dept"):
        if concours.get(champ):
            return normaliser_dept(concours[champ])
    cp = str(concours.get("cp") or concours.get("code_postal") or "").strip()
    if re.match(r"^(97|98)\d{3}", cp):
        return cp[:3]
    if re.match(r"^\d{5}", cp):
        return cp[:2]
    return ""


def est_metropole(concours: dict[str, Any]) -> bool:
    dept = extraire_dept(concours)
    return bool(dept) and dept not in CODES_DOM_TOM


def charger_mandats(chemin: Path) -> dict[str, dict[str, Any]]:
    bruts = json.loads(chemin.read_text(encoding="utf-8"))
    if not isinstance(bruts, list):
        raise ValueError(f"{chemin} doit contenir une liste JSON.")
    concours_par_id: dict[str, dict[str, Any]] = {}
    for item in bruts:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("id") or "").strip()
        if not cid or not est_metropole(item):
            continue
        concours_par_id[cid] = item
    return concours_par_id


def detecter_statut_special(concours: dict[str, Any]) -> str:
    texte = " ".join(
        str(concours.get(k) or "")
        for k in ("titre", "date", "discipline", "statut")
    ).lower()
    if re.search(r"annul[ée]", texte):
        return "annule"
    if re.search(r"report[ée]", texte):
        return "reporte"
    return "normal"


def empreinte_concours(concours: dict[str, Any]) -> str:
    mandat = str(concours.get("mandat") or "").strip()
    payload = {
        "a_mandat": bool(mandat),
        "mandat": mandat,
        "date": str(concours.get("date") or "").strip(),
        "statut": str(concours.get("statut") or "").strip(),
        "alerte_statut": detecter_statut_special(concours),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class SupabaseClient:
    def __init__(self, url: str, service_key: str, timeout: int = 20) -> None:
        clean_url = url.strip().rstrip("/")
        clean_key = service_key.strip()
        self.base_url = clean_url + "/rest/v1"
        self.timeout = timeout
        self.headers = {
            "apikey": clean_key,
            "Authorization": f"Bearer {clean_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _log_http_error(self, prefix: str, table: str, resp: requests.Response) -> None:
        try:
            body: Any = resp.json()
        except ValueError:
            body = resp.text[:500]
        apikey = self.headers.get("apikey", "")
        auth = self.headers.get("Authorization", "")
        print(
            f"[{prefix}] {resp.status_code} {table} "
            f"apikey_len={len(apikey)} auth_prefix={auth[:14]!r} body={body!r}",
            file=sys.stderr,
        )

    def get_rows(self, table: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        resp = requests.get(
            f"{self.base_url}/{table}",
            headers=self.headers,
            params=params or {"select": "*"},
            timeout=self.timeout,
        )
        if not resp.ok:
            self._log_http_error("SB ERR", table, resp)
            resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, list) else []

    def upsert_rows(
        self,
        table: str,
        rows: list[dict[str, Any]],
        on_conflict: str,
    ) -> None:
        if not rows:
            return
        headers = {
            **self.headers,
            "Prefer": "resolution=merge-duplicates,return=minimal",
        }
        resp = requests.post(
            f"{self.base_url}/{table}",
            headers=headers,
            params={"on_conflict": on_conflict},
            json=rows,
            timeout=self.timeout,
        )
        if not resp.ok:
            self._log_http_error("SB UPSERT ERR", table, resp)
            resp.raise_for_status()


def extraire_code_profil(row: dict[str, Any]) -> str:
    for champ in ("profil_code", "code_profil", "code", "profil", "id"):
        val = str(row.get(champ) or "").strip()
        if val:
            return val
    return ""


def extraire_concours_id(row: dict[str, Any]) -> str:
    for champ in ("concours_id", "mandat_id", "id_concours"):
        val = str(row.get(champ) or "").strip()
        if val:
            return val
    return ""


def extraire_topic(row: dict[str, Any]) -> str:
    for champ in ("ntfy_topic", "topic_ntfy", "topic"):
        val = str(row.get(champ) or "").strip()
        if val:
            return val
    return ""


def construire_message(
    concours: dict[str, Any],
    ancien_etat: dict[str, Any] | None,
    nouvelle_empreinte: str,
) -> tuple[str, str]:
    titre_concours = str(concours.get("titre") or concours.get("ville") or concours.get("id")).strip()
    dept = extraire_dept(concours)
    date_txt = str(concours.get("date") or "").strip()
    mandat = str(concours.get("mandat") or "").strip()
    statut_spe = detecter_statut_special(concours)

    ancien_hash = str((ancien_etat or {}).get("empreinte") or (ancien_etat or {}).get("hash") or "")
    ancien_mandat = bool((ancien_etat or {}).get("a_mandat") or (ancien_etat or {}).get("has_mandat"))

    if not ancien_hash:
        entete = "Mandat disponible" if mandat else "Concours suivi"
    elif statut_spe == "annule":
        entete = "Concours annulé"
    elif statut_spe == "reporte":
        entete = "Concours reporté"
    elif mandat and not ancien_mandat:
        entete = "Nouveau mandat disponible"
    else:
        entete = "Mise à jour concours"

    prefix = f"[{dept}] " if dept else ""
    titre_notif = f"{prefix}{entete}"
    lignes = [titre_concours]
    if date_txt:
        lignes.append(f"Date : {date_txt}")
    if mandat:
        lignes.append(f"Mandat : {mandat}")
    elif nouvelle_empreinte:
        lignes.append("Mandat non encore publié")
    return titre_notif, "\n".join(lignes)


def envoyer_ntfy(
    base_url: str,
    topic: str,
    titre: str,
    message: str,
    click_url: str = "",
    timeout: int = 15,
) -> None:
    topic_propre = re.sub(r"[^a-zA-Z0-9_-]", "", topic.strip())
    if not topic_propre:
        return
    headers = {
        "Title": quote(titre, safe=""),
        "Priority": "default",
    }
    if click_url.startswith("https://"):
        headers["Click"] = click_url
    resp = requests.post(
        f"{base_url.rstrip('/')}/{topic_propre}",
        data=message.encode("utf-8"),
        headers=headers,
        timeout=timeout,
    )
    resp.raise_for_status()


def executer(mandats_path: Path, dry_run: bool = False) -> int:
    sb_url = os.environ.get("SUPABASE_URL", "").strip()
    service_key = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
    fallback_topic = os.environ.get("NTFY_TOPIC", "").strip()
    ntfy_base = os.environ.get("NTFY_BASE_URL", DEFAULT_NTFY_BASE_URL).strip()

    if not sb_url or not service_key:
        print("Erreur : SUPABASE_URL et SUPABASE_SERVICE_KEY sont requis.", file=sys.stderr)
        return 1

    concours_par_id = charger_mandats(mandats_path)
    sb = SupabaseClient(sb_url, service_key)

    profils_rows = sb.get_rows("profils", {"select": "*"})
    suivis_rows = sb.get_rows("suivis", {"select": "*"})
    etats_rows = sb.get_rows("alerte_etats", {"select": "*"})

    topics_par_profil: dict[str, str] = {}
    for row in profils_rows:
        code = extraire_code_profil(row)
        if code:
            topic = extraire_topic(row)
            if topic:
                topics_par_profil[code] = topic

    abonnes_par_concours: dict[str, list[str]] = defaultdict(list)
    for row in suivis_rows:
        if row.get("actif") is False or row.get("suivi") is False:
            continue
        code = extraire_code_profil(row)
        cid = extraire_concours_id(row)
        if code and cid and cid in concours_par_id:
            if code not in abonnes_par_concours[cid]:
                abonnes_par_concours[cid].append(code)

    etats_par_cle: dict[tuple[str, str], dict[str, Any]] = {}
    for row in etats_rows:
        code = extraire_code_profil(row)
        cid = extraire_concours_id(row)
        if code and cid:
            etats_par_cle[(code, cid)] = row

    maintenant = datetime.now(timezone.utc).isoformat()
    mises_a_jour_etats: list[dict[str, Any]] = []
    notifications_envoyees = 0

    for cid, concours in concours_par_id.items():
        nouvelle_empreinte = empreinte_concours(concours)
        abonnes = abonnes_par_concours.get(cid, [])
        mandat_url = str(concours.get("mandat") or "").strip()
        statut_spe = detecter_statut_special(concours)

        for code in abonnes:
            ancien_etat = etats_par_cle.get((code, cid))
            ancien_empreinte = str(
                (ancien_etat or {}).get("empreinte")
                or (ancien_etat or {}).get("hash")
                or ""
            )
            if nouvelle_empreinte == ancien_empreinte:
                continue

            if mandat_url or statut_spe in ("annule", "reporte"):
                titre_notif, corps_notif = construire_message(concours, ancien_etat, nouvelle_empreinte)
                topic = topics_par_profil.get(code) or fallback_topic
                if topic:
                    if dry_run:
                        print(f"[DRY-RUN] {code} -> {topic} | {titre_notif} | {concours.get('titre')}")
                    else:
                        envoyer_ntfy(ntfy_base, topic, titre_notif, corps_notif, click_url=mandat_url)
                    notifications_envoyees += 1

            mises_a_jour_etats.append(
                {
                    "profil_code": code,
                    "concours_id": cid,
                    "empreinte": nouvelle_empreinte,
                    "a_mandat": bool(mandat_url),
                    "mandat_url": mandat_url or None,
                    "statut_detecte": statut_spe,
                    "mis_a_jour_le": maintenant,
                }
            )

    if not dry_run and mises_a_jour_etats:
        sb.upsert_rows("alerte_etats", mises_a_jour_etats, on_conflict="profil_code,concours_id")

    print(
        f"Terminé : {len(concours_par_id)} concours métropole, "
        f"{len(mises_a_jour_etats)} état(s) mis à jour, "
        f"{notifications_envoyees} notification(s) envoyée(s)."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Envoi des alertes ntfy par profil.")
    parser.add_argument("--mandats", type=Path, default=DEFAULT_MANDATS_PATH)
    parser.add_argument("--dry-run", action="store_true", help="Simule sans envoyer ni écrire en base.")
    args = parser.parse_args()
    return executer(args.mandats, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
