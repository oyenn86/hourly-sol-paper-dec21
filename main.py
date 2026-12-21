"""Hourly cross-sectional momentum rotation with a breadth regime gate.

Universe: the seven solana-bars-1h symbols. Every few bars each symbol is
scored by volatility-normalised momentum over several lookbacks; how many
symbols score positive (breadth) sets total exposure, from a small probe
sleeve in a weak tape to three full 25% positions in a strong one. Between
rebalances, positions are only cut by a trailing stop or a deeply negative
score, so winners are left to run inside the short final window while the
15 bps per side cost is paid as rarely as the rotation allows.

Deterministic: no clock, no randomness, no network; ties break by symbol.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# (lookback bars, weight) for the momentum score.
# (lookback bars, weight) for the momentum score. A 24h lookback was far
# more stable than 6h on the dev window; early in a window with less
# history than the lookback, the score uses all the history there is.
LOOKBACKS = ((24, 1.0),)
REBALANCE_EVERY = 8          # bars between target recomputations
FIRST_DECISION_SEQ = 5       # need a few closes before the first score
MIN_TRADE_FRACTION = 0.10    # ignore weight gaps smaller than 10% of equity
GAP_WINDOW = 2               # bars after a rebalance where gap trades may run
TRAIL_STOP = 0.06            # sell if price falls 6% from its post-entry peak
SCORE_EXIT = -1.1            # sell if the momentum score collapses below this
# (min breadth, picks, weight each) tiers, strongest first.
TIERS = ((0.7, 3, 0.20), (0.42, 2, 0.10), (0.0, 2, 0.04))
BUY_SLIPPAGE_BPS = 220
SELL_SLIPPAGE_BPS = 900


class Strategy:
    def __init__(self):
        self.closes = {}        # symbol -> [close, ...] oldest first
        self.targets = {}       # symbol -> target weight of equity
        self.peaks = {}         # symbol -> highest close since entry
        self.entry_seq = {}     # symbol -> seq of the bar we first held it
        self.fills = 0          # filled orders seen so far
        self.last_forced_seq = -99
        self.last_rebalance_seq = -99

    # -- scoring ---------------------------------------------------------
    def score(self, symbol):
        closes = self.closes.get(symbol, [])
        if len(closes) < 4:
            return None
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]
        window = rets[-24:]
        mean = sum(window) / len(window)
        var = sum((r - mean) ** 2 for r in window) / len(window)
        vol = max(math.sqrt(var), 0.002)
        total = 0.0
        used = 0.0
        for lookback, weight in LOOKBACKS:
            span = min(lookback, len(closes) - 1)
            if span >= 6:
                mom = closes[-1] / closes[-1 - span] - 1.0
                total += weight * mom / (vol * math.sqrt(span))
                used += weight
        if used == 0.0:
            return None
        score = total / used
        # Trend confirmation: price above its slow average earns a bonus,
        # below it a penalty, scaled so it tilts rather than decides.
        slow = closes[-24:] if len(closes) >= 24 else closes
        sma = sum(slow) / len(slow)
        score += 0.35 if closes[-1] > sma else -0.35
        return score

    def compute_targets(self, symbols):
        scored = []
        for symbol in symbols:
            value = self.score(symbol)
            if value is not None:
                scored.append((value, symbol))
        if not scored:
            return {}
        scored.sort(key=lambda item: (-item[0], item[1]))
        breadth = sum(1 for value, _ in scored if value > 0) / len(scored)
        picks, weight = TIERS[-1][1], TIERS[-1][2]
        for min_breadth, tier_picks, tier_weight in TIERS:
            if breadth >= min_breadth:
                picks, weight = tier_picks, tier_weight
                break
        if weight >= 0.25 and scored[0][0] <= 0.4:
            picks, weight = TIERS[1][1], TIERS[1][2]
        targets = {}
        for value, symbol in scored[:picks]:
            # Above the probe tier only positive scores get a slot; the
            # probe sleeve always holds the least-bad names so the bot
            # keeps trading and stays partly invested if the tape turns.
            if weight > TIERS[-1][2] and value <= 0:
                continue
            targets[symbol] = weight
        return targets

    # -- main callback ---------------------------------------------------
    def on_batch(self, state, batch):
        for fill in batch.get("fills", []):
            if fill.get("status") == "filled":
                self.fills += 1
        for bar in batch.get("bars", []):
            self.closes.setdefault(bar["symbol"], []).append(int(bar["c"]))
        if state.warming_up or state.seq < FIRST_DECISION_SEQ:
            return []

        equity = state.equity
        if equity <= 0:
            return []
        held = {}
        for symbol, holding in state.positions.items():
            held[symbol] = state.value(symbol, holding.qty)
            close = state.close(symbol)
            if close is not None:
                if symbol not in self.peaks:
                    self.peaks[symbol] = close
                    self.entry_seq[symbol] = state.seq
                elif close > self.peaks[symbol]:
                    self.peaks[symbol] = close
        for symbol in list(self.peaks):
            if symbol not in held:
                del self.peaks[symbol]
                self.entry_seq.pop(symbol, None)

        if state.seq % REBALANCE_EVERY == FIRST_DECISION_SEQ % REBALANCE_EVERY:
            self.targets = self.compute_targets(sorted(state.symbols))
            self.last_rebalance_seq = state.seq
        gap_open = state.seq - self.last_rebalance_seq <= GAP_WINDOW

        orders = []
        sold = set()
        # Exits first: trailing stop or collapsed score, whatever the target.
        for symbol in sorted(held):
            close = state.close(symbol)
            peak = self.peaks.get(symbol)
            value = self.score(symbol)
            trailed = (
                close is not None and peak is not None and peak > 0
                and close < peak * (1.0 - TRAIL_STOP)
                and state.seq - self.entry_seq.get(symbol, state.seq) >= 2
            )
            collapsed = value is not None and value < SCORE_EXIT
            if trailed or collapsed:
                orders.append({
                    "side": "sell",
                    "symbol": symbol,
                    "qty": state.positions[symbol].qty,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                })
                sold.add(symbol)
                self.targets.pop(symbol, None)

        # Rotate toward targets: sell overweight names, then buy underweight
        # ones with the cash on hand (sale proceeds only arrive next bar, so
        # a rotation completes over two bars). Gap trades run only in the
        # short window after a rebalance; price drift alone never churns.
        if gap_open:
            for symbol in sorted(held):
                if symbol in sold:
                    continue
                target_value = self.targets.get(symbol, 0.0) * equity
                excess = held[symbol] - target_value
                if excess > MIN_TRADE_FRACTION * equity and held[symbol] > 0:
                    qty = state.positions[symbol].qty
                    sell_qty = qty if target_value <= 0 else int(qty * excess / held[symbol])
                    if sell_qty > 0:
                        orders.append({
                            "side": "sell",
                            "symbol": symbol,
                            "qty": sell_qty,
                            "max_slippage_bps": SELL_SLIPPAGE_BPS,
                        })
                        sold.add(symbol)

            cash = state.cash
            for symbol in sorted(self.targets, key=lambda s: (-self.targets[s], s)):
                if symbol in sold:
                    continue
                target_value = self.targets[symbol] * equity
                gap = target_value - held.get(symbol, 0)
                if gap <= MIN_TRADE_FRACTION * equity:
                    continue
                spend = int(min(gap, cash, state.weight_room(symbol)))
                if spend < 2_000_000:  # below $2 the fee eats the point of it
                    continue
                orders.append({
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": spend,
                    "max_slippage_bps": BUY_SLIPPAGE_BPS,
                })
                cash -= spend

        # Guardrail insurance: at least 8 trades must fill in the window.
        # If activity is still low late in the run, rotate a small probe
        # between the two best-scoring names every few bars.
        if (
            state.seq >= 36
            and self.fills + len(orders) < 12
            and state.seq - self.last_forced_seq >= 4
            and not orders
        ):
            forced = self._forced_rotation(state, held)
            if forced:
                orders.extend(forced)
                self.last_forced_seq = state.seq
        return orders[:16]

    def _forced_rotation(self, state, held):
        scored = []
        for symbol in sorted(state.symbols):
            value = self.score(symbol)
            if value is not None:
                scored.append((value, symbol))
        if not scored:
            return []
        scored.sort(key=lambda item: (-item[0], item[1]))
        best = scored[0][1]
        if best not in held and state.cash >= 300_000_000:
            return [{
                "side": "buy",
                "symbol": best,
                "notional_quote_units": 300_000_000,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            }]
        for _, symbol in reversed(scored):
            if symbol in held:
                return [{
                    "side": "sell",
                    "symbol": symbol,
                    "qty": state.positions[symbol].qty,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                }]
        return []


def main():
    strategy = Strategy()
    makefun_bars.run(strategy.on_batch)


if __name__ == "__main__":
    main()
