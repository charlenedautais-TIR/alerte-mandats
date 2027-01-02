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

    def get_rows(self, table: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        url = f"{self.base_url}/{table}"
        resp = requests.get(
            url,
            headers=self.headers,
            params=params or {"select": "*"},
            timeout=self.timeout,
        )
        if not resp.ok:
            try:
                body = resp.json()
            except ValueError:
                body = resp.text[:500]
            print(
                f"[SB ERR] {resp.status_code} {table} "
                f"apikey_len={len(self.headers['apikey'])} "
                f"auth_prefix={self.headers['Authorization'][:14]} "
                f"body={body!r}",
                file=sys.stderr,
            )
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
            print(f"[SB UPSERT ERR] {resp.status_code} {table} body={resp.text[:500]!r}", file=sys.stderr)
            resp.raise_for_status()
