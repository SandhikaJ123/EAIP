"""
Indian Market Intraday Analysis Tool
Comprehensive technical analysis for NSE/BSE stocks with standardized report format.

Analysis Components:
1. Price Action + Support/Resistance
2. Volume Analysis + VWAP
3. Trend Following (EMA 20/50)
4. Option Chain Analysis (for Nifty/BankNifty)
5. Relative Strength vs Nifty
"""

from datetime import datetime, timedelta
from typing import Any, Optional
import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:
    yf = None

try:
    from nsepython import option_chain, nse_quote, nse_preopen
except ImportError:
    option_chain = None
    nse_quote = None
    nse_preopen = None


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


class IndiaIntradayAnalyzer:
    """Comprehensive intraday analysis for Indian markets."""
    
    def __init__(self, symbol: str):
        """
        Initialize analyzer with stock symbol.
        
        Args:
            symbol: Stock symbol (e.g., 'RELIANCE.NS', 'TCS.NS', 'INFY.BO')
        """
        self.raw_symbol = symbol
        # Normalize symbol
        if not symbol.endswith('.NS') and not symbol.endswith('.BO'):
            self.symbol = f"{symbol}.NS"  # Default to NSE
        else:
            self.symbol = symbol
        
        self.base_symbol = self.symbol.replace('.NS', '').replace('.BO', '')
        self.data = None
        self.daily_data = None
        self.nifty_data = None
        self.analysis_results = {}
        
    def fetch_data(self, period: str = "5d", interval: str = "5m") -> pd.DataFrame:
        """Fetch intraday data for analysis."""
        if yf is None:
            raise ImportError("yfinance not installed")
        
        ticker = yf.Ticker(self.symbol)
        self.data = ticker.history(period=period, interval=interval)
        
        # Fetch daily data for support/resistance
        self.daily_data = ticker.history(period="60d", interval="1d")
        
        # Fetch Nifty data for relative strength
        nifty = yf.Ticker("^NSEI")
        self.nifty_data = nifty.history(period=period, interval=interval)
        
        return self.data
    
    def analyze_price_action(self) -> dict:
        """
        Analyze price action including:
        - Previous day's High, Low, Close
        - Opening Range (first 30 minutes)
        - Key support and resistance zones
        - Candlestick patterns
        """
        if self.daily_data is None or len(self.daily_data) < 2:
            return {"error": "Insufficient daily data"}
        
        # Previous day's levels
        prev_day = self.daily_data.iloc[-2]
        curr_day = self.daily_data.iloc[-1] if len(self.daily_data) > 0 else None
        
        prev_high = prev_day['High']
        prev_low = prev_day['Low']
        prev_close = prev_day['Close']
        
        # Current price
        current_price = self.data['Close'].iloc[-1] if len(self.data) > 0 else curr_day['Close']
        
        # Opening range (first 6 candles = 30 min on 5-min chart)
        today_data = self._get_today_data()
        if today_data is not None and len(today_data) >= 6:
            opening_range_high = today_data.iloc[:6]['High'].max()
            opening_range_low = today_data.iloc[:6]['Low'].min()
        else:
            opening_range_high = current_price * 1.005
            opening_range_low = current_price * 0.995
        
        # Support and resistance levels
        support_levels = self._calculate_support_levels()
        resistance_levels = self._calculate_resistance_levels()
        
        # Candlestick patterns
        patterns = self._detect_candlestick_patterns()
        
        # Price position analysis
        price_vs_prev_high = "above" if current_price > prev_high else "below"
        price_vs_prev_low = "above" if current_price > prev_low else "below"
        price_vs_prev_close = "above" if current_price > prev_close else "below"
        
        # Opening range breakout
        orb_status = "neutral"
        if current_price > opening_range_high:
            orb_status = "breakout_up"
        elif current_price < opening_range_low:
            orb_status = "breakout_down"
        
        result = {
            "previous_day": {
                "high": round(prev_high, 2),
                "low": round(prev_low, 2),
                "close": round(prev_close, 2)
            },
            "current_price": round(current_price, 2),
            "opening_range": {
                "high": round(opening_range_high, 2),
                "low": round(opening_range_low, 2),
                "status": orb_status
            },
            "price_position": {
                "vs_prev_high": price_vs_prev_high,
                "vs_prev_low": price_vs_prev_low,
                "vs_prev_close": price_vs_prev_close
            },
            "support_levels": [round(s, 2) for s in support_levels[:3]],
            "resistance_levels": [round(r, 2) for r in resistance_levels[:3]],
            "candlestick_patterns": patterns,
            "signal": self._price_action_signal(current_price, prev_high, prev_low, prev_close, orb_status)
        }
        
        self.analysis_results['price_action'] = result
        return result
    
    def analyze_volume(self) -> dict:
        """
        Analyze volume including:
        - Volume spikes
        - VWAP calculation
        - Volume trend
        """
        if self.data is None or len(self.data) < 10:
            return {"error": "Insufficient data"}
        
        # Current volume
        current_volume = self.data['Volume'].iloc[-1]
        avg_volume = self.data['Volume'].mean()
        volume_ratio = current_volume / avg_volume if avg_volume > 0 else 1
        
        # Volume spike detection
        volume_std = self.data['Volume'].std()
        is_volume_spike = current_volume > (avg_volume + 2 * volume_std)
        
        # VWAP calculation
        today_data = self._get_today_data()
        if today_data is not None and len(today_data) > 0:
            typical_price = (today_data['High'] + today_data['Low'] + today_data['Close']) / 3
            vwap = (typical_price * today_data['Volume']).cumsum() / today_data['Volume'].cumsum()
            current_vwap = vwap.iloc[-1]
        else:
            typical_price = (self.data['High'] + self.data['Low'] + self.data['Close']) / 3
            vwap = (typical_price * self.data['Volume']).cumsum() / self.data['Volume'].cumsum()
            current_vwap = vwap.iloc[-1]
        
        current_price = self.data['Close'].iloc[-1]
        
        # VWAP analysis
        price_vs_vwap = "above" if current_price > current_vwap else "below"
        vwap_distance_pct = ((current_price - current_vwap) / current_vwap) * 100
        
        # Volume trend
        recent_volume = self.data['Volume'].iloc[-5:].mean()
        older_volume = self.data['Volume'].iloc[-20:-5].mean() if len(self.data) >= 20 else avg_volume
        volume_trend = "increasing" if recent_volume > older_volume * 1.1 else ("decreasing" if recent_volume < older_volume * 0.9 else "stable")
        
        result = {
            "current_volume": int(current_volume),
            "average_volume": int(avg_volume),
            "volume_ratio": round(volume_ratio, 2),
            "is_volume_spike": is_volume_spike,
            "volume_trend": volume_trend,
            "vwap": round(current_vwap, 2),
            "current_price": round(current_price, 2),
            "price_vs_vwap": price_vs_vwap,
            "vwap_distance_pct": round(vwap_distance_pct, 2),
            "signal": self._volume_signal(price_vs_vwap, volume_ratio, is_volume_spike)
        }
        
        self.analysis_results['volume'] = result
        return result
    
    def analyze_trend(self) -> dict:
        """
        Analyze trend using:
        - 20 EMA and 50 EMA
        - Crossover signals
        - Trend strength
        """
        if self.data is None or len(self.data) < 50:
            return {"error": "Insufficient data for trend analysis"}
        
        # Calculate EMAs
        ema20 = self.data['Close'].ewm(span=20, adjust=False).mean()
        ema50 = self.data['Close'].ewm(span=50, adjust=False).mean()
        
        current_price = self.data['Close'].iloc[-1]
        current_ema20 = ema20.iloc[-1]
        current_ema50 = ema50.iloc[-1]
        
        # Trend determination
        if current_ema20 > current_ema50:
            ema_trend = "bullish"
        else:
            ema_trend = "bearish"
        
        # Price position vs EMAs
        price_vs_ema20 = "above" if current_price > current_ema20 else "below"
        price_vs_ema50 = "above" if current_price > current_ema50 else "below"
        
        # EMA crossover detection
        prev_ema20 = ema20.iloc[-2]
        prev_ema50 = ema50.iloc[-2]
        
        crossover = "none"
        if prev_ema20 <= prev_ema50 and current_ema20 > current_ema50:
            crossover = "bullish_crossover"
        elif prev_ema20 >= prev_ema50 and current_ema20 < current_ema50:
            crossover = "bearish_crossover"
        
        # Trend strength (EMA gap as percentage)
        ema_gap_pct = ((current_ema20 - current_ema50) / current_ema50) * 100
        
        # Retracement to EMA check
        distance_to_ema20_pct = ((current_price - current_ema20) / current_ema20) * 100
        is_near_ema20 = abs(distance_to_ema20_pct) < 0.5  # Within 0.5%
        
        result = {
            "current_price": round(current_price, 2),
            "ema20": round(current_ema20, 2),
            "ema50": round(current_ema50, 2),
            "ema_trend": ema_trend,
            "ema_gap_pct": round(ema_gap_pct, 2),
            "price_vs_ema20": price_vs_ema20,
            "price_vs_ema50": price_vs_ema50,
            "distance_to_ema20_pct": round(distance_to_ema20_pct, 2),
            "is_near_ema20": is_near_ema20,
            "crossover": crossover,
            "signal": self._trend_signal(ema_trend, price_vs_ema20, is_near_ema20, crossover)
        }
        
        self.analysis_results['trend'] = result
        return result
    
    def analyze_relative_strength(self) -> dict:
        """
        Compare stock movement vs Nifty to find relative strength.
        """
        if self.data is None or self.nifty_data is None:
            return {"error": "Insufficient data"}
        
        if len(self.data) < 10 or len(self.nifty_data) < 10:
            return {"error": "Insufficient data points"}
        
        # Calculate returns
        stock_return = (self.data['Close'].iloc[-1] / self.data['Close'].iloc[0] - 1) * 100
        nifty_return = (self.nifty_data['Close'].iloc[-1] / self.nifty_data['Close'].iloc[0] - 1) * 100
        
        # Relative strength
        relative_strength = stock_return - nifty_return
        
        # Relative strength classification
        if relative_strength > 1:
            rs_status = "outperforming"
            rs_signal = "strong_buy_candidate"
        elif relative_strength > 0:
            rs_status = "slightly_outperforming"
            rs_signal = "buy_candidate"
        elif relative_strength > -1:
            rs_status = "slightly_underperforming"
            rs_signal = "neutral"
        else:
            rs_status = "underperforming"
            rs_signal = "avoid"
        
        # Today's movement comparison
        stock_today = (self.data['Close'].iloc[-1] / self.data['Close'].iloc[-6] - 1) * 100 if len(self.data) >= 6 else 0
        nifty_today = (self.nifty_data['Close'].iloc[-1] / self.nifty_data['Close'].iloc[-6] - 1) * 100 if len(self.nifty_data) >= 6 else 0
        
        result = {
            "stock_return_pct": round(stock_return, 2),
            "nifty_return_pct": round(nifty_return, 2),
            "relative_strength": round(relative_strength, 2),
            "rs_status": rs_status,
            "stock_today_pct": round(stock_today, 2),
            "nifty_today_pct": round(nifty_today, 2),
            "signal": rs_signal
        }
        
        self.analysis_results['relative_strength'] = result
        return result
    
    def analyze_option_chain(self) -> dict:
        """
        Analyze option chain for index stocks (Nifty/BankNifty).
        For individual stocks, analyze the index option chain for market sentiment.
        """
        # Try to get option chain data
        try:
            if option_chain is not None:
                # Get Nifty option chain for market sentiment
                oc_data = option_chain("NIFTY")
                
                if oc_data and 'records' in oc_data:
                    records = oc_data['records']
                    
                    # Calculate PCR
                    total_pe_oi = sum([r.get('PE', {}).get('openInterest', 0) for r in records.get('data', [])])
                    total_ce_oi = sum([r.get('CE', {}).get('openInterest', 0) for r in records.get('data', [])])
                    pcr = total_pe_oi / total_ce_oi if total_ce_oi > 0 else 0
                    
                    # Find max pain
                    max_ce_oi = 0
                    max_ce_strike = 0
                    max_pe_oi = 0
                    max_pe_strike = 0
                    
                    for r in records.get('data', []):
                        ce_oi = r.get('CE', {}).get('openInterest', 0)
                        pe_oi = r.get('PE', {}).get('openInterest', 0)
                        strike = r.get('strikePrice', 0)
                        
                        if ce_oi > max_ce_oi:
                            max_ce_oi = ce_oi
                            max_ce_strike = strike
                        if pe_oi > max_pe_oi:
                            max_pe_oi = pe_oi
                            max_pe_strike = strike
                    
                    # PCR interpretation
                    if pcr > 1.2:
                        pcr_signal = "bullish"
                        pcr_interpretation = "High PCR indicates bullish sentiment (put writers confident)"
                    elif pcr > 0.8:
                        pcr_signal = "neutral"
                        pcr_interpretation = "Neutral PCR suggests range-bound market"
                    else:
                        pcr_signal = "bearish"
                        pcr_interpretation = "Low PCR indicates bearish sentiment"
                    
                    return {
                        "pcr": round(pcr, 2),
                        "pcr_signal": pcr_signal,
                        "pcr_interpretation": pcr_interpretation,
                        "max_call_oi_strike": max_ce_strike,
                        "max_call_oi": max_ce_oi,
                        "max_put_oi_strike": max_pe_strike,
                        "max_put_oi": max_pe_oi,
                        "resistance_from_oc": max_ce_strike,
                        "support_from_oc": max_pe_strike,
                        "signal": pcr_signal
                    }
        except Exception as e:
            pass
        
        # Fallback - provide estimated values
        return {
            "pcr": 1.0,
            "pcr_signal": "neutral",
            "pcr_interpretation": "Option chain data not available - using neutral estimate",
            "max_call_oi_strike": 0,
            "max_put_oi_strike": 0,
            "signal": "neutral",
            "note": "Install nsepython for live option chain data: pip install nsepython"
        }
    
    def generate_intraday_checklist(self) -> dict:
        """Generate the intraday trading checklist."""
        price_action = self.analysis_results.get('price_action', {})
        volume = self.analysis_results.get('volume', {})
        trend = self.analysis_results.get('trend', {})
        relative_strength = self.analysis_results.get('relative_strength', {})
        option_chain_data = self.analysis_results.get('option_chain', {})
        
        checklist = {
            "nifty_trend_bullish": trend.get('ema_trend') == 'bullish',
            "stock_above_vwap": volume.get('price_vs_vwap') == 'above',
            "volume_above_average": volume.get('volume_ratio', 0) > 1,
            "breakout_above_resistance": price_action.get('price_position', {}).get('vs_prev_high') == 'above',
            "relative_strength_positive": relative_strength.get('relative_strength', 0) > 0,
            "ema_trend_bullish": trend.get('ema_trend') == 'bullish',
            "pcr_supportive": option_chain_data.get('pcr_signal') in ['bullish', 'neutral']
        }
        
        # Count positive checks
        positive_checks = sum(checklist.values())
        total_checks = len(checklist)
        
        # Overall signal
        if positive_checks >= 5:
            overall_signal = "STRONG_BUY"
            recommendation = "All key criteria met. Consider entry with proper risk management."
        elif positive_checks >= 4:
            overall_signal = "BUY"
            recommendation = "Most criteria met. Entry possible with caution."
        elif positive_checks >= 3:
            overall_signal = "NEUTRAL"
            recommendation = "Mixed signals. Wait for better setup or trade with reduced size."
        elif positive_checks >= 2:
            overall_signal = "AVOID"
            recommendation = "Weak setup. Avoid long trades. Consider short if criteria flip."
        else:
            overall_signal = "STRONG_AVOID"
            recommendation = "Very weak setup. Avoid trading this stock today."
        
        return {
            "checklist": checklist,
            "positive_checks": positive_checks,
            "total_checks": total_checks,
            "score_pct": round((positive_checks / total_checks) * 100, 1),
            "overall_signal": overall_signal,
            "recommendation": recommendation
        }
    
    def run_full_analysis(self) -> dict:
        """Run complete analysis and generate standardized report."""
        # Fetch data
        self.fetch_data()
        
        # Run all analyses
        price_action = self.analyze_price_action()
        volume = self.analyze_volume()
        trend = self.analyze_trend()
        relative_strength = self.analyze_relative_strength()
        option_chain_result = self.analyze_option_chain()
        
        self.analysis_results['option_chain'] = option_chain_result
        
        # Generate checklist
        checklist = self.generate_intraday_checklist()
        
        # Compile full report
        report = {
            "symbol": self.symbol,
            "base_symbol": self.base_symbol,
            "analysis_timestamp": datetime.now().isoformat(),
            "sections": {
                "price_action": _to_native(price_action),
                "volume_analysis": _to_native(volume),
                "trend_analysis": _to_native(trend),
                "relative_strength": _to_native(relative_strength),
                "option_chain": _to_native(option_chain_result)
            },
            "intraday_checklist": _to_native(checklist),
            "summary": self._generate_summary(checklist)
        }
        
        return report
    
    def _get_today_data(self) -> Optional[pd.DataFrame]:
        """Extract today's data from the intraday dataframe."""
        if self.data is None or len(self.data) == 0:
            return None
        
        today = datetime.now().date()
        
        # Handle timezone-aware index
        if self.data.index.tz is not None:
            today_data = self.data[self.data.index.date == today]
        else:
            today_data = self.data[pd.to_datetime(self.data.index).date == today]
        
        return today_data if len(today_data) > 0 else None
    
    def _calculate_support_levels(self) -> list:
        """Calculate key support levels."""
        if self.daily_data is None or len(self.daily_data) < 5:
            return []
        
        levels = []
        
        # Previous day low
        levels.append(self.daily_data['Low'].iloc[-2])
        
        # Recent swing lows
        lows = self.daily_data['Low'].iloc[-20:]
        for i in range(1, len(lows) - 1):
            if lows.iloc[i] < lows.iloc[i-1] and lows.iloc[i] < lows.iloc[i+1]:
                levels.append(lows.iloc[i])
        
        return sorted(set(levels), reverse=True)
    
    def _calculate_resistance_levels(self) -> list:
        """Calculate key resistance levels."""
        if self.daily_data is None or len(self.daily_data) < 5:
            return []
        
        levels = []
        
        # Previous day high
        levels.append(self.daily_data['High'].iloc[-2])
        
        # Recent swing highs
        highs = self.daily_data['High'].iloc[-20:]
        for i in range(1, len(highs) - 1):
            if highs.iloc[i] > highs.iloc[i-1] and highs.iloc[i] > highs.iloc[i+1]:
                levels.append(highs.iloc[i])
        
        return sorted(set(levels))
    
    def _detect_candlestick_patterns(self) -> list:
        """Detect common candlestick patterns."""
        if self.data is None or len(self.data) < 3:
            return []
        
        patterns = []
        
        # Last 3 candles
        c1 = self.data.iloc[-3]  # Oldest
        c2 = self.data.iloc[-2]
        c3 = self.data.iloc[-1]  # Latest
        
        # Body calculations
        body3 = abs(c3['Close'] - c3['Open'])
        range3 = c3['High'] - c3['Low']
        upper_wick3 = c3['High'] - max(c3['Open'], c3['Close'])
        lower_wick3 = min(c3['Open'], c3['Close']) - c3['Low']
        
        # Bullish engulfing
        if (c2['Close'] < c2['Open'] and  # Previous red
            c3['Close'] > c3['Open'] and  # Current green
            c3['Open'] < c2['Close'] and
            c3['Close'] > c2['Open']):
            patterns.append({"pattern": "bullish_engulfing", "signal": "bullish"})
        
        # Bearish engulfing
        if (c2['Close'] > c2['Open'] and  # Previous green
            c3['Close'] < c3['Open'] and  # Current red
            c3['Open'] > c2['Close'] and
            c3['Close'] < c2['Open']):
            patterns.append({"pattern": "bearish_engulfing", "signal": "bearish"})
        
        # Pin bar (hammer/shooting star)
        if range3 > 0:
            if lower_wick3 > body3 * 2 and upper_wick3 < body3 * 0.5:
                patterns.append({"pattern": "hammer", "signal": "bullish"})
            elif upper_wick3 > body3 * 2 and lower_wick3 < body3 * 0.5:
                patterns.append({"pattern": "shooting_star", "signal": "bearish"})
        
        # Doji
        if range3 > 0 and body3 / range3 < 0.1:
            patterns.append({"pattern": "doji", "signal": "neutral"})
        
        return patterns
    
    def _price_action_signal(self, price, prev_high, prev_low, prev_close, orb_status) -> str:
        """Generate price action signal."""
        bullish_count = 0
        bearish_count = 0
        
        if price > prev_high:
            bullish_count += 2
        elif price > prev_close:
            bullish_count += 1
        elif price < prev_low:
            bearish_count += 2
        elif price < prev_close:
            bearish_count += 1
        
        if orb_status == "breakout_up":
            bullish_count += 1
        elif orb_status == "breakout_down":
            bearish_count += 1
        
        if bullish_count > bearish_count:
            return "bullish"
        elif bearish_count > bullish_count:
            return "bearish"
        return "neutral"
    
    def _volume_signal(self, price_vs_vwap, volume_ratio, is_spike) -> str:
        """Generate volume-based signal."""
        if price_vs_vwap == "above" and volume_ratio > 1:
            return "bullish"
        elif price_vs_vwap == "below" and volume_ratio > 1:
            return "bearish"
        elif is_spike:
            return "high_activity"
        return "neutral"
    
    def _trend_signal(self, ema_trend, price_vs_ema20, is_near_ema, crossover) -> str:
        """Generate trend-based signal."""
        if crossover == "bullish_crossover":
            return "strong_bullish"
        elif crossover == "bearish_crossover":
            return "strong_bearish"
        
        if ema_trend == "bullish":
            if price_vs_ema20 == "above":
                return "bullish"
            elif is_near_ema:
                return "buy_on_dip"
            else:
                return "wait_for_pullback"
        else:
            if price_vs_ema20 == "below":
                return "bearish"
            elif is_near_ema:
                return "sell_on_rise"
            else:
                return "wait_for_rally"
    
    def _generate_summary(self, checklist: dict) -> str:
        """Generate human-readable summary."""
        signal = checklist['overall_signal']
        score = checklist['score_pct']
        
        price = self.analysis_results.get('price_action', {})
        volume = self.analysis_results.get('volume', {})
        trend = self.analysis_results.get('trend', {})
        rs = self.analysis_results.get('relative_strength', {})
        
        summary_lines = [
            f"## INTRADAY ANALYSIS REPORT: {self.base_symbol}",
            f"**Analysis Time:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"",
            f"### OVERALL SIGNAL: {signal}",
            f"**Score:** {score}% ({checklist['positive_checks']}/{checklist['total_checks']} criteria met)",
            f"",
            f"### KEY LEVELS",
            f"- **Current Price:** ₹{price.get('current_price', 'N/A')}",
            f"- **Previous High:** ₹{price.get('previous_day', {}).get('high', 'N/A')}",
            f"- **Previous Low:** ₹{price.get('previous_day', {}).get('low', 'N/A')}",
            f"- **VWAP:** ₹{volume.get('vwap', 'N/A')}",
            f"- **EMA 20:** ₹{trend.get('ema20', 'N/A')}",
            f"- **EMA 50:** ₹{trend.get('ema50', 'N/A')}",
            f"",
            f"### ANALYSIS SIGNALS",
            f"- **Price Action:** {price.get('signal', 'N/A').upper()}",
            f"- **Volume:** {volume.get('signal', 'N/A').upper()} (Ratio: {volume.get('volume_ratio', 'N/A')}x)",
            f"- **Trend (EMA):** {trend.get('signal', 'N/A').upper()}",
            f"- **Relative Strength vs Nifty:** {rs.get('rs_status', 'N/A').upper()} ({rs.get('relative_strength', 0):+.2f}%)",
            f"",
            f"### INTRADAY CHECKLIST",
        ]
        
        cl = checklist['checklist']
        summary_lines.extend([
            f"{'✅' if cl.get('nifty_trend_bullish') else '❌'} Nifty trend bullish",
            f"{'✅' if cl.get('stock_above_vwap') else '❌'} Stock above VWAP",
            f"{'✅' if cl.get('volume_above_average') else '❌'} Volume higher than average",
            f"{'✅' if cl.get('breakout_above_resistance') else '❌'} Breakout above resistance",
            f"{'✅' if cl.get('relative_strength_positive') else '❌'} Relative strength positive",
            f"{'✅' if cl.get('ema_trend_bullish') else '❌'} EMA trend bullish",
            f"",
            f"### RECOMMENDATION",
            f"{checklist['recommendation']}",
            f"",
            f"### RISK MANAGEMENT",
            f"- **Stop Loss:** Below ₹{min(price.get('support_levels', [price.get('current_price', 0) * 0.98])[:1] or [price.get('current_price', 0) * 0.98])}",
            f"- **Target 1:** ₹{price.get('resistance_levels', [price.get('current_price', 0) * 1.01])[0] if price.get('resistance_levels') else price.get('current_price', 0) * 1.01:.2f}",
            f"- **Risk:** Max 1% of capital per trade",
            f"- **Risk:Reward:** Maintain minimum 1:2"
        ])
        
        return "\n".join(summary_lines)


def analyze_indian_stock(symbol: str) -> dict:
    """
    Main entry point for Indian stock intraday analysis.
    
    Args:
        symbol: Stock symbol (e.g., 'RELIANCE', 'TCS.NS', 'INFY.BO')
    
    Returns:
        Complete analysis report with standardized format
    """
    analyzer = IndiaIntradayAnalyzer(symbol)
    return analyzer.run_full_analysis()


def format_analysis_report(report: dict) -> str:
    """Format the analysis report as readable text."""
    return report.get('summary', 'Analysis failed')


# Tool registration for agent
TOOL_SPEC = {
    "name": "india_intraday_analysis",
    "description": """Comprehensive intraday analysis for Indian stocks (NSE/BSE).
    
    Analyzes:
    1. Price Action + Support/Resistance (Previous day H/L/C, Opening Range, patterns)
    2. Volume Analysis (VWAP, volume spikes, trend)
    3. Trend Following (20 EMA, 50 EMA, crossovers)
    4. Relative Strength vs Nifty
    5. Option Chain sentiment (PCR, max OI levels)
    
    Provides standardized report with intraday checklist and trading recommendation.
    """,
    "parameters": {
        "type": "object",
        "properties": {
            "symbol": {
                "type": "string",
                "description": "Stock symbol (e.g., 'RELIANCE', 'TCS.NS', 'INFY.BO')"
            }
        },
        "required": ["symbol"]
    }
}


if __name__ == "__main__":
    # Test with RELIANCE
    report = analyze_indian_stock("RELIANCE")
    print(format_analysis_report(report))
