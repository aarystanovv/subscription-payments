"""Отправляет подписанный вебхук. Нужен, чтобы проверяющему не считать HMAC руками."""

import argparse
import asyncio
import json
import os

import httpx

from app.core.security import compute_signature


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--url", default=os.getenv("WEBHOOK_URL", "http://localhost:8000/webhook/payment")
    )
    parser.add_argument("--secret", default=os.getenv("WEBHOOK_SECRET", "dev-secret-change-me"))
    parser.add_argument("--payment-id", default="abc-123")
    parser.add_argument("--user-id", type=int, default=42)
    parser.add_argument("--amount", type=int, default=4900)
    parser.add_argument("--status", default="CONFIRMED")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--concurrent", action="store_true")
    args = parser.parse_args()

    body = json.dumps(
        {
            "payment_id": args.payment_id,
            "user_id": args.user_id,
            "amount": args.amount,
            "status": args.status,
        }
    ).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Signature": compute_signature(body, args.secret),
    }

    async with httpx.AsyncClient(timeout=10.0) as client:

        async def send(attempt: int) -> None:
            response = await client.post(args.url, content=body, headers=headers)
            print(f"[{attempt}] {response.status_code} {response.text}")

        if args.concurrent:
            await asyncio.gather(*(send(i + 1) for i in range(args.repeat)))
        else:
            for i in range(args.repeat):
                await send(i + 1)


if __name__ == "__main__":
    asyncio.run(main())
