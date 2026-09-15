# India Comprehensive Stock Analysis Skill

## Overview
Complete stock analysis system for Indian markets (NSE/BSE) covering Technical Analysis, Fundamental Analysis, Market Sentiment, and News Impact.

## Analysis Types

### 1. INTRADAY ANALYSIS (Short-term Trading)
Quick technical analysis for day trading decisions.

**Endpoint:** `GET /india/analyze/{symbol}`

### 2. COMPREHENSIVE ANALYSIS (All Horizons)
Complete analysis covering fundamentals, technicals, sentiment, and news.

**Endpoint:** `GET /india/comprehensive/{symbol}`

---

## Comprehensive Analysis Components

### 1. Fundamental Analysis (Mid/Long Term)

#### Valuation Metrics
- **P/E Ratio**: Price to Earnings - measures how expensive stock is relative to earnings
- **P/B Ratio**: Price to Book - compares market value to book value
- **EV/EBITDA**: Enterprise Value to EBITDA - valuation independent of capital structure
- **PEG Ratio**: P/E divided by growth - value relative to growth

#### Profitability Metrics
- **ROE (Return on Equity)**: How efficiently company uses shareholder capital
- **ROA (Return on Assets)**: Efficiency in using assets to generate profit
- **Profit Margin**: Net income as percentage of revenue
- **Operating Margin**: Operating income as percentage of revenue

#### Growth Metrics
- Revenue Growth (YoY)
- Earnings Growth (YoY)
- Price appreciation (3M, 6M, 1Y)

#### Financial Health
- **Debt to Equity**: Financial leverage indicator
- **Current Ratio**: Short-term liquidity measure
- **Free Cash Flow**: Cash available after capital expenditures

#### Dividend Analysis
- Dividend Yield
- Payout Ratio
- 5-Year Average Yield

### 2. Technical Analysis (Short/Medium Term)

#### Price Levels
- Current Price, Day High/Low
- Previous Day High/Low/Close
- 52-Week High/Low
- Distance from 52W levels

#### Moving Averages
- SMA 20, 50, 100, 200
- EMA 20, 50
- Golden Cross / Death Cross detection
- Price position vs MAs

#### Momentum Indicators
- **RSI (14)**: Overbought (>70) / Oversold (<30)
- **MACD**: Trend direction and momentum
- MACD Signal Line & Histogram

#### Volume Analysis
- Current Volume vs 20-day Average
- Volume Ratio
- VWAP (Volume Weighted Average Price)
- Price vs VWAP position

#### Support & Resistance
- Pivot Points
- R1, R2 (Resistance levels)
- S1, S2 (Support levels)

### 3. Market Sentiment Analysis

#### Global Markets Impact
| Market | Symbol | Impact on India |
|--------|--------|-----------------|
| S&P 500 | ^GSPC | High - Tech, Export sectors |
| NASDAQ | ^IXIC | High - IT sector |
| Dow Jones | ^DJI | Medium - General sentiment |
| Nikkei 225 | ^N225 | Medium - Asian sentiment |
| Hang Seng | ^HSI | High - China exposure |
| FTSE 100 | ^FTSE | Low-Medium |
| DAX | ^GDAXI | Low-Medium |

#### Indian Market Indicators
- NIFTY 50
- SENSEX
- Bank NIFTY
- NIFTY IT
- **India VIX** (Fear Index):
  - <15: Low fear (Complacency)
  - 15-20: Normal volatility
  - 20-30: Elevated fear
  - >30: High fear (Extreme volatility)

#### Commodities
- Gold (GC=F) - Safe haven indicator
- Crude Oil (CL=F) - Energy sector impact
- Silver (SI=F)
- Natural Gas (NG=F)

#### Currency
- USD/INR - Export/Import impact
- EUR/INR
- GBP/INR

### 4. News & Events Impact

#### Key Market-Moving Events
- RBI Monetary Policy (bi-monthly)
- US Federal Reserve Meetings
- Quarterly Results Season
- F&O Expiry (Last Thursday)
- US Jobs Data / GDP

#### Sector-Specific Factors
Each sector has specific drivers:

| Sector | Key Factors | Risks | Opportunities |
|--------|-------------|-------|---------------|
| Technology | US IT spending, USD/INR | Recession, Visa issues | Digital transformation |
| Financial Services | RBI policy, Credit growth | NPAs, Rate changes | Digital banking |
| Healthcare | FDA approvals, API pricing | Pricing pressure | Biosimilars |
| Energy | Crude prices, Policy | Price volatility | Refining margins |
| Consumer | Rural demand, Inflation | Competition | Premiumization |

### 5. Overall Verdict

#### Combined Score Calculation
- Fundamental Score: 40% weight
- Technical Score: 40% weight
- Sentiment Score: 20% weight

#### Verdict Levels
| Score | Verdict | Action |
|-------|---------|--------|
| ≥75 | STRONG_BUY | High conviction entry |
| 60-74 | BUY | Good entry point |
| 45-59 | HOLD | Wait for better setup |
| 30-44 | REDUCE | Consider exiting |
| <30 | SELL | Exit positions |

#### Investment Horizon Recommendations
- **Intraday**: Based on technicals + VWAP + momentum
- **Short Term (1-4 weeks)**: Technical momentum
- **Medium Term (1-6 months)**: Technical + Growth
- **Long Term (6+ months)**: Fundamentals focus

---

## API Endpoints

### Intraday Analysis
```
GET /india/analyze/{symbol}
GET /india/analyze/{symbol}/summary
POST /india/analyze
```

### Comprehensive Analysis
```
GET /india/comprehensive/{symbol}
GET /india/comprehensive/{symbol}/summary
GET /india/comprehensive/{symbol}/verdict
POST /india/comprehensive
```

### Individual Components
```
GET /india/fundamentals/{symbol}
GET /india/technical/{symbol}
GET /india/sentiment
```

---

## Usage Examples

### Get Full Comprehensive Analysis
```python
from src.tools.india_comprehensive_analysis import analyze_stock_comprehensive

report = analyze_stock_comprehensive("RELIANCE")
print(report['summary'])
print(f"Verdict: {report['overall_verdict']['verdict']}")
```

### Get Just Fundamentals
```python
from src.tools.india_comprehensive_analysis import IndiaComprehensiveAnalyzer

analyzer = IndiaComprehensiveAnalyzer("TCS")
analyzer._fetch_ticker_info()
fundamentals = analyzer.analyze_fundamentals()
print(f"P/E: {fundamentals['valuation']['pe_ratio']}")
```

### Get Market Sentiment
```bash
curl http://localhost:8899/india/sentiment
```

### Get Verdict Only
```bash
curl http://localhost:8899/india/comprehensive/INFY/verdict
```

---

## Intraday Checklist (From Intraday Analysis)

Before entering a trade, verify:
- ✅ Nifty trend bullish
- ✅ Stock above VWAP
- ✅ Volume higher than average
- ✅ Breakout above resistance
- ✅ Relative strength positive
- ✅ EMA trend bullish
- ✅ Risk:Reward at least 1:2

---

## When to Use Which Analysis

| Scenario | Use This |
|----------|----------|
| Day trading decision | `/india/analyze/{symbol}` |
| Investment decision | `/india/comprehensive/{symbol}` |
| Quick market overview | `/india/sentiment` |
| Value investing check | `/india/fundamentals/{symbol}` |
| Entry/Exit timing | `/india/technical/{symbol}` |

---

## Risk Disclaimer

This analysis is for **educational purposes only**. Please:
- Conduct your own research
- Consult SEBI-registered investment advisors
- Never invest more than you can afford to lose
- Always use stop losses
- Position sizing: Max 5% of portfolio in single stock
- Past performance is not indicative of future results

