---
name: nse-equity
category: data-source
description: NSE/BSE equity data fetching, market info, corporate actions, and India-specific analysis
dependencies:
  - nsepy
  - jugaad-data
  - yfinance
markets:
  - india_equity
---

# NSE/BSE Equity Data Skill

Fetch real-time and historical data from India's National Stock Exchange (NSE) and Bombay Stock Exchange (BSE). This skill provides OHLCV data, corporate actions, and market information for Indian equities.

## Symbol Format

| Exchange | Format | Example |
|----------|--------|---------|
| NSE | `<SYMBOL>.NS` | `RELIANCE.NS`, `INFY.NS`, `SBIN.NS` |
| BSE | `<SYMBOL>.BO` or `<CODE>.BO` | `RELIANCE.BO`, `500325.BO` |

## Data Sources (with fallback order)

1. **nsepy** - Official NSE data library (preferred for NSE symbols)
2. **jugaad-data** - Alternative NSE data source
3. **yfinance** - Yahoo Finance (broader coverage, includes BSE via `.BO`)

## Available Data

### Price Data (OHLCV)
- Daily historical prices
- Intraday (via yfinance, limited history)
- Adjusted/unadjusted prices

### Corporate Actions
- Dividends (interim, final, special)
- Stock splits
- Bonus issues
- Rights issues

### Market Information
- Trading volume
- Delivery percentage
- 52-week high/low
- Market capitalization

## Code Examples

### Fetch Historical Data (for backtest)

```python
# In config.json
{
    "codes": ["RELIANCE.NS", "INFY.NS", "TCS.NS"],
    "start_date": "2023-01-01",
    "end_date": "2024-12-31",
    "source": "auto",  # Auto-selects best source
    "interval": "1D"
}
```

### Signal Engine Example

```python
# signal_engine.py - Simple momentum strategy for NIFTY 50 stocks

import pandas as pd

def generate(ohlcv: dict[str, pd.DataFrame]) -> dict[str, pd.Series]:
    """
    Momentum strategy: Go long when price > 20-day SMA and RSI < 70.
    """
    signals = {}
    
    for symbol, df in ohlcv.items():
        if df.empty:
            signals[symbol] = pd.Series(0.0, index=df.index)
            continue
        
        close = df['close']
        
        # 20-day Simple Moving Average
        sma_20 = close.rolling(20).mean()
        
        # 14-day RSI
        delta = close.diff()
        gain = delta.where(delta > 0, 0).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / loss.replace(0, 1e-10)
        rsi = 100 - (100 / (1 + rs))
        
        # Signal: 1 (long) when price > SMA and RSI < 70
        signal = pd.Series(0.0, index=df.index)
        signal[(close > sma_20) & (rsi < 70)] = 1.0
        
        signals[symbol] = signal
    
    return signals
```

## NSE Market Rules

| Rule | Value |
|------|-------|
| Settlement | T+1 (since Jan 2023) |
| Trading Hours | 09:15 - 15:30 IST |
| Circuit Breakers | ±5%, ±10%, ±20% (dynamic) |
| Short Selling | Allowed (via SLBM) |
| Lot Size | 1 share minimum |

## Commission Structure

| Component | Rate | Notes |
|-----------|------|-------|
| Brokerage | 0.01% - 0.05% | Discount brokers |
| STT (Delivery) | 0.1% | On sell side |
| STT (Intraday) | 0.025% | On sell side |
| Exchange Txn | 0.00345% | NSE charges |
| SEBI Fee | 0.0001% | Turnover fee |
| GST | 18% | On brokerage |
| Stamp Duty | 0.015% | On buy side |

## Important Notes

1. **Data Quality**: NSE data is generally high quality. BSE data via yfinance may have gaps.

2. **Corporate Actions**: When backtesting, use adjusted close prices to account for splits/bonuses.

3. **Symbol Changes**: Some companies change their trading symbol. Historical data may be under the old symbol.

4. **Delisted Stocks**: Historical data for delisted stocks may not be available from all sources.

## Related Skills

- `fno-strategy` - NSE Futures & Options strategies
- `india-fundamentals` - Financial ratios and quarterly results
- `nifty-analysis` - NIFTY 50 index analysis
- `mcx-analysis` - MCX commodity trading

## Common NIFTY 50 Symbols

```
RELIANCE.NS, TCS.NS, HDFCBANK.NS, INFY.NS, ICICIBANK.NS,
HINDUNILVR.NS, SBIN.NS, BHARTIARTL.NS, ITC.NS, KOTAKBANK.NS,
LT.NS, HCLTECH.NS, AXISBANK.NS, ASIANPAINT.NS, MARUTI.NS,
SUNPHARMA.NS, TITAN.NS, ULTRACEMCO.NS, BAJFINANCE.NS, WIPRO.NS,
NESTLEIND.NS, NTPC.NS, TECHM.NS, POWERGRID.NS, INDUSINDBK.NS,
M&M.NS, TATASTEEL.NS, ADANIENT.NS, BAJAJFINSV.NS, ONGC.NS,
HDFCLIFE.NS, JSWSTEEL.NS, SBILIFE.NS, BRITANNIA.NS, TATACONSUM.NS,
GRASIM.NS, COALINDIA.NS, BAJAJ-AUTO.NS, DIVISLAB.NS, EICHERMOT.NS,
DRREDDY.NS, ADANIPORTS.NS, CIPLA.NS, APOLLOHOSP.NS, BPCL.NS,
TATAMOTORS.NS, HEROMOTOCO.NS, UPL.NS, HINDALCO.NS, LTIM.NS
```
