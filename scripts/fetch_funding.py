"""下载 Binance USD-M BTCUSDT 资金费率全历史（归档 + REST 增量）到 data/futures/funding.parquet。"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from datetime import date, datetime, timezone
from btc_confluence.core.config import load_config, resolve as resolve_path
from btc_confluence.data_ingest.archive import futures_funding_months
from btc_confluence.data_ingest.updater import update_funding

cfg = load_config()
base = cfg["data"]["archive_base_url"]
df = futures_funding_months(base, cfg["data"]["symbol"], date(2019, 9, 1), datetime.now(timezone.utc).date())
p = resolve_path(cfg["data"].get("funding_path", "data/futures/funding.parquet")); p.parent.mkdir(parents=True, exist_ok=True)
df.to_parquet(p); print("archive rows", len(df), df.index.min(), df.index.max())
print("rest new", update_funding(cfg))
