"""Показать ответ или полную ошибку одного RPC шлюза Hermes: rpc_err.py METHOD [JSON-параметры]."""
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(os.environ["LOCALAPPDATA"]) / "hermes" / "hermes-agent"))

async def main():
    from hermes_cli.gateway_client import connect_gateway
    async with connect_gateway() as gw:
        for method in sys.argv[1].split(","):
            try:
                res = await gw.rpc(method, **json.loads(sys.argv[2] if len(sys.argv) > 2 else "{}"))
                print(method, "OK", json.dumps(res, ensure_ascii=False, default=str)[:900])
            except Exception as exc:
                print(method, "ERR", type(exc).__name__, exc, {k: str(v)[:300] for k, v in vars(exc).items()})

asyncio.run(main())
