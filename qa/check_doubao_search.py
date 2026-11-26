"""One-call production smoke check for the guarded Doubao search client."""

from __future__ import annotations

import asyncio
import os

from dotenv import load_dotenv

from doubao_search import DoubaoSearchClient


async def main() -> int:
    load_dotenv("/opt/geo-check/.env")
    client = DoubaoSearchClient(
        api_key=os.getenv("DOUBAO_SEARCH_API_KEY", ""),
        db_path=os.getenv("GEO_DB_PATH", "/var/lib/geo-check/geo.db"),
        monthly_limit=int(os.getenv("DOUBAO_SEARCH_MONTHLY_LIMIT", "480")),
    )
    results = await client.search("大家乐 KTV 山东省青岛市黄岛区 长江中路", count=6)
    print(f"search_ok results={len(results)}")
    return 0 if results else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
