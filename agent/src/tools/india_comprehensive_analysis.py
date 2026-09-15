"""
India Comprehensive Stock Analysis Tool
Complete analysis covering:
1. Technical Analysis (Intraday)
2. Fundamental Analysis (Mid/Long term)
3. Global Market Sentiment Impact
4. News & Events Impact
5. FII/DII Activity
6. Sector Analysis
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:
    yf = None

try:
    import requests
except ImportError:
    requests = None


def _to_native(obj: Any) -> Any:
    """Convert numpy/pandas types to native Python types for JSON serialization."""
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.ndarray,)):
        return obj.tolist()
    if isinstance(obj, dict):
        return {k: _to_native(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_native(v) for v in obj]
    if pd.isna(obj):
        return None
    return obj


class IndiaComprehensiveAnalyzer:
    """
    Comprehensive stock analysis for Indian markets covering:
    - Technical Analysis (Intraday trading)
    - Fundamental Analysis (Mid/Long term investing)
    - Market Sentiment (Global & Domestic)
    - News Impact Analysis
    - FII/DII Activity
    """
    
    def __init__(self, symbol: str):
        """Initialize analyzer with stock symbol."""
        self.raw_symbol = symbol.upper().strip()
        
        # Normalize symbol
        if not self.raw_symbol.endswith('.NS') and not self.raw_symbol.endswith('.BO'):
            self.symbol = f"{self.raw_symbol}.NS"
        else:
            self.symbol = self.raw_symbol
        
        self.base_symbol = self.symbol.replace('.NS', '').replace('.BO', '')
        self.ticker = None
        self.info = {}
        self.data = None
        self.daily_data = None
        
    def _fetch_ticker_info(self):
        """Fetch ticker information from yfinance."""
        if yf is None:
            return
        
        self.ticker = yf.Ticker(self.symbol)
        try:
            self.info = self.ticker.info or {}
        except Exception:
            self.info = {}
        
        # Fetch price data
        try:
            self.daily_data = self.ticker.history(period="1y", interval="1d")
            self.data = self.ticker.history(period="5d", interval="5m")
        except Exception:
            self.daily_data = pd.DataFrame()
            self.data = pd.DataFrame()
    
    # =========================================================================
    # FUNDAMENTAL ANALYSIS
    # =========================================================================
    
    def analyze_fundamentals(self) -> dict:
        """
        Comprehensive fundamental analysis for mid/long term investing.
        
        Analyzes:
        - Valuation metrics (P/E, P/B, EV/EBITDA)
        - Profitability (ROE, ROA, Profit Margins)
        - Growth metrics (Revenue, Earnings growth)
        - Financial health (Debt ratios, Current ratio)
        - Dividend analysis
        """
        if not self.info:
            return {"error": "Unable to fetch company information"}
        
        # Valuation Metrics
        valuation = self._analyze_valuation()
        
        # Profitability Metrics
        profitability = self._analyze_profitability()
        
        # Growth Metrics
        growth = self._analyze_growth()
        
        # Financial Health
        financial_health = self._analyze_financial_health()
        
        # Dividend Analysis
        dividend = self._analyze_dividend()
        
        # Overall fundamental score
        fundamental_score = self._calculate_fundamental_score(
            valuation, profitability, growth, financial_health, dividend
        )
        
        return {
            "company_name": self.info.get('longName', self.base_symbol),
            "sector": self.info.get('sector', 'N/A'),
            "industry": self.info.get('industry', 'N/A'),
            "market_cap": self._format_market_cap(self.info.get('marketCap', 0)),
            "valuation": valuation,
            "profitability": profitability,
            "growth": growth,
            "financial_health": financial_health,
            "dividend": dividend,
            "fundamental_score": fundamental_score,
            "investment_horizon": self._get_investment_recommendation(fundamental_score)
        }
    
    def _analyze_valuation(self) -> dict:
        """Analyze valuation metrics."""
        pe_ratio = self.info.get('trailingPE') or self.info.get('forwardPE')
        pb_ratio = self.info.get('priceToBook')
        ps_ratio = self.info.get('priceToSalesTrailing12Months')
        ev_ebitda = self.info.get('enterpriseToEbitda')
        peg_ratio = self.info.get('pegRatio')
        
        # Valuation assessment
        pe_assessment = self._assess_pe(pe_ratio)
        pb_assessment = self._assess_pb(pb_ratio)
        
        return {
            "pe_ratio": round(pe_ratio, 2) if pe_ratio else None,
            "pe_assessment": pe_assessment,
            "pb_ratio": round(pb_ratio, 2) if pb_ratio else None,
            "pb_assessment": pb_assessment,
            "ps_ratio": round(ps_ratio, 2) if ps_ratio else None,
            "ev_ebitda": round(ev_ebitda, 2) if ev_ebitda else None,
            "peg_ratio": round(peg_ratio, 2) if peg_ratio else None,
            "valuation_signal": self._valuation_signal(pe_ratio, pb_ratio, peg_ratio)
        }
    
    def _analyze_profitability(self) -> dict:
        """Analyze profitability metrics."""
        roe = self.info.get('returnOnEquity')
        roa = self.info.get('returnOnAssets')
        profit_margin = self.info.get('profitMargins')
        operating_margin = self.info.get('operatingMargins')
        gross_margin = self.info.get('grossMargins')
        
        return {
            "roe": round(roe * 100, 2) if roe else None,
            "roe_assessment": self._assess_roe(roe),
            "roa": round(roa * 100, 2) if roa else None,
            "profit_margin": round(profit_margin * 100, 2) if profit_margin else None,
            "operating_margin": round(operating_margin * 100, 2) if operating_margin else None,
            "gross_margin": round(gross_margin * 100, 2) if gross_margin else None,
            "profitability_signal": self._profitability_signal(roe, profit_margin)
        }
    
    def _analyze_growth(self) -> dict:
        """Analyze growth metrics."""
        revenue_growth = self.info.get('revenueGrowth')
        earnings_growth = self.info.get('earningsGrowth')
        earnings_quarterly_growth = self.info.get('earningsQuarterlyGrowth')
        
        # Calculate historical price growth
        price_growth_1y = None
        price_growth_6m = None
        price_growth_3m = None
        
        if self.daily_data is not None and len(self.daily_data) > 0:
            current_price = self.daily_data['Close'].iloc[-1]
            
            if len(self.daily_data) >= 252:  # 1 year
                price_1y_ago = self.daily_data['Close'].iloc[-252]
                price_growth_1y = ((current_price / price_1y_ago) - 1) * 100
            
            if len(self.daily_data) >= 126:  # 6 months
                price_6m_ago = self.daily_data['Close'].iloc[-126]
                price_growth_6m = ((current_price / price_6m_ago) - 1) * 100
            
            if len(self.daily_data) >= 63:  # 3 months
                price_3m_ago = self.daily_data['Close'].iloc[-63]
                price_growth_3m = ((current_price / price_3m_ago) - 1) * 100
        
        return {
            "revenue_growth": round(revenue_growth * 100, 2) if revenue_growth else None,
            "earnings_growth": round(earnings_growth * 100, 2) if earnings_growth else None,
            "quarterly_earnings_growth": round(earnings_quarterly_growth * 100, 2) if earnings_quarterly_growth else None,
            "price_growth_1y": round(price_growth_1y, 2) if price_growth_1y else None,
            "price_growth_6m": round(price_growth_6m, 2) if price_growth_6m else None,
            "price_growth_3m": round(price_growth_3m, 2) if price_growth_3m else None,
            "growth_signal": self._growth_signal(revenue_growth, earnings_growth)
        }
    
    def _analyze_financial_health(self) -> dict:
        """Analyze financial health metrics."""
        debt_to_equity = self.info.get('debtToEquity')
        current_ratio = self.info.get('currentRatio')
        quick_ratio = self.info.get('quickRatio')
        total_debt = self.info.get('totalDebt')
        total_cash = self.info.get('totalCash')
        free_cash_flow = self.info.get('freeCashflow')
        
        # Net debt position
        net_debt = None
        if total_debt and total_cash:
            net_debt = total_debt - total_cash
        
        return {
            "debt_to_equity": round(debt_to_equity, 2) if debt_to_equity else None,
            "debt_assessment": self._assess_debt(debt_to_equity),
            "current_ratio": round(current_ratio, 2) if current_ratio else None,
            "quick_ratio": round(quick_ratio, 2) if quick_ratio else None,
            "total_debt_cr": round(total_debt / 1e7, 2) if total_debt else None,
            "total_cash_cr": round(total_cash / 1e7, 2) if total_cash else None,
            "net_debt_cr": round(net_debt / 1e7, 2) if net_debt else None,
            "free_cash_flow_cr": round(free_cash_flow / 1e7, 2) if free_cash_flow else None,
            "health_signal": self._health_signal(debt_to_equity, current_ratio)
        }
    
    def _analyze_dividend(self) -> dict:
        """Analyze dividend metrics."""
        dividend_yield = self.info.get('dividendYield')
        dividend_rate = self.info.get('dividendRate')
        payout_ratio = self.info.get('payoutRatio')
        five_year_avg_yield = self.info.get('fiveYearAvgDividendYield')
        
        return {
            "dividend_yield": round(dividend_yield * 100, 2) if dividend_yield else None,
            "dividend_rate": round(dividend_rate, 2) if dividend_rate else None,
            "payout_ratio": round(payout_ratio * 100, 2) if payout_ratio else None,
            "five_year_avg_yield": round(five_year_avg_yield, 2) if five_year_avg_yield else None,
            "dividend_signal": self._dividend_signal(dividend_yield, payout_ratio)
        }
    
    # =========================================================================
    # TECHNICAL ANALYSIS (Enhanced)
    # =========================================================================
    
    def analyze_technical(self) -> dict:
        """
        Technical analysis for trading decisions.
        """
        if self.data is None or len(self.data) < 20:
            return {"error": "Insufficient data for technical analysis"}
        
        # Price levels
        price_levels = self._analyze_price_levels()
        
        # Moving averages
        moving_averages = self._analyze_moving_averages()
        
        # Momentum indicators
        momentum = self._analyze_momentum()
        
        # Volume analysis
        volume = self._analyze_volume()
        
        # Support/Resistance
        sr_levels = self._calculate_support_resistance()
        
        # Overall technical score
        tech_score = self._calculate_technical_score(
            price_levels, moving_averages, momentum, volume
        )
        
        return {
            "price_levels": price_levels,
            "moving_averages": moving_averages,
            "momentum": momentum,
            "volume": volume,
            "support_resistance": sr_levels,
            "technical_score": tech_score,
            "trading_signal": self._get_trading_signal(tech_score)
        }
    
    def _analyze_price_levels(self) -> dict:
        """Analyze key price levels."""
        if self.daily_data is None or len(self.daily_data) < 2:
            return {}
        
        current_price = self.daily_data['Close'].iloc[-1]
        prev_close = self.daily_data['Close'].iloc[-2]
        day_high = self.daily_data['High'].iloc[-1]
        day_low = self.daily_data['Low'].iloc[-1]
        
        # 52-week high/low
        year_data = self.daily_data.tail(252)
        week_52_high = year_data['High'].max()
        week_52_low = year_data['Low'].min()
        
        # Distance from 52-week levels
        from_52w_high = ((current_price / week_52_high) - 1) * 100
        from_52w_low = ((current_price / week_52_low) - 1) * 100
        
        return {
            "current_price": round(current_price, 2),
            "previous_close": round(prev_close, 2),
            "day_change": round(current_price - prev_close, 2),
            "day_change_pct": round(((current_price / prev_close) - 1) * 100, 2),
            "day_high": round(day_high, 2),
            "day_low": round(day_low, 2),
            "week_52_high": round(week_52_high, 2),
            "week_52_low": round(week_52_low, 2),
            "from_52w_high_pct": round(from_52w_high, 2),
            "from_52w_low_pct": round(from_52w_low, 2)
        }
    
    def _analyze_moving_averages(self) -> dict:
        """Analyze moving averages."""
        if self.daily_data is None or len(self.daily_data) < 200:
            return {}
        
        close = self.daily_data['Close']
        current_price = close.iloc[-1]
        
        # Calculate MAs
        sma_20 = close.rolling(20).mean().iloc[-1]
        sma_50 = close.rolling(50).mean().iloc[-1]
        sma_100 = close.rolling(100).mean().iloc[-1]
        sma_200 = close.rolling(200).mean().iloc[-1]
        
        ema_20 = close.ewm(span=20).mean().iloc[-1]
        ema_50 = close.ewm(span=50).mean().iloc[-1]
        
        # MA signals
        above_sma_20 = current_price > sma_20
        above_sma_50 = current_price > sma_50
        above_sma_200 = current_price > sma_200
        
        # Golden/Death cross
        golden_cross = sma_50 > sma_200
        
        return {
            "sma_20": round(sma_20, 2),
            "sma_50": round(sma_50, 2),
            "sma_100": round(sma_100, 2),
            "sma_200": round(sma_200, 2),
            "ema_20": round(ema_20, 2),
            "ema_50": round(ema_50, 2),
            "above_sma_20": above_sma_20,
            "above_sma_50": above_sma_50,
            "above_sma_200": above_sma_200,
            "golden_cross": golden_cross,
            "ma_signal": "bullish" if golden_cross and above_sma_200 else "bearish" if not golden_cross else "neutral"
        }
    
    def _analyze_momentum(self) -> dict:
        """Analyze momentum indicators (RSI, MACD)."""
        if self.daily_data is None or len(self.daily_data) < 26:
            return {}
        
        close = self.daily_data['Close']
        
        # RSI (14-day)
        delta = close.diff()
        gain = (delta.where(delta > 0, 0)).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        current_rsi = rsi.iloc[-1]
        
        # MACD
        ema_12 = close.ewm(span=12).mean()
        ema_26 = close.ewm(span=26).mean()
        macd_line = ema_12 - ema_26
        signal_line = macd_line.ewm(span=9).mean()
        macd_histogram = macd_line - signal_line
        
        current_macd = macd_line.iloc[-1]
        current_signal = signal_line.iloc[-1]
        current_histogram = macd_histogram.iloc[-1]
        
        # RSI interpretation
        if current_rsi > 70:
            rsi_signal = "overbought"
        elif current_rsi < 30:
            rsi_signal = "oversold"
        else:
            rsi_signal = "neutral"
        
        # MACD interpretation
        macd_signal = "bullish" if current_macd > current_signal else "bearish"
        
        return {
            "rsi": round(current_rsi, 2),
            "rsi_signal": rsi_signal,
            "macd": round(current_macd, 2),
            "macd_signal_line": round(current_signal, 2),
            "macd_histogram": round(current_histogram, 2),
            "macd_signal": macd_signal,
            "momentum_signal": "bullish" if rsi_signal != "overbought" and macd_signal == "bullish" else "bearish" if rsi_signal == "overbought" or macd_signal == "bearish" else "neutral"
        }
    
    def _analyze_volume(self) -> dict:
        """Analyze volume patterns."""
        if self.daily_data is None or len(self.daily_data) < 20:
            return {}
        
        volume = self.daily_data['Volume']
        current_volume = volume.iloc[-1]
        avg_volume_20 = volume.tail(20).mean()
        avg_volume_50 = volume.tail(50).mean() if len(volume) >= 50 else avg_volume_20
        
        volume_ratio = current_volume / avg_volume_20 if avg_volume_20 > 0 else 1
        
        # Volume trend
        recent_avg = volume.tail(5).mean()
        older_avg = volume.tail(20).head(15).mean()
        volume_trend = "increasing" if recent_avg > older_avg * 1.1 else "decreasing" if recent_avg < older_avg * 0.9 else "stable"
        
        # VWAP for intraday
        if self.data is not None and len(self.data) > 0:
            typical_price = (self.data['High'] + self.data['Low'] + self.data['Close']) / 3
            vwap = (typical_price * self.data['Volume']).cumsum() / self.data['Volume'].cumsum()
            current_vwap = vwap.iloc[-1]
            intraday_price = self.data['Close'].iloc[-1]
            above_vwap = intraday_price > current_vwap
        else:
            current_vwap = None
            above_vwap = None
        
        return {
            "current_volume": int(current_volume),
            "avg_volume_20": int(avg_volume_20),
            "volume_ratio": round(volume_ratio, 2),
            "volume_trend": volume_trend,
            "vwap": round(current_vwap, 2) if current_vwap else None,
            "above_vwap": above_vwap,
            "volume_signal": "bullish" if volume_ratio > 1.5 and above_vwap else "bearish" if volume_ratio > 1.5 and not above_vwap else "neutral"
        }
    
    def _calculate_support_resistance(self) -> dict:
        """Calculate support and resistance levels."""
        if self.daily_data is None or len(self.daily_data) < 20:
            return {}
        
        high = self.daily_data['High'].tail(20)
        low = self.daily_data['Low'].tail(20)
        close = self.daily_data['Close'].iloc[-1]
        
        # Pivot points
        typical_price = (self.daily_data['High'].iloc[-1] + self.daily_data['Low'].iloc[-1] + self.daily_data['Close'].iloc[-1]) / 3
        
        r1 = 2 * typical_price - self.daily_data['Low'].iloc[-1]
        r2 = typical_price + (self.daily_data['High'].iloc[-1] - self.daily_data['Low'].iloc[-1])
        s1 = 2 * typical_price - self.daily_data['High'].iloc[-1]
        s2 = typical_price - (self.daily_data['High'].iloc[-1] - self.daily_data['Low'].iloc[-1])
        
        return {
            "pivot_point": round(typical_price, 2),
            "resistance_1": round(r1, 2),
            "resistance_2": round(r2, 2),
            "support_1": round(s1, 2),
            "support_2": round(s2, 2),
            "nearest_resistance": round(r1, 2) if close < r1 else round(r2, 2),
            "nearest_support": round(s1, 2) if close > s1 else round(s2, 2)
        }
    
    # =========================================================================
    # MARKET SENTIMENT ANALYSIS
    # =========================================================================
    
    def analyze_market_sentiment(self) -> dict:
        """
        Analyze global and domestic market sentiment impact.
        
        Covers:
        - US Markets (S&P 500, NASDAQ, Dow Jones)
        - Asian Markets (Nikkei, Hang Seng, SGX Nifty)
        - European Markets (FTSE, DAX)
        - Commodities (Gold, Crude Oil)
        - Currency (USD/INR)
        - VIX (Fear Index)
        """
        sentiment = {}
        
        # Global indices
        global_markets = self._fetch_global_markets()
        sentiment['global_markets'] = global_markets
        
        # Indian market indices
        indian_markets = self._fetch_indian_markets()
        sentiment['indian_markets'] = indian_markets
        
        # Commodities
        commodities = self._fetch_commodities()
        sentiment['commodities'] = commodities
        
        # Currency
        currency = self._fetch_currency()
        sentiment['currency'] = currency
        
        # Overall global sentiment
        sentiment['global_sentiment'] = self._calculate_global_sentiment(global_markets, commodities)
        
        # Market correlation impact
        sentiment['impact_on_stock'] = self._calculate_market_impact(global_markets, indian_markets)
        
        return sentiment
    
    def _fetch_global_markets(self) -> dict:
        """Fetch global market data."""
        indices = {
            "S&P 500": "^GSPC",
            "NASDAQ": "^IXIC",
            "Dow Jones": "^DJI",
            "Nikkei 225": "^N225",
            "Hang Seng": "^HSI",
            "FTSE 100": "^FTSE",
            "DAX": "^GDAXI"
        }
        
        results = {}
        
        for name, symbol in indices.items():
            try:
                ticker = yf.Ticker(symbol)
                hist = ticker.history(period="2d")
                if len(hist) >= 2:
                    current = hist['Close'].iloc[-1]
                    prev = hist['Close'].iloc[-2]
                    change_pct = ((current / prev) - 1) * 100
                    results[name] = {
                        "value": round(current, 2),
                        "change_pct": round(change_pct, 2),
                        "status": "up" if change_pct > 0 else "down" if change_pct < 0 else "flat"
                    }
            except Exception:
                results[name] = {"value": None, "change_pct": None, "status": "unknown"}
        
        return results
    
    def _fetch_indian_markets(self) -> dict:
        """Fetch Indian market indices."""
        indices = {
            "NIFTY 50": "^NSEI",
            "SENSEX": "^BSESN",
            "NIFTY Bank": "^NSEBANK",
            "NIFTY IT": "^CNXIT",
            "India VIX": "^INDIAVIX"
        }
        
        results = {}
        
        for name, symbol in indices.items():
            try:
                ticker = yf.Ticker(symbol)
                hist = ticker.history(period="2d")
                if len(hist) >= 2:
                    current = hist['Close'].iloc[-1]
                    prev = hist['Close'].iloc[-2]
                    change_pct = ((current / prev) - 1) * 100
                    results[name] = {
                        "value": round(current, 2),
                        "change_pct": round(change_pct, 2),
                        "status": "up" if change_pct > 0 else "down" if change_pct < 0 else "flat"
                    }
            except Exception:
                results[name] = {"value": None, "change_pct": None, "status": "unknown"}
        
        # VIX interpretation
        if "India VIX" in results and results["India VIX"]["value"]:
            vix_value = results["India VIX"]["value"]
            if vix_value < 15:
                results["India VIX"]["interpretation"] = "Low fear - Complacency"
            elif vix_value < 20:
                results["India VIX"]["interpretation"] = "Normal volatility"
            elif vix_value < 30:
                results["India VIX"]["interpretation"] = "Elevated fear"
            else:
                results["India VIX"]["interpretation"] = "High fear - Extreme volatility"
        
        return results
    
    def _fetch_commodities(self) -> dict:
        """Fetch commodity prices."""
        commodities = {
            "Gold": "GC=F",
            "Silver": "SI=F",
            "Crude Oil": "CL=F",
            "Natural Gas": "NG=F"
        }
        
        results = {}
        
        for name, symbol in commodities.items():
            try:
                ticker = yf.Ticker(symbol)
                hist = ticker.history(period="2d")
                if len(hist) >= 2:
                    current = hist['Close'].iloc[-1]
                    prev = hist['Close'].iloc[-2]
                    change_pct = ((current / prev) - 1) * 100
                    results[name] = {
                        "value": round(current, 2),
                        "change_pct": round(change_pct, 2),
                        "status": "up" if change_pct > 0 else "down" if change_pct < 0 else "flat"
                    }
            except Exception:
                results[name] = {"value": None, "change_pct": None, "status": "unknown"}
        
        return results
    
    def _fetch_currency(self) -> dict:
        """Fetch currency rates."""
        pairs = {
            "USD/INR": "USDINR=X",
            "EUR/INR": "EURINR=X",
            "GBP/INR": "GBPINR=X"
        }
        
        results = {}
        
        for name, symbol in pairs.items():
            try:
                ticker = yf.Ticker(symbol)
                hist = ticker.history(period="2d")
                if len(hist) >= 2:
                    current = hist['Close'].iloc[-1]
                    prev = hist['Close'].iloc[-2]
                    change_pct = ((current / prev) - 1) * 100
                    results[name] = {
                        "value": round(current, 2),
                        "change_pct": round(change_pct, 2),
                        "impact": "negative" if change_pct > 0.5 else "positive" if change_pct < -0.5 else "neutral"
                    }
            except Exception:
                results[name] = {"value": None, "change_pct": None, "impact": "unknown"}
        
        return results
    
    def _calculate_global_sentiment(self, global_markets: dict, commodities: dict) -> dict:
        """Calculate overall global sentiment."""
        # Count positive/negative markets
        up_count = 0
        down_count = 0
        total = 0
        
        for market in global_markets.values():
            if market.get('status') == 'up':
                up_count += 1
            elif market.get('status') == 'down':
                down_count += 1
            if market.get('status') != 'unknown':
                total += 1
        
        if total == 0:
            return {"sentiment": "unknown", "confidence": 0}
        
        bullish_pct = (up_count / total) * 100
        
        if bullish_pct >= 70:
            sentiment = "strongly_bullish"
        elif bullish_pct >= 55:
            sentiment = "bullish"
        elif bullish_pct >= 45:
            sentiment = "neutral"
        elif bullish_pct >= 30:
            sentiment = "bearish"
        else:
            sentiment = "strongly_bearish"
        
        return {
            "sentiment": sentiment,
            "bullish_markets": up_count,
            "bearish_markets": down_count,
            "total_markets": total,
            "bullish_pct": round(bullish_pct, 1)
        }
    
    def _calculate_market_impact(self, global_markets: dict, indian_markets: dict) -> dict:
        """Calculate expected impact on the stock."""
        # Simplified impact calculation based on sector correlation
        sector = self.info.get('sector', '')
        
        # IT sector correlates with NASDAQ
        # Banking correlates with domestic rates
        # Energy correlates with crude
        # Metals correlate with commodity prices
        
        impact_factors = []
        
        # US market impact (general)
        if 'S&P 500' in global_markets:
            sp = global_markets['S&P 500']
            if sp.get('status') == 'down' and abs(sp.get('change_pct', 0)) > 1:
                impact_factors.append({
                    "factor": "US Markets Down",
                    "impact": "negative",
                    "severity": "high" if abs(sp.get('change_pct', 0)) > 2 else "medium"
                })
            elif sp.get('status') == 'up' and abs(sp.get('change_pct', 0)) > 1:
                impact_factors.append({
                    "factor": "US Markets Up",
                    "impact": "positive",
                    "severity": "high" if abs(sp.get('change_pct', 0)) > 2 else "medium"
                })
        
        # Asian market impact
        if 'Hang Seng' in global_markets:
            hs = global_markets['Hang Seng']
            if hs.get('status') == 'down' and abs(hs.get('change_pct', 0)) > 1:
                impact_factors.append({
                    "factor": "Asian Markets Weak",
                    "impact": "negative",
                    "severity": "medium"
                })
        
        # VIX impact
        if 'India VIX' in indian_markets:
            vix = indian_markets['India VIX']
            if vix.get('value') and vix.get('value') > 20:
                impact_factors.append({
                    "factor": "High Volatility (VIX)",
                    "impact": "caution",
                    "severity": "high" if vix.get('value') > 25 else "medium"
                })
        
        # Overall Nifty trend
        if 'NIFTY 50' in indian_markets:
            nifty = indian_markets['NIFTY 50']
            if nifty.get('status') == 'down':
                impact_factors.append({
                    "factor": "Nifty Bearish",
                    "impact": "negative",
                    "severity": "high" if abs(nifty.get('change_pct', 0)) > 1 else "medium"
                })
            elif nifty.get('status') == 'up':
                impact_factors.append({
                    "factor": "Nifty Bullish",
                    "impact": "positive",
                    "severity": "high" if abs(nifty.get('change_pct', 0)) > 1 else "medium"
                })
        
        # Calculate net impact
        positive = sum(1 for f in impact_factors if f['impact'] == 'positive')
        negative = sum(1 for f in impact_factors if f['impact'] == 'negative')
        
        if negative > positive + 1:
            net_impact = "negative"
        elif positive > negative + 1:
            net_impact = "positive"
        else:
            net_impact = "mixed"
        
        return {
            "factors": impact_factors,
            "net_impact": net_impact,
            "recommendation": self._get_sentiment_recommendation(net_impact, impact_factors)
        }
    
    def _get_sentiment_recommendation(self, net_impact: str, factors: list) -> str:
        """Get trading recommendation based on market sentiment."""
        high_severity_negatives = sum(1 for f in factors if f['impact'] == 'negative' and f['severity'] == 'high')
        
        if high_severity_negatives >= 2:
            return "Strong headwinds from global markets. Consider waiting or hedging positions."
        elif net_impact == 'negative':
            return "Global sentiment is negative. Trade with caution and use tight stop losses."
        elif net_impact == 'positive':
            return "Favorable global sentiment. Good environment for long positions."
        else:
            return "Mixed global signals. Focus on stock-specific factors for trading decisions."
    
    # =========================================================================
    # NEWS & EVENTS IMPACT ANALYSIS
    # =========================================================================
    
    def analyze_news_impact(self) -> dict:
        """
        Analyze news and events that might impact the stock.
        
        Note: This provides a framework for news analysis.
        For live news, integrate with news APIs like:
        - Google News API
        - NewsAPI.org
        - Economic Times API
        - MoneyControl API
        """
        
        # Key events calendar (typical market-moving events)
        key_events = self._get_key_events()
        
        # Sector-specific news factors
        sector_factors = self._get_sector_specific_factors()
        
        # Company-specific events
        company_events = self._get_company_events()
        
        return {
            "key_events": key_events,
            "sector_factors": sector_factors,
            "company_events": company_events,
            "news_sentiment": self._estimate_news_sentiment(key_events, sector_factors),
            "recommendation": self._get_news_recommendation()
        }
    
    def _get_key_events(self) -> list:
        """Get key market-moving events."""
        events = []
        
        # Standard events that impact Indian markets
        today = datetime.now()
        
        # RBI Policy (typically bi-monthly)
        events.append({
            "event": "RBI Monetary Policy",
            "type": "domestic",
            "impact": "high",
            "affected_sectors": ["Banking", "NBFC", "Real Estate"]
        })
        
        # US Fed meetings
        events.append({
            "event": "US Federal Reserve Meeting",
            "type": "global",
            "impact": "high",
            "affected_sectors": ["IT", "Pharma", "Export-oriented"]
        })
        
        # Quarterly results season
        events.append({
            "event": "Quarterly Results Season",
            "type": "domestic",
            "impact": "high",
            "affected_sectors": ["All"]
        })
        
        # Monthly F&O expiry
        events.append({
            "event": "F&O Expiry",
            "type": "domestic",
            "impact": "medium",
            "note": "Last Thursday of month - expect high volatility"
        })
        
        # Global events
        events.append({
            "event": "US Jobs Data / GDP",
            "type": "global",
            "impact": "medium",
            "affected_sectors": ["IT", "Export-oriented"]
        })
        
        return events
    
    def _get_sector_specific_factors(self) -> dict:
        """Get sector-specific factors affecting the stock."""
        sector = self.info.get('sector', 'Unknown')
        industry = self.info.get('industry', 'Unknown')
        
        factors = {
            "sector": sector,
            "industry": industry,
            "key_factors": [],
            "risks": [],
            "opportunities": []
        }
        
        # Sector-specific factors
        sector_data = {
            "Technology": {
                "key_factors": ["US IT spending", "NASDAQ performance", "USD/INR movement"],
                "risks": ["US recession fears", "Visa restrictions", "AI disruption"],
                "opportunities": ["Digital transformation", "AI/ML growth", "Cloud adoption"]
            },
            "Financial Services": {
                "key_factors": ["RBI policy", "Interest rates", "Credit growth"],
                "risks": ["NPAs", "Rate hikes", "Regulatory changes"],
                "opportunities": ["Digital banking", "Financial inclusion", "Insurance penetration"]
            },
            "Healthcare": {
                "key_factors": ["US FDA approvals", "API pricing", "Currency movement"],
                "risks": ["Pricing pressure in US", "FDA scrutiny", "R&D costs"],
                "opportunities": ["Biosimilars", "Specialty drugs", "Domestic growth"]
            },
            "Energy": {
                "key_factors": ["Crude oil prices", "Gas prices", "Government policy"],
                "risks": ["Oil price volatility", "Energy transition", "Regulatory caps"],
                "opportunities": ["Refining margins", "Gas distribution", "Renewables"]
            },
            "Consumer Goods": {
                "key_factors": ["Rural demand", "Inflation", "Raw material costs"],
                "risks": ["Inflation impact", "Competition", "Margin pressure"],
                "opportunities": ["Premiumization", "E-commerce", "Rural penetration"]
            },
            "Industrials": {
                "key_factors": ["Capex cycle", "Infrastructure spending", "Commodity prices"],
                "risks": ["Execution delays", "Raw material costs", "Working capital"],
                "opportunities": ["PLI schemes", "Infrastructure push", "Make in India"]
            },
            "Real Estate": {
                "key_factors": ["Interest rates", "Regulatory clarity", "Demand cycle"],
                "risks": ["Rate hikes", "Inventory levels", "Execution risks"],
                "opportunities": ["Affordable housing", "Commercial recovery", "RERA benefits"]
            },
            "Basic Materials": {
                "key_factors": ["Global commodity prices", "China demand", "Currency"],
                "risks": ["Price volatility", "Environmental regulations", "Global slowdown"],
                "opportunities": ["Infra demand", "Import substitution", "Value-added products"]
            }
        }
        
        if sector in sector_data:
            factors.update(sector_data[sector])
        else:
            factors["key_factors"] = ["General market sentiment", "Company-specific news", "Industry trends"]
            factors["risks"] = ["Market volatility", "Regulatory changes", "Competition"]
            factors["opportunities"] = ["Sector growth", "Market share gains", "Expansion"]
        
        return factors
    
    def _get_company_events(self) -> dict:
        """Get company-specific events and calendar."""
        events = {
            "upcoming": [],
            "recent": []
        }
        
        # Try to get calendar data
        if self.ticker:
            try:
                calendar = self.ticker.calendar
                if calendar is not None and not calendar.empty:
                    events["earnings_date"] = str(calendar.get('Earnings Date', ['N/A'])[0])
                    events["dividend_date"] = str(calendar.get('Dividend Date', 'N/A'))
            except Exception:
                pass
        
        # Standard events to watch
        events["watch_for"] = [
            "Quarterly results announcement",
            "Board meetings",
            "Dividend declarations",
            "Management commentary",
            "Analyst meets",
            "Any merger/acquisition news"
        ]
        
        return events
    
    def _estimate_news_sentiment(self, events: list, sector_factors: dict) -> dict:
        """Estimate overall news sentiment."""
        # This is a simplified sentiment estimation
        # For real implementation, integrate with news APIs
        
        return {
            "overall": "neutral",
            "confidence": "low",
            "note": "For accurate news sentiment, integrate with news APIs (NewsAPI, Google News, Economic Times)",
            "manual_check_recommended": True
        }
    
    def _get_news_recommendation(self) -> str:
        """Get recommendation based on news analysis."""
        return """Before trading, manually verify:
1. Any overnight global news (US markets close, Asia open)
2. Company-specific announcements
3. Sector-specific developments
4. RBI/Government policy updates
5. Any geo-political developments"""
    
    # =========================================================================
    # FII/DII ACTIVITY ANALYSIS
    # =========================================================================
    
    def analyze_institutional_activity(self) -> dict:
        """
        Analyze FII/DII (Foreign & Domestic Institutional Investors) activity.
        
        Note: For live FII/DII data, integrate with:
        - NSE website
        - SEBI data
        - MoneyControl
        """
        
        return {
            "note": "FII/DII data requires integration with NSE/SEBI APIs",
            "importance": "High - Institutional flows drive market trends",
            "what_to_check": {
                "fii_net_position": "Net FII buying/selling in cash and F&O segments",
                "dii_net_position": "Net DII buying/selling",
                "trend": "Consistent buying/selling over past 5-10 days",
                "sector_flows": "FII/DII activity in specific sectors"
            },
            "interpretation": {
                "fii_buying_dii_buying": "Strong bullish sentiment",
                "fii_selling_dii_buying": "DIIs absorbing FII selling - watch for bottom",
                "fii_buying_dii_selling": "FIIs bullish but DIIs taking profits",
                "fii_selling_dii_selling": "Strong bearish sentiment"
            },
            "data_sources": [
                "https://www.nseindia.com/reports/fii-dii",
                "https://www.moneycontrol.com/stocks/marketstats/fii_dii_activity/",
                "NSDL website for detailed FII data"
            ]
        }
    
    # =========================================================================
    # HISTORICAL CORRELATION ANALYSIS (1 Year / 300+ Sessions)
    # =========================================================================
    
    def analyze_historical_correlation(self) -> dict:
        """
        Analyze historical correlation between stock and market indices.
        
        Compares last 1 year (300+ trading sessions) to determine:
        - When global markets are bullish, how often is stock bullish
        - When global markets are bearish, how often is stock bearish
        - Correlation coefficients with key indices
        - Beta calculation
        """
        
        if yf is None:
            return {"error": "yfinance not available"}
        
        # Indices to compare
        indices = {
            "NIFTY_50": "^NSEI",
            "SENSEX": "^BSESN",
            "S&P_500": "^GSPC",
            "NASDAQ": "^IXIC",
            "BANK_NIFTY": "^NSEBANK",
            "HANG_SENG": "^HSI",
            "NIKKEI": "^N225"
        }
        
        try:
            # Fetch stock data for 1 year
            stock_data = yf.Ticker(self.symbol).history(period="1y", interval="1d")
            if stock_data.empty or len(stock_data) < 100:
                return {"error": "Insufficient stock data for correlation analysis"}
            
            # Calculate stock daily returns
            stock_returns = stock_data['Close'].pct_change().dropna()
            total_sessions = len(stock_returns)
            
            # Track stock up/down days
            stock_up_days = (stock_returns > 0).sum()
            stock_down_days = (stock_returns < 0).sum()
            stock_flat_days = (stock_returns == 0).sum()
            
            # Analyze correlation with each index
            correlations = {}
            
            for index_name, index_symbol in indices.items():
                try:
                    index_data = yf.Ticker(index_symbol).history(period="1y", interval="1d")
                    if index_data.empty or len(index_data) < 100:
                        continue
                    
                    index_returns = index_data['Close'].pct_change().dropna()
                    
                    # Align dates
                    combined = pd.DataFrame({
                        'stock': stock_returns,
                        'index': index_returns
                    }).dropna()
                    
                    if len(combined) < 100:
                        continue
                    
                    # Calculate correlation coefficient
                    correlation = combined['stock'].corr(combined['index'])
                    
                    # Calculate beta (stock sensitivity to market)
                    covariance = combined['stock'].cov(combined['index'])
                    variance = combined['index'].var()
                    beta = covariance / variance if variance > 0 else 0
                    
                    # When index is up, how often is stock up?
                    index_up = combined['index'] > 0
                    index_down = combined['index'] < 0
                    
                    stock_up_when_index_up = (combined.loc[index_up, 'stock'] > 0).sum()
                    stock_down_when_index_down = (combined.loc[index_down, 'stock'] < 0).sum()
                    stock_up_when_index_down = (combined.loc[index_down, 'stock'] > 0).sum()
                    stock_down_when_index_up = (combined.loc[index_up, 'stock'] < 0).sum()
                    
                    total_index_up = index_up.sum()
                    total_index_down = index_down.sum()
                    
                    # Calculate percentages
                    pct_stock_up_when_index_up = (stock_up_when_index_up / total_index_up * 100) if total_index_up > 0 else 0
                    pct_stock_down_when_index_down = (stock_down_when_index_down / total_index_down * 100) if total_index_down > 0 else 0
                    pct_stock_up_when_index_down = (stock_up_when_index_down / total_index_down * 100) if total_index_down > 0 else 0
                    pct_stock_down_when_index_up = (stock_down_when_index_up / total_index_up * 100) if total_index_up > 0 else 0
                    
                    # Directional accuracy (how often stock moves in same direction as index)
                    same_direction = ((combined['stock'] > 0) & (combined['index'] > 0)) | \
                                    ((combined['stock'] < 0) & (combined['index'] < 0))
                    directional_accuracy = (same_direction.sum() / len(combined) * 100)
                    
                    # Average stock return on index up/down days
                    avg_stock_return_on_index_up = combined.loc[index_up, 'stock'].mean() * 100
                    avg_stock_return_on_index_down = combined.loc[index_down, 'stock'].mean() * 100
                    
                    correlations[index_name] = {
                        "correlation_coefficient": round(correlation, 3),
                        "beta": round(beta, 3),
                        "sessions_analyzed": len(combined),
                        "index_up_days": int(total_index_up),
                        "index_down_days": int(total_index_down),
                        "when_index_up": {
                            "stock_up": int(stock_up_when_index_up),
                            "stock_down": int(stock_down_when_index_up),
                            "stock_up_pct": round(pct_stock_up_when_index_up, 1),
                            "avg_stock_return_pct": round(avg_stock_return_on_index_up, 2)
                        },
                        "when_index_down": {
                            "stock_up": int(stock_up_when_index_down),
                            "stock_down": int(stock_down_when_index_down),
                            "stock_down_pct": round(pct_stock_down_when_index_down, 1),
                            "avg_stock_return_pct": round(avg_stock_return_on_index_down, 2)
                        },
                        "directional_accuracy_pct": round(directional_accuracy, 1),
                        "interpretation": self._interpret_correlation(
                            correlation, beta, pct_stock_up_when_index_up, directional_accuracy
                        )
                    }
                
                except Exception as e:
                    continue
            
            # Overall statistics
            stock_avg_return = stock_returns.mean() * 100
            stock_volatility = stock_returns.std() * 100 * np.sqrt(252)  # Annualized
            
            # Best and worst correlation
            if correlations:
                best_corr = max(correlations.items(), key=lambda x: x[1]['correlation_coefficient'])
                worst_corr = min(correlations.items(), key=lambda x: x[1]['correlation_coefficient'])
            else:
                best_corr = ("N/A", {"correlation_coefficient": 0})
                worst_corr = ("N/A", {"correlation_coefficient": 0})
            
            # Generate summary insights
            insights = self._generate_correlation_insights(correlations, total_sessions)
            
            return {
                "period": "1 Year",
                "total_trading_sessions": total_sessions,
                "stock_statistics": {
                    "up_days": int(stock_up_days),
                    "down_days": int(stock_down_days),
                    "flat_days": int(stock_flat_days),
                    "up_days_pct": round(stock_up_days / total_sessions * 100, 1),
                    "avg_daily_return_pct": round(stock_avg_return, 3),
                    "annualized_volatility_pct": round(stock_volatility, 2)
                },
                "index_correlations": correlations,
                "highest_correlation": {
                    "index": best_corr[0],
                    "value": best_corr[1]['correlation_coefficient']
                },
                "lowest_correlation": {
                    "index": worst_corr[0],
                    "value": worst_corr[1]['correlation_coefficient']
                },
                "insights": insights,
                "trading_implications": self._get_correlation_trading_implications(correlations)
            }
        
        except Exception as e:
            return {"error": f"Correlation analysis failed: {str(e)}"}
    
    def _interpret_correlation(self, corr: float, beta: float, 
                               pct_up_when_up: float, directional_acc: float) -> str:
        """Interpret correlation statistics."""
        interpretations = []
        
        # Correlation interpretation
        if corr > 0.7:
            interpretations.append("Strong positive correlation - moves closely with market")
        elif corr > 0.4:
            interpretations.append("Moderate positive correlation")
        elif corr > 0:
            interpretations.append("Weak positive correlation")
        elif corr > -0.4:
            interpretations.append("Weak negative correlation")
        else:
            interpretations.append("Moderate/Strong negative correlation - potential hedge")
        
        # Beta interpretation
        if beta > 1.5:
            interpretations.append("High beta - very volatile, amplifies market moves")
        elif beta > 1:
            interpretations.append("Beta > 1 - more volatile than market")
        elif beta > 0.5:
            interpretations.append("Defensive stock - less volatile than market")
        else:
            interpretations.append("Very low beta - minimal market sensitivity")
        
        # Directional accuracy
        if directional_acc > 70:
            interpretations.append("High directional accuracy - reliable market follower")
        elif directional_acc > 55:
            interpretations.append("Moderate directional accuracy")
        else:
            interpretations.append("Low directional accuracy - independent mover")
        
        return " | ".join(interpretations)
    
    def _generate_correlation_insights(self, correlations: dict, total_sessions: int) -> list:
        """Generate actionable insights from correlation data."""
        insights = []
        
        if not correlations:
            return ["Insufficient data for correlation insights"]
        
        # Nifty specific insights
        if "NIFTY_50" in correlations:
            nifty = correlations["NIFTY_50"]
            up_pct = nifty["when_index_up"]["stock_up_pct"]
            down_pct = nifty["when_index_down"]["stock_down_pct"]
            
            insights.append(
                f"NIFTY Correlation: Out of {nifty['sessions_analyzed']} sessions, "
                f"when Nifty was UP, {self.base_symbol} was also UP {up_pct}% of times"
            )
            insights.append(
                f"When Nifty was DOWN, {self.base_symbol} was also DOWN {down_pct}% of times"
            )
            
            if up_pct > 70:
                insights.append(f"✅ {self.base_symbol} is a strong NIFTY follower - good for index-aligned trading")
            elif up_pct < 50:
                insights.append(f"⚠️ {self.base_symbol} often moves opposite to NIFTY - contrarian behavior")
        
        # Global market insights
        if "S&P_500" in correlations:
            sp = correlations["S&P_500"]
            insights.append(
                f"S&P 500 Impact: {sp['directional_accuracy_pct']}% directional accuracy - "
                f"{'Watch US markets overnight' if sp['correlation_coefficient'] > 0.3 else 'Limited US market impact'}"
            )
        
        # Beta-based insight
        nifty_beta = correlations.get("NIFTY_50", {}).get("beta", 1)
        if nifty_beta > 1.2:
            insights.append(
                f"📈 High Beta ({nifty_beta:.2f}): Stock amplifies market moves - "
                f"expect larger gains/losses than NIFTY"
            )
        elif nifty_beta < 0.8:
            insights.append(
                f"🛡️ Low Beta ({nifty_beta:.2f}): Defensive stock - "
                f"smaller moves than NIFTY, good for risk-averse investors"
            )
        
        # Sector correlation insight
        if "BANK_NIFTY" in correlations and "NIFTY_50" in correlations:
            bank_corr = correlations["BANK_NIFTY"]["correlation_coefficient"]
            nifty_corr = correlations["NIFTY_50"]["correlation_coefficient"]
            
            if bank_corr > nifty_corr + 0.1:
                insights.append(
                    f"Banking sector correlation ({bank_corr:.2f}) is higher than Nifty ({nifty_corr:.2f}) - "
                    f"stock behaves more like banking sector"
                )
        
        return insights
    
    def _get_correlation_trading_implications(self, correlations: dict) -> dict:
        """Get trading implications based on correlations."""
        implications = {
            "pre_market_strategy": [],
            "intraday_strategy": [],
            "risk_management": []
        }
        
        if not correlations:
            return implications
        
        # Pre-market strategy based on global correlations
        if "S&P_500" in correlations:
            sp_corr = correlations["S&P_500"]["correlation_coefficient"]
            sp_acc = correlations["S&P_500"]["directional_accuracy_pct"]
            
            if sp_corr > 0.3 and sp_acc > 55:
                implications["pre_market_strategy"].append(
                    "Check US market close before taking positions - "
                    f"{sp_acc}% chance stock follows S&P direction"
                )
        
        if "HANG_SENG" in correlations or "NIKKEI" in correlations:
            asian_indices = ["HANG_SENG", "NIKKEI"]
            for idx in asian_indices:
                if idx in correlations and correlations[idx]["correlation_coefficient"] > 0.25:
                    implications["pre_market_strategy"].append(
                        f"Monitor {idx.replace('_', ' ')} opening - moderately correlated"
                    )
        
        # Intraday strategy
        if "NIFTY_50" in correlations:
            nifty = correlations["NIFTY_50"]
            beta = nifty["beta"]
            
            if beta > 1.2:
                implications["intraday_strategy"].append(
                    "High beta stock - can outperform on Nifty up days, "
                    "use tighter stops on Nifty weak days"
                )
            elif beta < 0.8:
                implications["intraday_strategy"].append(
                    "Defensive stock - may not move much even on strong Nifty days, "
                    "suitable for capital preservation"
                )
            
            if nifty["when_index_up"]["stock_up_pct"] > 65:
                implications["intraday_strategy"].append(
                    f"On Nifty bullish days, {nifty['when_index_up']['stock_up_pct']}% chance of positive close - "
                    "favor long positions when Nifty is green"
                )
        
        # Risk management
        if "NIFTY_50" in correlations:
            nifty = correlations["NIFTY_50"]
            
            if nifty["when_index_down"]["stock_down_pct"] > 70:
                implications["risk_management"].append(
                    f"High downside correlation ({nifty['when_index_down']['stock_down_pct']}%) - "
                    "when Nifty falls, this stock likely falls too. Use index hedging."
                )
            
            avg_down = nifty["when_index_down"]["avg_stock_return_pct"]
            if avg_down < -1:
                implications["risk_management"].append(
                    f"Average loss on Nifty down days: {avg_down:.2f}% - "
                    "consider position sizing accordingly"
                )
        
        return implications
    
    # =========================================================================
    # COMPREHENSIVE REPORT GENERATION
    # =========================================================================
    
    def run_comprehensive_analysis(self) -> dict:
        """
        Run complete comprehensive analysis covering all aspects.
        """
        # Fetch data first
        self._fetch_ticker_info()
        
        # Run all analyses
        fundamental = self.analyze_fundamentals()
        technical = self.analyze_technical()
        sentiment = self.analyze_market_sentiment()
        news = self.analyze_news_impact()
        institutional = self.analyze_institutional_activity()
        historical_correlation = self.analyze_historical_correlation()
        
        # Generate overall verdict
        verdict = self._generate_overall_verdict(fundamental, technical, sentiment)
        
        # Generate summary report
        summary = self._generate_comprehensive_summary(
            fundamental, technical, sentiment, news, verdict, historical_correlation
        )
        
        return _to_native({
            "symbol": self.symbol,
            "base_symbol": self.base_symbol,
            "analysis_timestamp": datetime.now().isoformat(),
            "fundamental_analysis": fundamental,
            "technical_analysis": technical,
            "market_sentiment": sentiment,
            "news_impact": news,
            "institutional_activity": institutional,
            "historical_correlation": historical_correlation,
            "overall_verdict": verdict,
            "summary": summary
        })
    
    def _generate_overall_verdict(self, fundamental: dict, technical: dict, sentiment: dict) -> dict:
        """Generate overall investment verdict."""
        
        # Fundamental score
        fund_score = fundamental.get('fundamental_score', {}).get('score', 50)
        fund_signal = fundamental.get('fundamental_score', {}).get('signal', 'neutral')
        
        # Technical score
        tech_score = technical.get('technical_score', {}).get('score', 50)
        tech_signal = technical.get('trading_signal', 'neutral')
        
        # Sentiment
        global_sentiment = sentiment.get('global_sentiment', {}).get('sentiment', 'neutral')
        market_impact = sentiment.get('impact_on_stock', {}).get('net_impact', 'mixed')
        
        # Calculate combined scores
        combined_score = (fund_score * 0.4 + tech_score * 0.4 + self._sentiment_to_score(global_sentiment) * 0.2)
        
        # Determine verdict
        if combined_score >= 75:
            verdict = "STRONG_BUY"
            confidence = "high"
        elif combined_score >= 60:
            verdict = "BUY"
            confidence = "medium"
        elif combined_score >= 45:
            verdict = "HOLD"
            confidence = "medium"
        elif combined_score >= 30:
            verdict = "REDUCE"
            confidence = "medium"
        else:
            verdict = "SELL"
            confidence = "high"
        
        # Check for conflicting signals
        conflicts = []
        if fund_signal == 'bullish' and tech_signal == 'bearish':
            conflicts.append("Fundamentals bullish but technicals weak - potential value trap or accumulation zone")
        if fund_signal == 'bearish' and tech_signal == 'bullish':
            conflicts.append("Technicals bullish but fundamentals weak - potential momentum trade only")
        if market_impact == 'negative' and (fund_signal == 'bullish' or tech_signal == 'bullish'):
            conflicts.append("Positive stock signals but negative market sentiment - trade with caution")
        
        return {
            "verdict": verdict,
            "combined_score": round(combined_score, 1),
            "confidence": confidence,
            "fundamental_contribution": f"{fund_signal} ({fund_score}/100)",
            "technical_contribution": f"{tech_signal} ({tech_score}/100)",
            "sentiment_contribution": f"{global_sentiment} ({market_impact})",
            "conflicts": conflicts if conflicts else ["No major conflicts detected"],
            "investment_horizons": {
                "intraday": self._get_intraday_verdict(technical, sentiment),
                "short_term": self._get_short_term_verdict(technical, fund_score),
                "medium_term": self._get_medium_term_verdict(fundamental, technical),
                "long_term": self._get_long_term_verdict(fundamental)
            }
        }
    
    def _sentiment_to_score(self, sentiment: str) -> float:
        """Convert sentiment to score."""
        mapping = {
            'strongly_bullish': 90,
            'bullish': 70,
            'neutral': 50,
            'bearish': 30,
            'strongly_bearish': 10
        }
        return mapping.get(sentiment, 50)
    
    def _get_intraday_verdict(self, technical: dict, sentiment: dict) -> dict:
        """Get intraday trading verdict."""
        tech_signal = technical.get('trading_signal', 'neutral')
        volume = technical.get('volume', {})
        momentum = technical.get('momentum', {})
        
        if tech_signal == 'bullish' and volume.get('above_vwap') and momentum.get('momentum_signal') == 'bullish':
            return {"signal": "BUY", "note": "Good intraday setup for long"}
        elif tech_signal == 'bearish' and not volume.get('above_vwap'):
            return {"signal": "SELL", "note": "Consider short or avoid"}
        else:
            return {"signal": "WAIT", "note": "No clear intraday setup"}
    
    def _get_short_term_verdict(self, technical: dict, fund_score: float) -> dict:
        """Get short-term (1-4 weeks) verdict."""
        ma = technical.get('moving_averages', {})
        
        if ma.get('above_sma_20') and ma.get('ma_signal') == 'bullish':
            return {"signal": "BUY", "note": "Above short-term averages, positive momentum"}
        elif not ma.get('above_sma_20') and ma.get('ma_signal') == 'bearish':
            return {"signal": "AVOID", "note": "Below short-term averages, weak momentum"}
        else:
            return {"signal": "NEUTRAL", "note": "Mixed short-term signals"}
    
    def _get_medium_term_verdict(self, fundamental: dict, technical: dict) -> dict:
        """Get medium-term (1-6 months) verdict."""
        ma = technical.get('moving_averages', {})
        growth = fundamental.get('growth', {})
        
        if ma.get('golden_cross') and growth.get('growth_signal') == 'bullish':
            return {"signal": "BUY", "note": "Technical and fundamental alignment"}
        elif not ma.get('golden_cross') and growth.get('growth_signal') == 'bearish':
            return {"signal": "AVOID", "note": "Weak technical and growth metrics"}
        else:
            return {"signal": "HOLD", "note": "Wait for clearer signals"}
    
    def _get_long_term_verdict(self, fundamental: dict) -> dict:
        """Get long-term (6+ months) verdict."""
        fund_signal = fundamental.get('fundamental_score', {}).get('signal', 'neutral')
        valuation = fundamental.get('valuation', {}).get('valuation_signal', 'neutral')
        health = fundamental.get('financial_health', {}).get('health_signal', 'neutral')
        
        if fund_signal == 'bullish' and health == 'healthy':
            return {"signal": "ACCUMULATE", "note": "Strong fundamentals for long-term holding"}
        elif fund_signal == 'bearish' or health == 'risky':
            return {"signal": "AVOID", "note": "Fundamental concerns for long-term"}
        else:
            return {"signal": "WATCHLIST", "note": "Add to watchlist, wait for better entry"}
    
    def _generate_comprehensive_summary(self, fundamental: dict, technical: dict, 
                                         sentiment: dict, news: dict, verdict: dict,
                                         historical_correlation: dict = None) -> str:
        """Generate human-readable comprehensive summary."""
        
        lines = [
            f"# COMPREHENSIVE ANALYSIS REPORT: {self.base_symbol}",
            f"**Analysis Time:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"**Company:** {fundamental.get('company_name', self.base_symbol)}",
            f"**Sector:** {fundamental.get('sector', 'N/A')} | **Industry:** {fundamental.get('industry', 'N/A')}",
            "",
            "---",
            "",
            f"## OVERALL VERDICT: {verdict.get('verdict')}",
            f"**Combined Score:** {verdict.get('combined_score')}/100 | **Confidence:** {verdict.get('confidence').upper()}",
            "",
            "### Investment Horizon Recommendations:",
            f"- **Intraday:** {verdict['investment_horizons']['intraday']['signal']} - {verdict['investment_horizons']['intraday']['note']}",
            f"- **Short Term (1-4 weeks):** {verdict['investment_horizons']['short_term']['signal']} - {verdict['investment_horizons']['short_term']['note']}",
            f"- **Medium Term (1-6 months):** {verdict['investment_horizons']['medium_term']['signal']} - {verdict['investment_horizons']['medium_term']['note']}",
            f"- **Long Term (6+ months):** {verdict['investment_horizons']['long_term']['signal']} - {verdict['investment_horizons']['long_term']['note']}",
            "",
            "---",
            "",
            "## FUNDAMENTAL ANALYSIS",
            f"**Score:** {fundamental.get('fundamental_score', {}).get('score', 'N/A')}/100",
            "",
            "### Valuation:",
            f"- P/E Ratio: {fundamental.get('valuation', {}).get('pe_ratio', 'N/A')} ({fundamental.get('valuation', {}).get('pe_assessment', 'N/A')})",
            f"- P/B Ratio: {fundamental.get('valuation', {}).get('pb_ratio', 'N/A')}",
            f"- Valuation Signal: {fundamental.get('valuation', {}).get('valuation_signal', 'N/A').upper()}",
            "",
            "### Profitability:",
            f"- ROE: {fundamental.get('profitability', {}).get('roe', 'N/A')}%",
            f"- Profit Margin: {fundamental.get('profitability', {}).get('profit_margin', 'N/A')}%",
            f"- Profitability Signal: {fundamental.get('profitability', {}).get('profitability_signal', 'N/A').upper()}",
            "",
            "### Growth:",
            f"- Revenue Growth: {fundamental.get('growth', {}).get('revenue_growth', 'N/A')}%",
            f"- Earnings Growth: {fundamental.get('growth', {}).get('earnings_growth', 'N/A')}%",
            f"- 1Y Price Change: {fundamental.get('growth', {}).get('price_growth_1y', 'N/A')}%",
            "",
            "### Financial Health:",
            f"- Debt/Equity: {fundamental.get('financial_health', {}).get('debt_to_equity', 'N/A')}",
            f"- Current Ratio: {fundamental.get('financial_health', {}).get('current_ratio', 'N/A')}",
            f"- Health Signal: {fundamental.get('financial_health', {}).get('health_signal', 'N/A').upper()}",
            "",
            "---",
            "",
            "## TECHNICAL ANALYSIS",
        ]
        
        # Technical section
        price_levels = technical.get('price_levels', {})
        ma = technical.get('moving_averages', {})
        momentum = technical.get('momentum', {})
        volume = technical.get('volume', {})
        
        lines.extend([
            f"**Current Price:** ₹{price_levels.get('current_price', 'N/A')} ({price_levels.get('day_change_pct', 0):+.2f}%)",
            f"**52W High/Low:** ₹{price_levels.get('week_52_high', 'N/A')} / ₹{price_levels.get('week_52_low', 'N/A')}",
            "",
            "### Moving Averages:",
            f"- SMA 20: ₹{ma.get('sma_20', 'N/A')} | SMA 50: ₹{ma.get('sma_50', 'N/A')} | SMA 200: ₹{ma.get('sma_200', 'N/A')}",
            f"- Price vs SMA 200: {'Above ✅' if ma.get('above_sma_200') else 'Below ❌'}",
            f"- Golden Cross: {'Yes ✅' if ma.get('golden_cross') else 'No ❌'}",
            "",
            "### Momentum:",
            f"- RSI (14): {momentum.get('rsi', 'N/A')} ({momentum.get('rsi_signal', 'N/A').upper()})",
            f"- MACD Signal: {momentum.get('macd_signal', 'N/A').upper()}",
            "",
            "### Volume:",
            f"- Volume Ratio: {volume.get('volume_ratio', 'N/A')}x average",
            f"- Price vs VWAP: {'Above ✅' if volume.get('above_vwap') else 'Below ❌' if volume.get('above_vwap') is False else 'N/A'}",
            "",
            "---",
            "",
            "## MARKET SENTIMENT",
        ])
        
        # Sentiment section
        global_sent = sentiment.get('global_sentiment', {})
        impact = sentiment.get('impact_on_stock', {})
        
        lines.extend([
            f"**Global Sentiment:** {global_sent.get('sentiment', 'N/A').upper()} ({global_sent.get('bullish_pct', 'N/A')}% markets bullish)",
            "",
            "### Key Impact Factors:",
        ])
        
        for factor in impact.get('factors', [])[:5]:
            icon = "🟢" if factor['impact'] == 'positive' else "🔴" if factor['impact'] == 'negative' else "🟡"
            lines.append(f"- {icon} {factor['factor']} ({factor['severity']})")
        
        lines.extend([
            "",
            f"**Net Market Impact:** {impact.get('net_impact', 'N/A').upper()}",
        ])
        
        # Historical Correlation Section (NEW)
        if historical_correlation and not historical_correlation.get('error'):
            lines.extend([
                "",
                "---",
                "",
                "## 📊 HISTORICAL CORRELATION (1 Year / 300+ Sessions)",
                f"**Total Sessions Analyzed:** {historical_correlation.get('total_trading_sessions', 'N/A')}",
                "",
            ])
            
            # Stock statistics
            stock_stats = historical_correlation.get('stock_statistics', {})
            lines.extend([
                "### Stock Performance:",
                f"- Up Days: {stock_stats.get('up_days', 'N/A')} ({stock_stats.get('up_days_pct', 'N/A')}%)",
                f"- Down Days: {stock_stats.get('down_days', 'N/A')}",
                f"- Avg Daily Return: {stock_stats.get('avg_daily_return_pct', 'N/A')}%",
                f"- Annualized Volatility: {stock_stats.get('annualized_volatility_pct', 'N/A')}%",
                "",
            ])
            
            # Index correlations table
            correlations = historical_correlation.get('index_correlations', {})
            if correlations:
                lines.extend([
                    "### Correlation with Market Indices:",
                    "",
                    "| Index | Correlation | Beta | Stock UP when Index UP | Stock DOWN when Index DOWN |",
                    "|-------|-------------|------|------------------------|---------------------------|",
                ])
                
                for idx_name, idx_data in correlations.items():
                    corr = idx_data.get('correlation_coefficient', 'N/A')
                    beta = idx_data.get('beta', 'N/A')
                    up_when_up = idx_data.get('when_index_up', {}).get('stock_up_pct', 'N/A')
                    down_when_down = idx_data.get('when_index_down', {}).get('stock_down_pct', 'N/A')
                    lines.append(f"| {idx_name} | {corr} | {beta} | {up_when_up}% | {down_when_down}% |")
                
                lines.append("")
                
                # Highlight Nifty correlation
                if "NIFTY_50" in correlations:
                    nifty = correlations["NIFTY_50"]
                    lines.extend([
                        "### 🎯 Key Finding - NIFTY Correlation:",
                        f"- Out of {nifty.get('index_up_days', 0)} sessions when NIFTY was UP:",
                        f"  - {self.base_symbol} was also UP: **{nifty['when_index_up']['stock_up']} times ({nifty['when_index_up']['stock_up_pct']}%)**",
                        f"  - Avg return on NIFTY up days: {nifty['when_index_up']['avg_stock_return_pct']}%",
                        f"- Out of {nifty.get('index_down_days', 0)} sessions when NIFTY was DOWN:",
                        f"  - {self.base_symbol} was also DOWN: **{nifty['when_index_down']['stock_down']} times ({nifty['when_index_down']['stock_down_pct']}%)**",
                        f"  - Avg return on NIFTY down days: {nifty['when_index_down']['avg_stock_return_pct']}%",
                        f"- **Directional Accuracy:** {nifty.get('directional_accuracy_pct', 'N/A')}%",
                        f"- **Beta:** {nifty.get('beta', 'N/A')} {'(High - amplifies market moves)' if nifty.get('beta', 1) > 1.2 else '(Defensive - smaller moves)' if nifty.get('beta', 1) < 0.8 else '(Market-like)'}",
                        "",
                    ])
                
                # S&P 500 correlation for overnight gap indication
                if "S&P_500" in correlations:
                    sp = correlations["S&P_500"]
                    lines.extend([
                        "### 🌍 Global Market Impact - S&P 500:",
                        f"- Correlation: {sp.get('correlation_coefficient', 'N/A')}",
                        f"- When S&P 500 is UP, {self.base_symbol} is UP: {sp['when_index_up']['stock_up_pct']}% of times",
                        f"- **Implication:** {'Watch US markets overnight - significant impact' if sp.get('correlation_coefficient', 0) > 0.3 else 'Limited overnight US market impact'}",
                        "",
                    ])
            
            # Insights
            insights = historical_correlation.get('insights', [])
            if insights:
                lines.extend([
                    "### 💡 Key Insights:",
                ])
                for insight in insights[:5]:
                    lines.append(f"- {insight}")
                lines.append("")
            
            # Trading implications
            implications = historical_correlation.get('trading_implications', {})
            if implications:
                if implications.get('pre_market_strategy'):
                    lines.extend([
                        "### Pre-Market Strategy:",
                    ])
                    for imp in implications['pre_market_strategy'][:3]:
                        lines.append(f"- {imp}")
                    lines.append("")
                
                if implications.get('intraday_strategy'):
                    lines.extend([
                        "### Intraday Strategy:",
                    ])
                    for imp in implications['intraday_strategy'][:3]:
                        lines.append(f"- {imp}")
                    lines.append("")
                
                if implications.get('risk_management'):
                    lines.extend([
                        "### Risk Management:",
                    ])
                    for imp in implications['risk_management'][:3]:
                        lines.append(f"- {imp}")
        
        lines.extend([
            "",
            "---",
            "",
            "## NEWS & EVENTS TO WATCH",
        ])
        
        # News section
        sector_factors = news.get('sector_factors', {})
        lines.extend([
            f"**Sector:** {sector_factors.get('sector', 'N/A')}",
            "",
            "### Key Factors:",
        ])
        for factor in sector_factors.get('key_factors', [])[:3]:
            lines.append(f"- {factor}")
        
        lines.extend([
            "",
            "### Risks:",
        ])
        for risk in sector_factors.get('risks', [])[:3]:
            lines.append(f"- ⚠️ {risk}")
        
        lines.extend([
            "",
            "### Opportunities:",
        ])
        for opp in sector_factors.get('opportunities', [])[:3]:
            lines.append(f"- 💡 {opp}")
        
        # Conflicts section
        lines.extend([
            "",
            "---",
            "",
            "## ⚠️ ALERTS & CONFLICTS",
        ])
        for conflict in verdict.get('conflicts', []):
            lines.append(f"- {conflict}")
        
        # Disclaimer
        lines.extend([
            "",
            "---",
            "",
            "## DISCLAIMER",
            "This analysis is for educational purposes only. Please conduct your own research and consult with a SEBI-registered investment advisor before making any investment decisions. Past performance is not indicative of future results.",
            "",
            "**Risk Management:**",
            "- Never invest more than you can afford to lose",
            "- Always use stop losses",
            "- Diversify your portfolio",
            "- Position sizing: Max 5% of portfolio in single stock"
        ])
        
        return "\n".join(lines)
    
    # =========================================================================
    # HELPER METHODS
    # =========================================================================
    
    def _format_market_cap(self, market_cap: float) -> str:
        """Format market cap in Indian numbering."""
        if not market_cap:
            return "N/A"
        
        crore = market_cap / 1e7
        if crore >= 100000:
            return f"₹{crore/100000:.2f} Lakh Cr"
        elif crore >= 1000:
            return f"₹{crore/1000:.2f}K Cr"
        else:
            return f"₹{crore:.2f} Cr"
    
    def _assess_pe(self, pe: float) -> str:
        """Assess P/E ratio."""
        if pe is None:
            return "N/A"
        if pe < 0:
            return "Negative (Loss-making)"
        if pe < 15:
            return "Undervalued"
        if pe < 25:
            return "Fairly valued"
        if pe < 40:
            return "Premium valued"
        return "Expensive"
    
    def _assess_pb(self, pb: float) -> str:
        """Assess P/B ratio."""
        if pb is None:
            return "N/A"
        if pb < 1:
            return "Below book value"
        if pb < 2:
            return "Fair"
        if pb < 4:
            return "Premium"
        return "Very expensive"
    
    def _assess_roe(self, roe: float) -> str:
        """Assess ROE."""
        if roe is None:
            return "N/A"
        roe_pct = roe * 100
        if roe_pct < 0:
            return "Negative"
        if roe_pct < 10:
            return "Below average"
        if roe_pct < 15:
            return "Average"
        if roe_pct < 20:
            return "Good"
        return "Excellent"
    
    def _assess_debt(self, debt_equity: float) -> str:
        """Assess debt to equity ratio."""
        if debt_equity is None:
            return "N/A"
        if debt_equity < 0.5:
            return "Low debt - Conservative"
        if debt_equity < 1:
            return "Moderate debt"
        if debt_equity < 2:
            return "High debt"
        return "Very high debt - Risky"
    
    def _valuation_signal(self, pe: float, pb: float, peg: float) -> str:
        """Generate valuation signal."""
        score = 0
        count = 0
        
        if pe:
            if pe < 15:
                score += 2
            elif pe < 25:
                score += 1
            elif pe > 40:
                score -= 1
            count += 1
        
        if pb:
            if pb < 2:
                score += 1
            elif pb > 4:
                score -= 1
            count += 1
        
        if peg:
            if peg < 1:
                score += 2
            elif peg < 2:
                score += 1
            count += 1
        
        if count == 0:
            return "neutral"
        
        avg_score = score / count
        if avg_score >= 1:
            return "undervalued"
        elif avg_score >= 0:
            return "fairly_valued"
        return "overvalued"
    
    def _profitability_signal(self, roe: float, profit_margin: float) -> str:
        """Generate profitability signal."""
        if roe and profit_margin:
            if roe > 0.15 and profit_margin > 0.10:
                return "highly_profitable"
            elif roe > 0.10 and profit_margin > 0.05:
                return "profitable"
            elif roe > 0 and profit_margin > 0:
                return "marginally_profitable"
            return "unprofitable"
        return "neutral"
    
    def _growth_signal(self, revenue_growth: float, earnings_growth: float) -> str:
        """Generate growth signal."""
        if revenue_growth and earnings_growth:
            if revenue_growth > 0.15 and earnings_growth > 0.15:
                return "high_growth"
            elif revenue_growth > 0.05 and earnings_growth > 0.05:
                return "moderate_growth"
            elif revenue_growth > 0 or earnings_growth > 0:
                return "low_growth"
            return "declining"
        return "neutral"
    
    def _health_signal(self, debt_equity: float, current_ratio: float) -> str:
        """Generate financial health signal."""
        if debt_equity is not None and current_ratio is not None:
            if debt_equity < 1 and current_ratio > 1.5:
                return "healthy"
            elif debt_equity < 2 and current_ratio > 1:
                return "moderate"
            return "risky"
        return "neutral"
    
    def _dividend_signal(self, div_yield: float, payout: float) -> str:
        """Generate dividend signal."""
        if div_yield:
            if div_yield > 0.03:
                return "high_yield"
            elif div_yield > 0.01:
                return "moderate_yield"
            return "low_yield"
        return "no_dividend"
    
    def _calculate_fundamental_score(self, valuation: dict, profitability: dict, 
                                     growth: dict, health: dict, dividend: dict) -> dict:
        """Calculate overall fundamental score."""
        score = 50  # Start neutral
        
        # Valuation (25 points max)
        val_signal = valuation.get('valuation_signal', 'neutral')
        if val_signal == 'undervalued':
            score += 25
        elif val_signal == 'fairly_valued':
            score += 10
        elif val_signal == 'overvalued':
            score -= 10
        
        # Profitability (25 points max)
        prof_signal = profitability.get('profitability_signal', 'neutral')
        if prof_signal == 'highly_profitable':
            score += 25
        elif prof_signal == 'profitable':
            score += 15
        elif prof_signal == 'marginally_profitable':
            score += 5
        elif prof_signal == 'unprofitable':
            score -= 15
        
        # Growth (20 points max)
        growth_signal = growth.get('growth_signal', 'neutral')
        if growth_signal == 'high_growth':
            score += 20
        elif growth_signal == 'moderate_growth':
            score += 10
        elif growth_signal == 'declining':
            score -= 15
        
        # Health (20 points max)
        health_signal = health.get('health_signal', 'neutral')
        if health_signal == 'healthy':
            score += 20
        elif health_signal == 'moderate':
            score += 5
        elif health_signal == 'risky':
            score -= 15
        
        # Dividend (10 points max)
        div_signal = dividend.get('dividend_signal', 'neutral')
        if div_signal == 'high_yield':
            score += 10
        elif div_signal == 'moderate_yield':
            score += 5
        
        # Cap between 0-100
        score = max(0, min(100, score))
        
        # Determine signal
        if score >= 70:
            signal = "bullish"
        elif score >= 50:
            signal = "neutral"
        else:
            signal = "bearish"
        
        return {
            "score": score,
            "signal": signal,
            "interpretation": self._interpret_fundamental_score(score)
        }
    
    def _interpret_fundamental_score(self, score: int) -> str:
        """Interpret fundamental score."""
        if score >= 80:
            return "Excellent fundamentals - Strong buy for long term"
        elif score >= 65:
            return "Good fundamentals - Suitable for accumulation"
        elif score >= 50:
            return "Average fundamentals - Hold or watchlist"
        elif score >= 35:
            return "Weak fundamentals - Avoid or reduce"
        return "Poor fundamentals - Stay away"
    
    def _calculate_technical_score(self, price_levels: dict, ma: dict, 
                                   momentum: dict, volume: dict) -> dict:
        """Calculate technical score."""
        score = 50
        
        # Moving average score (30 points)
        if ma.get('above_sma_200'):
            score += 10
        if ma.get('above_sma_50'):
            score += 10
        if ma.get('golden_cross'):
            score += 10
        
        # Momentum score (30 points)
        rsi = momentum.get('rsi', 50)
        if 40 <= rsi <= 60:
            score += 10  # Healthy RSI
        elif rsi < 30:
            score += 15  # Oversold - buying opportunity
        elif rsi > 70:
            score -= 10  # Overbought
        
        if momentum.get('macd_signal') == 'bullish':
            score += 10
        else:
            score -= 5
        
        # Volume score (20 points)
        if volume.get('above_vwap'):
            score += 10
        if volume.get('volume_ratio', 1) > 1:
            score += 10
        
        score = max(0, min(100, score))
        
        if score >= 70:
            signal = "bullish"
        elif score >= 50:
            signal = "neutral"
        else:
            signal = "bearish"
        
        return {
            "score": score,
            "signal": signal
        }
    
    def _get_trading_signal(self, tech_score: dict) -> str:
        """Get trading signal from technical score."""
        score = tech_score.get('score', 50)
        if score >= 75:
            return "strong_buy"
        elif score >= 60:
            return "buy"
        elif score >= 45:
            return "neutral"
        elif score >= 30:
            return "sell"
        return "strong_sell"
    
    def _get_investment_recommendation(self, fund_score: dict) -> dict:
        """Get investment recommendation based on fundamentals."""
        signal = fund_score.get('signal', 'neutral')
        score = fund_score.get('score', 50)
        
        return {
            "short_term": "Follow technical signals" if signal != 'bearish' else "Avoid",
            "medium_term": "Accumulate on dips" if signal == 'bullish' else "Wait" if signal == 'neutral' else "Avoid",
            "long_term": "Strong Buy" if score >= 75 else "Buy" if score >= 60 else "Hold" if score >= 45 else "Avoid"
        }


# ============================================================================
# Public API
# ============================================================================

def analyze_stock_comprehensive(symbol: str) -> dict:
    """
    Main entry point for comprehensive stock analysis.
    
    Args:
        symbol: Stock symbol (e.g., 'RELIANCE', 'TCS.NS')
    
    Returns:
        Complete comprehensive analysis report
    """
    analyzer = IndiaComprehensiveAnalyzer(symbol)
    return analyzer.run_comprehensive_analysis()


def get_analysis_summary(symbol: str) -> str:
    """Get only the text summary of comprehensive analysis."""
    report = analyze_stock_comprehensive(symbol)
    return report.get('summary', 'Analysis failed')


# Tool specification for agent
TOOL_SPEC = {
    "name": "india_comprehensive_analysis",
    "description": """Complete stock analysis for Indian markets covering:
    
    1. FUNDAMENTAL ANALYSIS (Long Term):
       - Valuation (P/E, P/B, EV/EBITDA, PEG)
       - Profitability (ROE, ROA, Margins)
       - Growth (Revenue, Earnings, Price)
       - Financial Health (Debt, Liquidity)
       - Dividends
    
    2. TECHNICAL ANALYSIS (Short Term):
       - Price Action & Key Levels
       - Moving Averages (SMA, EMA)
       - Momentum (RSI, MACD)
       - Volume & VWAP
       - Support/Resistance
    
    3. MARKET SENTIMENT:
       - Global Markets Impact (US, Asia, Europe)
       - India VIX & Volatility
       - Currency Impact
       - Commodity Prices
    
    4. NEWS & EVENTS:
       - Sector-specific factors
       - Key events calendar
       - Risks & Opportunities
    
    5. OVERALL VERDICT:
       - Combined score
       - Investment horizon recommendations
       - Conflict detection
    """,
    "parameters": {
        "type": "object",
        "properties": {
            "symbol": {
                "type": "string",
                "description": "Stock symbol (e.g., 'RELIANCE', 'TCS.NS', 'INFY')"
            }
        },
        "required": ["symbol"]
    }
}


if __name__ == "__main__":
    # Test
    report = analyze_stock_comprehensive("RELIANCE")
    print(report.get('summary'))
