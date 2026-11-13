"""WebSocket kline incremental updater (GrokBot).

Subscribes to <symbol>@kline_<interval>; only messages with k.x == true (bar CLOSED) are persisted, through the
same clean_klines/merge path as REST history. On (re)connect it first REST-backfills any gap since the last stored
bar, so the store never has holes caused by disconnects. Read-only public stream; no keys, no orders.
"""
from __future__ import annotations
import json
import time
import pandas as pd
from ..data_store.clean import clean_klines, merge_klines
from ..data_store import store


def kline_msg_to_row(k: dict) -> dict:
    return {"open_time_ms": int(k["t"]), "open": float(k["o"]), "high": float(k["h"]), "low": float(k["l"]),
            "close": float(k["c"]), "volume": float(k["v"]), "quote_volume": float(k["q"]), "trades": int(k["n"]),
            "taker_buy_base": float(k["V"]), "taker_buy_quote": float(k["Q"])}


def run(cfg: dict, raw_path, backfill_fn, logger, max_messages: int | None = None, on_closed_bar=None):
    import websocket  # websocket-client
    sym = cfg["data"]["symbol"].lower()
    iv = cfg["data"]["base_interval"]          # stream the base (1m) interval into the 1m store
    ims = cfg["data"]["base_interval_ms"]
    n = 0
    while True:
        for base in cfg["data"]["ws_urls"]:
            url = f"{base}/{sym}@kline_{iv}"
            try:
                backfill_fn()  # REST gap-fill before streaming
                logger.info("connecting %s", url)
                ws = websocket.create_connection(url, timeout=30)
                while True:
                    msg = json.loads(ws.recv())
                    n += 1
                    k = msg.get("k", {})
                    if k.get("x"):
                        row = pd.DataFrame([kline_msg_to_row(k)])
                        new = clean_klines(row, ims, now_ms=int(k["T"]) + 1, logger=logger)
                        df = merge_klines(store.read(raw_path), new)
                        store.write(df, raw_path)
                        logger.info("closed bar stored %s close=%s rows=%d", new.index[-1], k["c"], len(df))
                        if on_closed_bar:
                            on_closed_bar(df)
                    if max_messages and n >= max_messages:
                        ws.close()
                        return n
            except Exception as e:  # noqa
                logger.warning("ws %s error: %s; trying next endpoint", url, e)
                time.sleep(3)
