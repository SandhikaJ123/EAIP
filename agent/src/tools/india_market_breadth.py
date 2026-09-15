"""
India Market Breadth Analysis Module

Market breadth indicators measure the overall health of the market.
They show whether the market move is broad-based or driven by few stocks.

Key Indicators:
- Advance/Decline Ratio
- Advance/Decline Line
- % Stocks Above 200 DMA
- % Stocks Above 50 DMA
- New Highs vs New Lows
- McClellan Oscillator (simplified)

Why Important:
- Rising market with poor breadth = Rally on weak foundation
- Falling market with strong breadth = Oversold, bounce likely
- Breadth divergence = Potential reversal signal
"""

import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import List, Dict
import concurrent.futures


class MarketBreadthAnalyzer:
    """
    Comprehensive market breadth analysis for Indian markets.
    """
    
    # NIFTY 50 constituents
    NIFTY50_STOCKS = [
        "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
        "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
        "LT.NS", "AXISBANK.NS", "ASIANPAINT.NS", "MARUTI.NS", "TITAN.NS",
        "BAJFINANCE.NS", "DMART.NS", "SUNPHARMA.NS", "ULTRACEMCO.NS", "NESTLEIND.NS",
        "WIPRO.NS", "HCLTECH.NS", "POWERGRID.NS", "NTPC.NS", "M&M.NS",
        "TATAMOTORS.NS", "TATASTEEL.NS", "ADANIENT.NS", "ADANIPORTS.NS", "ONGC.NS",
        "JSWSTEEL.NS", "TECHM.NS", "CIPLA.NS", "DRREDDY.NS", "HINDALCO.NS",
        "COALINDIA.NS", "GRASIM.NS", "BAJAJFINSV.NS", "BPCL.NS", "EICHERMOT.NS",
        "INDUSINDBK.NS", "DIVISLAB.NS", "BRITANNIA.NS", "HEROMOTOCO.NS", "APOLLOHOSP.NS",
        "SBILIFE.NS", "HDFCLIFE.NS", "TATACONSUM.NS", "LTIM.NS", "BAJAJ-AUTO.NS"
    ]
    
    # NIFTY 200 - broader market
    NIFTY200_SAMPLE = NIFTY50_STOCKS + [
        "BANDHANBNK.NS", "BANKBARODA.NS", "CANBK.NS", "FEDERALBNK.NS", "IDFCFIRSTB.NS",
        "PNB.NS", "RBLBANK.NS", "BIOCON.NS", "LUPIN.NS", "AUROPHARMA.NS",
        "ZYDUSLIFE.NS", "TORNTPHARM.NS", "ALKEM.NS", "GLENMARK.NS", "LAURUSLABS.NS",
        "GODREJCP.NS", "COLPAL.NS", "DABUR.NS", "MARICO.NS", "PIDILITIND.NS",
        "AMBUJACEM.NS", "ACC.NS", "SHREECEM.NS", "RAMCOCEM.NS", "JKCEMENT.NS",
        "HAVELLS.NS", "VOLTAS.NS", "BLUESTARCO.NS", "CROMPTON.NS", "KAJARIACER.NS",
        "TRENT.NS", "PAGEIND.NS", "AFFLE.NS", "ZOMATO.NS", "PAYTM.NS",
        "NYKAA.NS", "POLICYBZR.NS", "DELHIVERY.NS", "CAMS.NS", "IRCTC.NS",
        "INDIANB.NS", "IOC.NS", "GAIL.NS", "PETRONET.NS", "CONCOR.NS",
        "SAIL.NS", "NMDC.NS", "VEDL.NS", "JINDALSTEL.NS", "NATIONALUM.NS"
    ]
    
    def __init__(self, universe: str = "NIFTY50"):
        """
        Initialize market breadth analyzer.
        
        Args:
            universe: Stock universe - NIFTY50 or NIFTY200
        """
        self.universe = universe
        self.stocks = self.NIFTY50_STOCKS if universe == "NIFTY50" else self.NIFTY200_SAMPLE
        self.stock_data = {}
        self.breadth_data = None
        
    def _fetch_stock_data(self, symbol: str, period: str = "1y") -> dict:
        """Fetch data for a single stock."""
        try:
            ticker = yf.Ticker(symbol)
            hist = ticker.history(period=period)
            
            if hist.empty:
                return None
            
            # Calculate moving averages
            hist['SMA_50'] = hist['Close'].rolling(50).mean()
            hist['SMA_200'] = hist['Close'].rolling(200).mean()
            
            # Latest values
            current = hist.iloc[-1]
            prev = hist.iloc[-2] if len(hist) > 1 else hist.iloc[-1]
            
            # 52-week high/low
            high_52w = hist['High'].tail(252).max() if len(hist) >= 252 else hist['High'].max()
            low_52w = hist['Low'].tail(252).min() if len(hist) >= 252 else hist['Low'].min()
            
            return {
                'symbol': symbol,
                'close': current['Close'],
                'prev_close': prev['Close'],
                'change_pct': (current['Close'] / prev['Close'] - 1) * 100,
                'above_50dma': current['Close'] > current['SMA_50'] if not pd.isna(current['SMA_50']) else None,
                'above_200dma': current['Close'] > current['SMA_200'] if not pd.isna(current['SMA_200']) else None,
                'sma_50': current['SMA_50'],
                'sma_200': current['SMA_200'],
                'high_52w': high_52w,
                'low_52w': low_52w,
                'near_52w_high': current['Close'] >= high_52w * 0.95,
                'near_52w_low': current['Close'] <= low_52w * 1.05,
                'new_high': current['Close'] >= high_52w,
                'new_low': current['Close'] <= low_52w
            }
        except Exception:
            return None
    
    def fetch_all_stocks(self) -> bool:
        """
        Fetch data for all stocks in parallel.
        
        Returns:
            True if data fetched successfully
        """
        self.stock_data = {}
        
        # Use ThreadPoolExecutor for parallel fetching
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            future_to_symbol = {
                executor.submit(self._fetch_stock_data, symbol): symbol 
                for symbol in self.stocks
            }
            
            for future in concurrent.futures.as_completed(future_to_symbol):
                symbol = future_to_symbol[future]
                try:
                    data = future.result()
                    if data:
                        self.stock_data[symbol] = data
                except Exception:
                    continue
        
        return len(self.stock_data) > 0
    
    def calculate_advance_decline(self) -> dict:
        """
        Calculate Advance/Decline statistics.
        
        Returns:
            A/D analysis with ratio and interpretation
        """
        if not self.stock_data:
            self.fetch_all_stocks()
        
        if not self.stock_data:
            return {"error": "No stock data available"}
        
        advances = 0
        declines = 0
        unchanged = 0
        
        for symbol, data in self.stock_data.items():
            change = data.get('change_pct', 0)
            if change > 0.1:
                advances += 1
            elif change < -0.1:
                declines += 1
            else:
                unchanged += 1
        
        total = advances + declines + unchanged
        
        # A/D Ratio
        ad_ratio = advances / declines if declines > 0 else float('inf')
        
        # Interpretation
        if ad_ratio > 3:
            signal = "EXTREME_BULLISH"
            interpretation = "Broad-based rally. Very strong market breadth."
        elif ad_ratio > 2:
            signal = "BULLISH"
            interpretation = "Healthy breadth. Rally is broad-based."
        elif ad_ratio > 1:
            signal = "MILD_BULLISH"
            interpretation = "More stocks advancing. Positive breadth."
        elif ad_ratio > 0.5:
            signal = "MILD_BEARISH" 
            interpretation = "More stocks declining. Weak breadth."
        elif ad_ratio > 0.33:
            signal = "BEARISH"
            interpretation = "Broad-based decline. Weak market."
        else:
            signal = "EXTREME_BEARISH"
            interpretation = "Severe selling across the board."
        
        return {
            "universe": self.universe,
            "total_stocks": total,
            "advances": advances,
            "declines": declines,
            "unchanged": unchanged,
            "ad_ratio": round(ad_ratio, 2),
            "advances_pct": round(advances / total * 100, 1),
            "declines_pct": round(declines / total * 100, 1),
            "signal": signal,
            "interpretation": interpretation
        }
    
    def calculate_dma_breadth(self) -> dict:
        """
        Calculate percentage of stocks above 50 DMA and 200 DMA.
        
        Returns:
            DMA breadth analysis
        """
        if not self.stock_data:
            self.fetch_all_stocks()
        
        if not self.stock_data:
            return {"error": "No stock data available"}
        
        above_50dma = 0
        above_200dma = 0
        total_50dma = 0
        total_200dma = 0
        
        for symbol, data in self.stock_data.items():
            if data.get('above_50dma') is not None:
                total_50dma += 1
                if data['above_50dma']:
                    above_50dma += 1
            
            if data.get('above_200dma') is not None:
                total_200dma += 1
                if data['above_200dma']:
                    above_200dma += 1
        
        pct_above_50 = (above_50dma / total_50dma * 100) if total_50dma > 0 else 0
        pct_above_200 = (above_200dma / total_200dma * 100) if total_200dma > 0 else 0
        
        # Interpretation
        # 50 DMA - Short-term trend
        if pct_above_50 > 80:
            st_signal = "OVERBOUGHT"
            st_note = "Most stocks extended. Short-term pullback possible."
        elif pct_above_50 > 60:
            st_signal = "BULLISH"
            st_note = "Healthy short-term trend."
        elif pct_above_50 > 40:
            st_signal = "NEUTRAL"
            st_note = "Mixed short-term sentiment."
        elif pct_above_50 > 20:
            st_signal = "BEARISH"
            st_note = "Short-term weakness."
        else:
            st_signal = "OVERSOLD"
            st_note = "Extreme short-term oversold. Bounce likely."
        
        # 200 DMA - Long-term trend
        if pct_above_200 > 70:
            lt_signal = "STRONG_UPTREND"
            lt_note = "Long-term bull market. Stay invested."
        elif pct_above_200 > 50:
            lt_signal = "UPTREND"
            lt_note = "Majority in uptrend. Favorable for longs."
        elif pct_above_200 > 30:
            lt_signal = "DOWNTREND"
            lt_note = "Majority below 200 DMA. Caution warranted."
        else:
            lt_signal = "BEAR_MARKET"
            lt_note = "Severe long-term damage. Focus on preservation."
        
        return {
            "universe": self.universe,
            "short_term_50dma": {
                "pct_above": round(pct_above_50, 1),
                "stocks_above": above_50dma,
                "total_analyzed": total_50dma,
                "signal": st_signal,
                "note": st_note
            },
            "long_term_200dma": {
                "pct_above": round(pct_above_200, 1),
                "stocks_above": above_200dma,
                "total_analyzed": total_200dma,
                "signal": lt_signal,
                "note": lt_note
            }
        }
    
    def calculate_highs_lows(self) -> dict:
        """
        Calculate new 52-week highs and lows.
        
        Returns:
            Highs/Lows analysis
        """
        if not self.stock_data:
            self.fetch_all_stocks()
        
        if not self.stock_data:
            return {"error": "No stock data available"}
        
        new_highs = []
        new_lows = []
        near_highs = []
        near_lows = []
        
        for symbol, data in self.stock_data.items():
            if data.get('new_high'):
                new_highs.append(symbol.replace('.NS', ''))
            elif data.get('near_52w_high'):
                near_highs.append(symbol.replace('.NS', ''))
            
            if data.get('new_low'):
                new_lows.append(symbol.replace('.NS', ''))
            elif data.get('near_52w_low'):
                near_lows.append(symbol.replace('.NS', ''))
        
        total = len(self.stock_data)
        hl_ratio = len(new_highs) / len(new_lows) if len(new_lows) > 0 else float('inf')
        
        # Interpretation
        if len(new_highs) > len(new_lows) * 3:
            signal = "STRONG_BULLISH"
            interpretation = "Many stocks at new highs. Strong bull market."
        elif len(new_highs) > len(new_lows):
            signal = "BULLISH"
            interpretation = "More new highs than lows. Positive momentum."
        elif len(new_lows) > len(new_highs) * 3:
            signal = "STRONG_BEARISH"
            interpretation = "Many stocks at new lows. Bear market conditions."
        elif len(new_lows) > len(new_highs):
            signal = "BEARISH"
            interpretation = "More new lows than highs. Negative momentum."
        else:
            signal = "NEUTRAL"
            interpretation = "Balanced new highs and lows."
        
        return {
            "universe": self.universe,
            "total_stocks": total,
            "new_52w_highs": len(new_highs),
            "new_52w_lows": len(new_lows),
            "near_52w_highs": len(near_highs),
            "near_52w_lows": len(near_lows),
            "hl_ratio": round(hl_ratio, 2),
            "signal": signal,
            "interpretation": interpretation,
            "stocks_at_high": new_highs[:10],
            "stocks_at_low": new_lows[:10],
            "stocks_near_high": near_highs[:10],
            "stocks_near_low": near_lows[:10]
        }
    
    def calculate_sector_breadth(self) -> dict:
        """
        Calculate breadth by sector.
        
        Returns:
            Sector-wise breadth analysis
        """
        if not self.stock_data:
            self.fetch_all_stocks()
        
        # Simplified sector mapping
        sectors = {
            "Banking": ["HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK", "INDUSINDBK"],
            "IT": ["TCS", "INFY", "WIPRO", "HCLTECH", "TECHM", "LTIM"],
            "Energy": ["RELIANCE", "ONGC", "BPCL", "IOC", "GAIL", "NTPC", "POWERGRID"],
            "Auto": ["MARUTI", "TATAMOTORS", "M&M", "BAJAJ-AUTO", "HEROMOTOCO", "EICHERMOT"],
            "Pharma": ["SUNPHARMA", "CIPLA", "DRREDDY", "DIVISLAB", "APOLLOHOSP"],
            "FMCG": ["HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "TATACONSUM"],
            "Metals": ["TATASTEEL", "JSWSTEEL", "HINDALCO", "COALINDIA", "VEDL"],
            "Financial": ["BAJFINANCE", "BAJAJFINSV", "SBILIFE", "HDFCLIFE"]
        }
        
        sector_breadth = {}
        
        for sector, stocks in sectors.items():
            advances = 0
            declines = 0
            
            for stock in stocks:
                symbol = f"{stock}.NS"
                if symbol in self.stock_data:
                    change = self.stock_data[symbol].get('change_pct', 0)
                    if change > 0:
                        advances += 1
                    elif change < 0:
                        declines += 1
            
            total = advances + declines
            if total > 0:
                ad_pct = (advances - declines) / total * 100
                sector_breadth[sector] = {
                    "advances": advances,
                    "declines": declines,
                    "breadth_pct": round(ad_pct, 1),
                    "status": "BULLISH" if ad_pct > 30 else "BEARISH" if ad_pct < -30 else "NEUTRAL"
                }
        
        # Find strongest and weakest sectors
        sorted_sectors = sorted(sector_breadth.items(), key=lambda x: x[1]['breadth_pct'], reverse=True)
        
        return {
            "universe": self.universe,
            "sector_wise_breadth": sector_breadth,
            "strongest_sectors": [s[0] for s in sorted_sectors[:3]],
            "weakest_sectors": [s[0] for s in sorted_sectors[-3:]],
            "rotation_hint": f"Money flowing into {sorted_sectors[0][0]}, out of {sorted_sectors[-1][0]}" if sorted_sectors else "N/A"
        }
    
    def get_comprehensive_report(self) -> dict:
        """
        Generate comprehensive market breadth report.
        
        Returns:
            Complete breadth analysis
        """
        # Fetch data first
        self.fetch_all_stocks()
        
        ad = self.calculate_advance_decline()
        dma = self.calculate_dma_breadth()
        hl = self.calculate_highs_lows()
        sector = self.calculate_sector_breadth()
        
        # Overall market health score (0-100)
        scores = []
        
        # A/D ratio contribution
        ad_ratio = ad.get('ad_ratio', 1)
        if ad_ratio > 2:
            scores.append(90)
        elif ad_ratio > 1:
            scores.append(60 + ad_ratio * 15)
        else:
            scores.append(max(10, ad_ratio * 50))
        
        # 200 DMA contribution
        pct_200 = dma.get('long_term_200dma', {}).get('pct_above', 50)
        scores.append(pct_200)
        
        # 50 DMA contribution  
        pct_50 = dma.get('short_term_50dma', {}).get('pct_above', 50)
        scores.append(pct_50)
        
        # Highs/Lows contribution
        hl_ratio = hl.get('hl_ratio', 1)
        if hl_ratio > 3:
            scores.append(90)
        elif hl_ratio > 1:
            scores.append(50 + hl_ratio * 10)
        elif hl_ratio > 0:
            scores.append(max(10, hl_ratio * 50))
        else:
            scores.append(10)
        
        health_score = np.mean(scores)
        
        # Verdict
        if health_score > 75:
            verdict = "VERY_HEALTHY"
            recommendation = "Strong breadth. Stay long. Buy dips."
        elif health_score > 60:
            verdict = "HEALTHY"
            recommendation = "Good breadth. Maintain positions."
        elif health_score > 40:
            verdict = "NEUTRAL"
            recommendation = "Mixed breadth. Be selective."
        elif health_score > 25:
            verdict = "WEAK"
            recommendation = "Poor breadth. Reduce exposure."
        else:
            verdict = "CRITICAL"
            recommendation = "Very weak breadth. Defensive mode."
        
        return {
            "report_title": f"MARKET BREADTH REPORT - {self.universe}",
            "generated_at": datetime.now().isoformat(),
            "stocks_analyzed": len(self.stock_data),
            "advance_decline": ad,
            "dma_breadth": dma,
            "highs_lows": hl,
            "sector_breadth": sector,
            "health_score": round(health_score, 1),
            "verdict": verdict,
            "recommendation": recommendation,
            "summary": self._generate_summary(ad, dma, hl, health_score, verdict, recommendation)
        }
    
    def _generate_summary(self, ad, dma, hl, score, verdict, recommendation) -> str:
        """Generate human-readable summary."""
        
        return f"""
# MARKET BREADTH REPORT - {self.universe}
**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}

---

## MARKET HEALTH SCORE: {score:.0f}/100 - {verdict.replace('_', ' ')}
**Recommendation:** {recommendation}

---

## ADVANCE/DECLINE ANALYSIS
- **Advances:** {ad.get('advances', 0)} ({ad.get('advances_pct', 0)}%)
- **Declines:** {ad.get('declines', 0)} ({ad.get('declines_pct', 0)}%)
- **A/D Ratio:** {ad.get('ad_ratio', 0)}
- **Signal:** {ad.get('signal', 'N/A')}

## MOVING AVERAGE BREADTH

### Short-term (50 DMA)
- **Stocks Above:** {dma.get('short_term_50dma', {}).get('pct_above', 0)}%
- **Signal:** {dma.get('short_term_50dma', {}).get('signal', 'N/A')}
- {dma.get('short_term_50dma', {}).get('note', '')}

### Long-term (200 DMA)
- **Stocks Above:** {dma.get('long_term_200dma', {}).get('pct_above', 0)}%
- **Signal:** {dma.get('long_term_200dma', {}).get('signal', 'N/A')}
- {dma.get('long_term_200dma', {}).get('note', '')}

## 52-WEEK HIGHS/LOWS
- **New Highs:** {hl.get('new_52w_highs', 0)}
- **New Lows:** {hl.get('new_52w_lows', 0)}
- **H/L Ratio:** {hl.get('hl_ratio', 0)}

---

## KEY TAKEAWAYS

{'✅ **BULLISH**: Broad participation in rally. Safe to be long.' if score > 60 else ''}
{'⚠️ **CAUTIOUS**: Mixed signals. Be selective with positions.' if 40 <= score <= 60 else ''}
{'🔴 **BEARISH**: Weak breadth. Consider reducing exposure.' if score < 40 else ''}

**Divergence Check:**
- If NIFTY is rising but breadth is falling → Rally may be topping
- If NIFTY is falling but breadth is stable → Selling may be ending

**NOTE:** Market breadth is a secondary indicator. Use with price action and institutional flows.
"""


# Standalone functions for API
def get_market_breadth(universe: str = "NIFTY50") -> dict:
    """Get comprehensive market breadth report."""
    analyzer = MarketBreadthAnalyzer(universe)
    return analyzer.get_comprehensive_report()


def get_advance_decline() -> dict:
    """Get advance/decline analysis."""
    analyzer = MarketBreadthAnalyzer()
    analyzer.fetch_all_stocks()
    return analyzer.calculate_advance_decline()


def get_dma_breadth() -> dict:
    """Get DMA breadth analysis."""
    analyzer = MarketBreadthAnalyzer()
    analyzer.fetch_all_stocks()
    return analyzer.calculate_dma_breadth()
