---
name: fno-strategy
category: strategy
description: NSE Futures & Options strategies including index futures, stock options, and options Greeks
dependencies:
  - nsepy
  - scipy
markets:
  - india_futures
  - india_options
---

# NSE F&O Strategy Skill

Comprehensive skill for building and backtesting Futures & Options strategies on NSE. Covers index derivatives (NIFTY, BANKNIFTY, FINNIFTY), stock F&O, and multi-leg options strategies.

## Symbol Formats

### Futures
| Type | Format | Example |
|------|--------|---------|
| Index Futures | `<INDEX><YY><MON>FUT` | `NIFTY24JUNFUT`, `BANKNIFTY24AUGFUT` |
| Stock Futures | `<SYMBOL><YY><MON>FUT` | `RELIANCE24JUNFUT`, `SBIN24JULFUT` |

### Options
| Type | Format | Example |
|------|--------|---------|
| Index Options | `<INDEX><YY><MON><STRIKE><CE/PE>` | `NIFTY24JUN22000CE`, `BANKNIFTY24AUG48000PE` |
| Stock Options | `<SYMBOL><YY><MON><STRIKE><CE/PE>` | `RELIANCE24JUN2500CE` |

## Product Specifications

### Index Derivatives

| Product | Lot Size | Strike Interval | Expiry |
|---------|----------|-----------------|--------|
| NIFTY | 50 | 50 points | Last Thursday |
| BANKNIFTY | 25 | 100 points | Last Wednesday* |
| FINNIFTY | 40 | 50 points | Last Tuesday |

*BANKNIFTY weekly expiry is on Wednesday, monthly on Thursday.

### Weekly vs Monthly Expiry
- **Weekly Options**: Available for NIFTY (Thu), BANKNIFTY (Wed), FINNIFTY (Tue)
- **Monthly Options**: Last Thursday of the month for all

## Options Strategies

### Basic Strategies

#### 1. Long Call (Bullish)
```python
# Buy Call when expecting price to rise
{
    "strategy": "long_call",
    "underlying": "NIFTY",
    "strike": "ATM",  # At-the-money
    "expiry": "weekly",
    "max_premium": 200  # Max premium to pay
}
```

#### 2. Long Put (Bearish)
```python
# Buy Put when expecting price to fall
{
    "strategy": "long_put",
    "underlying": "NIFTY",
    "strike": "ATM",
    "expiry": "weekly"
}
```

### Spread Strategies

#### 3. Bull Call Spread
```python
# Buy lower strike call, sell higher strike call
{
    "strategy": "bull_call_spread",
    "underlying": "NIFTY",
    "buy_strike": 22000,
    "sell_strike": 22200,
    "expiry": "24JUN"
}
```

#### 4. Bear Put Spread
```python
# Buy higher strike put, sell lower strike put
{
    "strategy": "bear_put_spread",
    "underlying": "BANKNIFTY",
    "buy_strike": 48000,
    "sell_strike": 47500,
    "expiry": "24AUG"
}
```

### Neutral Strategies

#### 5. Iron Condor
```python
# Sell OTM strangle, buy further OTM strangle for protection
{
    "strategy": "iron_condor",
    "underlying": "NIFTY",
    "spot": 22000,
    "call_sell": 22300,
    "call_buy": 22500,
    "put_sell": 21700,
    "put_buy": 21500,
    "expiry": "24JUN"
}
```

#### 6. Short Straddle (High IV)
```python
# Sell ATM call and put when expecting low volatility
{
    "strategy": "short_straddle",
    "underlying": "NIFTY",
    "strike": 22000,  # ATM
    "expiry": "weekly",
    "iv_threshold": 18  # Only enter when IV > 18%
}
```

#### 7. Short Strangle
```python
# Sell OTM call and put
{
    "strategy": "short_strangle",
    "underlying": "BANKNIFTY",
    "call_strike": 48500,
    "put_strike": 47500,
    "expiry": "24AUG"
}
```

## Greeks Calculation

The engine calculates Black-Scholes Greeks:

| Greek | Formula | Interpretation |
|-------|---------|----------------|
| Delta (Δ) | N(d1) for calls | Change in option price per ₹1 move in underlying |
| Gamma (Γ) | n(d1)/(S·σ·√T) | Rate of change of delta |
| Theta (Θ) | Time decay | Daily premium decay |
| Vega (ν) | S·n(d1)·√T | Change per 1% IV change |
| Rho (ρ) | K·T·e^(-rT)·N(d2) | Change per 1% interest rate change |

### Example: Calculate Greeks
```python
from backtest.engines.india_options import IndiaOptionsEngine

engine = IndiaOptionsEngine(config)

# Calculate Greeks for NIFTY 22000 CE
greeks = engine.calc_greeks(
    symbol="NIFTY24JUN22000CE",
    spot=22100,
    premium=150,
    days_to_expiry=7,
    volatility=0.15  # 15% IV
)

print(greeks)
# {'delta': 0.5521, 'gamma': 0.0012, 'theta': -12.45, 'vega': 8.32, 'rho': 0.42}
```

## Signal Engine for F&O

### Futures Signal Engine
```python
# signal_engine.py - NIFTY futures momentum

import pandas as pd

def generate(ohlcv: dict[str, pd.DataFrame]) -> dict[str, pd.Series]:
    """
    NIFTY futures momentum: Long when above 20 EMA, short when below.
    """
    signals = {}
    
    for symbol, df in ohlcv.items():
        if df.empty:
            signals[symbol] = pd.Series(0.0, index=df.index)
            continue
        
        close = df['close']
        ema_20 = close.ewm(span=20).mean()
        
        signal = pd.Series(0.0, index=df.index)
        signal[close > ema_20] = 1.0   # Long
        signal[close < ema_20] = -1.0  # Short
        
        signals[symbol] = signal
    
    return signals
```

### Options Premium Selling Strategy
```python
# signal_engine.py - Weekly strangle selling

def generate(ohlcv: dict[str, pd.DataFrame]) -> dict[str, pd.Series]:
    """
    Sell weekly NIFTY strangle on Monday, exit on expiry day.
    """
    signals = {}
    
    for symbol, df in ohlcv.items():
        signal = pd.Series(0.0, index=df.index)
        
        for i, (date, row) in enumerate(df.iterrows()):
            weekday = date.weekday()
            
            # Enter on Monday (weekday=0)
            if weekday == 0:
                signal.iloc[i] = -1.0  # Sell
            # Exit on Thursday (weekday=3, expiry day)
            elif weekday == 3:
                signal.iloc[i] = 0.0   # Close
            # Hold otherwise
            else:
                signal.iloc[i] = signal.iloc[i-1] if i > 0 else 0.0
        
        signals[symbol] = signal
    
    return signals
```

## Commission Structure (F&O)

| Component | Futures | Options |
|-----------|---------|---------|
| Brokerage | ₹20/order | ₹20/order |
| STT | 0.0125% (sell) | 0.0625% (sell) |
| Exchange Txn | 0.0019% | 0.0495% |
| SEBI Fee | 0.0001% | 0.0001% |
| GST | 18% on brokerage | 18% on brokerage |
| Stamp Duty | 0.002% (buy) | 0.003% (buy) |

## Risk Management

### Position Sizing
```python
# Max risk per trade: 2% of capital
capital = 1000000  # ₹10 lakh
max_risk_pct = 0.02
max_risk = capital * max_risk_pct  # ₹20,000

# For options: max_lots = max_risk / premium / lot_size
premium = 100
lot_size = 50
max_lots = int(max_risk / (premium * lot_size))  # 4 lots
```

### Stop Loss Guidelines
- **Naked Options Selling**: 2x premium received
- **Spreads**: 50% of max profit
- **Futures**: 1% of contract value

## Backtesting Config Example

```json
{
    "codes": ["NIFTY24JUNFUT", "BANKNIFTY24JUNFUT"],
    "start_date": "2024-01-01",
    "end_date": "2024-06-30",
    "initial_capital": 5000000,
    "leverage": 10,
    "source": "auto"
}
```

## Related Skills

- `nse-equity` - NSE/BSE equity data
- `options-advanced` - Advanced options strategies and IV analysis
- `india-fundamentals` - Underlying stock analysis
- `technical-basic` - Technical analysis for entry/exit signals
