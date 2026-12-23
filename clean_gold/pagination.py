"""Read-only exchange observation pagination."""


def collect_pages(fetch, max_pages=100):
    records = []
    seen = set()
    cursor = None

    for _ in range(max_pages):
        page = fetch(after=cursor)

        if not isinstance(page, dict):
            raise ValueError("Invalid response envelope")

        rows = page.get("result")
        meta = page.get("meta", {})

        if not isinstance(rows, list):
            raise ValueError("Invalid result")

        if not isinstance(meta, dict):
            raise ValueError("Invalid metadata")

        records.extend(rows)
        cursor = meta.get("after")

        if not cursor:
            return records

        if not isinstance(cursor, str):
            raise ValueError("Invalid cursor")

        if cursor in seen:
            raise ValueError("Repeated pagination cursor")

        seen.add(cursor)

    raise ValueError("Incomplete observation")
