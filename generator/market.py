"""Market data: crypto prices and FX rates.

Two views of the same market are produced:

* The exchange's own internal prices, with no gaps, used to price simulated trades.
  An exchange always knows its own price.
* The external market data API feed (prices.csv, fx_rates.csv), which is what the data
  platform loads for reporting conversions. It has outages, and FX has no weekend data
  because FX markets close from Friday 22:00 to Sunday 22:00 UTC.

The gap between the two is what the freshness tags (present, hour, day, stale) measure.
"""

import math
import random
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from . import config as c


def price_precision(price: Decimal) -> Decimal:
    """Exchanges quote cheap assets with more decimal places."""
    return c.Q2 if price >= 10 else Decimal("0.0001")


class Market:
    def __init__(self, seed: int):
        self.start = c.WINDOW_START
        self.end = c.CUTOFF_2
        self._build_prices(random.Random(f"{seed}:prices"))
        self._build_fx(random.Random(f"{seed}:fx"))

    # ------------------------------------------------------------------ prices
    def _build_prices(self, rng: random.Random) -> None:
        steps = int((self.end - self.start) / c.PRICE_INTERVAL)
        steps_per_year = 365 * 24 * 12
        self.candles: dict[str, list[tuple[Decimal, Decimal, Decimal, Decimal, Decimal]]] = {}
        for asset, spec in c.CRYPTO.items():
            sigma = spec["annual_vol"] / math.sqrt(steps_per_year)
            close = float(spec["start_usd"])
            rows = []
            for _ in range(steps):
                open_ = close
                if asset == "USDC":
                    close = min(1.003, max(0.997, 1 + rng.gauss(0, 0.0004)))
                    wick = 0.0002
                else:
                    close = open_ * math.exp(rng.gauss(0, sigma))
                    wick = sigma * 0.5
                high = max(open_, close) * (1 + abs(rng.gauss(0, wick)))
                low = min(open_, close) * (1 - abs(rng.gauss(0, wick)))
                volume = rng.lognormvariate(math.log(5_000_000 / float(spec["start_usd"])), 0.6)
                q = Decimal("0.000001") if asset == "USDC" else c.Q2
                rows.append(tuple(
                    Decimal(str(v)).quantize(q, ROUND_HALF_UP) for v in (open_, high, low, close)
                ) + (Decimal(str(volume)).quantize(Decimal("0.0001"), ROUND_HALF_UP),))
            self.candles[asset] = rows

    def usd_price(self, asset: str, t: datetime) -> Decimal:
        """The exchange's internal USD price at time t (close of the 5-minute candle)."""
        idx = int((t - self.start) / c.PRICE_INTERVAL)
        idx = max(0, min(idx, len(self.candles[asset]) - 1))
        return self.candles[asset][idx][3]

    # ---------------------------------------------------------------------- fx
    def _build_fx(self, rng: random.Random) -> None:
        hours = int((self.end - self.start) / timedelta(hours=1))
        sigma = 0.08 / math.sqrt(365 * 24)
        self.fx: dict[str, list[Decimal]] = {}
        for ccy, start in c.FX_START.items():
            rate = float(start)
            series = []
            for h in range(hours):
                t = self.start + timedelta(hours=h)
                if is_fx_market_open(t):
                    rate *= math.exp(rng.gauss(0, sigma))
                series.append(Decimal(str(rate)).quantize(c.Q6, ROUND_HALF_UP))
            self.fx[ccy] = series

    def gbp_rate(self, ccy: str, t: datetime) -> Decimal:
        """1 GBP = x ccy at time t (internal, continuous)."""
        if ccy == "GBP":
            return Decimal(1)
        idx = int((t - self.start) / timedelta(hours=1))
        idx = max(0, min(idx, len(self.fx[ccy]) - 1))
        return self.fx[ccy][idx]

    def price(self, asset: str, quote: str, t: datetime) -> Decimal:
        """Internal execution price of asset in a fiat quote currency."""
        usd = self.usd_price(asset, t)
        gbp = usd / self.gbp_rate("USD", t)
        raw = gbp * self.gbp_rate(quote, t)
        return raw.quantize(price_precision(raw), ROUND_HALF_UP)

    # ------------------------------------------------------ external API feeds
    def price_feed_rows(self):
        """5-minute candles as the external API returns them, minus outage windows."""
        for asset, rows in self.candles.items():
            for i, (o, h, lo, cl, vol) in enumerate(rows):
                t = self.start + i * c.PRICE_INTERVAL
                if in_outage(t):
                    continue
                yield {
                    "asset_code": asset,
                    "quote_currency": "USD",
                    "open_time": int(t.timestamp()),  # epoch seconds, as the API sends it
                    "open": o, "high": h, "low": lo, "close": cl, "volume": vol,
                }

    def fx_feed_rows(self):
        """Hourly FX rates, weekdays only (the FX market is closed at weekends)."""
        hours = len(next(iter(self.fx.values())))
        for h in range(hours):
            t = self.start + timedelta(hours=h)
            if not is_fx_market_open(t):
                continue
            for ccy in self.fx:
                yield {
                    "rate_hour": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "base_currency": "GBP",
                    "quote_currency": ccy,
                    "rate": self.fx[ccy][h],
                }


def is_fx_market_open(t: datetime) -> bool:
    """FX trades 24/5: closed from Friday 22:00 to Sunday 22:00 UTC."""
    wd, hour = t.weekday(), t.hour
    if wd == 4 and hour >= 22:
        return False
    if wd == 5:
        return False
    return not (wd == 6 and hour < 22)


def in_outage(t: datetime) -> bool:
    return any(start <= t < start + length for start, length in c.PRICE_OUTAGES)
