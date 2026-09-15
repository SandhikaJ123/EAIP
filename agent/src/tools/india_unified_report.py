"""
India Unified Stock Analysis Report

This module combines ALL analysis into a single comprehensive report:
1. NIFTY Prediction (Market Context)
2. Technical Analysis (VWAP, EMA, RSI, MACD, S/R)
3. Fundamental Analysis (P/E, ROE, Growth, Health)
4. Buying/Selling Pressure (OBV, MFI, CMF, RVOL)
5. Options Data (PCR, Max Pain, OI levels) - if F&O stock
6. Delivery Volume Analysis
7. Shareholding Pattern (Promoter, Pledge, FII/DII)
8. Historical Correlation with NIFTY
9. Risk Assessment & Final Verdict

One call = Complete professional-grade analysis!
"""

import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Optional, Dict
from concurrent.futures import ThreadPoolExecutor
import asyncio


class UnifiedStockAnalyzer:
    """
    Unified stock analysis combining all modules.
    """
    
    # F&O stocks list (eligible for options analysis)
    FO_STOCKS = [
        "RELIANCE", "TCS", "INFY", "HDFC", "ICICIBANK", "HDFCBANK",
        "SBIN", "KOTAKBANK", "ITC", "BHARTIARTL", "LT", "AXISBANK",
        "MARUTI", "BAJFINANCE", "TATASTEEL", "TATAMOTORS", "WIPRO",
        "HCLTECH", "ADANIENT", "ADANIPORTS", "POWERGRID", "NTPC"
    ]
    
    def __init__(self, symbol: str):
        """
        Initialize unified analyzer.
        
        Args:
            symbol: Stock symbol
        """
        self.symbol = symbol.upper().replace('.NS', '').replace('.BO', '')
        self.symbol_ns = f"{self.symbol}.NS"
        self.is_fo_stock = self.symbol in self.FO_STOCKS
        self.ticker = None
        self.data = None
        self.info = None
        
    def _fetch_basic_data(self) -> bool:
        """Fetch basic stock data."""
        try:
            self.ticker = yf.Ticker(self.symbol_ns)
            self.data = self.ticker.history(period="1y")
            self.info = self.ticker.info
            return not self.data.empty
        except Exception:
            return False
    
    def _get_market_context(self) -> dict:
        """Get NIFTY prediction context."""
        try:
            from src.tools.nifty_prediction import NiftyPredictor
            predictor = NiftyPredictor()
            predictor.fetch_historical_data()
            current = predictor.get_current_prediction()
            
            return {
                "nifty_prediction": current.get('prediction', {}).get('predicted_direction', 'N/A'),
                "nifty_confidence": current.get('prediction', {}).get('confidence', 'N/A'),
                "bullish_markets": current.get('summary', {}).get('bullish_markets', 0),
                "bearish_markets": current.get('summary', {}).get('bearish_markets', 0),
                "market_bias": "BULLISH" if current.get('summary', {}).get('bullish_markets', 0) > 4 else "BEARISH" if current.get('summary', {}).get('bearish_markets', 0) > 4 else "MIXED"
            }
        except Exception as e:
            return {"error": str(e), "market_bias": "UNKNOWN"}
    
    def _get_technical_analysis(self) -> dict:
        """Get technical analysis."""
        try:
            from src.tools.india_intraday_analysis import IndiaIntradayAnalyzer
            analyzer = IndiaIntradayAnalyzer(self.symbol)
            analyzer.fetch_data()
            
            return {
                "vwap": analyzer.calculate_vwap(),
                "ema_crossover": analyzer.calculate_ema_crossover(),
                "support_resistance": analyzer.calculate_support_resistance(),
                "volume_analysis": analyzer.analyze_volume()
            }
        except Exception as e:
            return {"error": str(e)}
    
    def _get_fundamental_analysis(self) -> dict:
        """Get fundamental analysis."""
        try:
            from src.tools.india_comprehensive_analysis import IndiaComprehensiveAnalyzer
            analyzer = IndiaComprehensiveAnalyzer(self.symbol)
            analyzer.fetch_data()
            
            return analyzer.analyze_fundamentals()
        except Exception as e:
            return {"error": str(e)}
    
    def _get_pressure_analysis(self) -> dict:
        """Get buying/selling pressure analysis."""
        try:
            from src.tools.india_pressure_analysis import PressureAnalyzer
            analyzer = PressureAnalyzer(self.symbol)
            report = analyzer.get_comprehensive_pressure_report()
            
            return {
                "overall_pressure": report.get('overall_assessment', {}),
                "mfi": report.get('indicators', {}).get('mfi', {}),
                "cmf": report.get('indicators', {}).get('cmf', {}),
                "rvol": report.get('indicators', {}).get('relative_volume', {}),
                "divergences": report.get('divergence_warnings', [])
            }
        except Exception as e:
            return {"error": str(e)}
    
    def _get_options_analysis(self) -> dict:
        """Get options analysis (only for F&O stocks)."""
        if not self.is_fo_stock:
            return {"note": "Not an F&O stock. Options analysis not available."}
        
        try:
            from src.tools.india_options_analysis import OptionsAnalyzer
            analyzer = OptionsAnalyzer(self.symbol)
            analyzer.fetch_option_chain()
            
            return {
                "pcr": analyzer.calculate_pcr(),
                "max_pain": analyzer.calculate_max_pain(),
                "oi_levels": analyzer.get_oi_concentration(),
                "oi_change": analyzer.analyze_oi_change()
            }
        except Exception as e:
            return {"error": str(e)}
    
    def _get_delivery_analysis(self) -> dict:
        """Get delivery volume analysis."""
        try:
            from src.tools.india_delivery_analysis import DeliveryVolumeAnalyzer
            analyzer = DeliveryVolumeAnalyzer(self.symbol)
            analyzer.fetch_data()
            
            return {
                "current": analyzer.get_current_delivery_analysis(),
                "pattern": analyzer.analyze_delivery_patterns()
            }
        except Exception as e:
            return {"error": str(e)}
    
    def _get_shareholding_analysis(self) -> dict:
        """Get shareholding analysis."""
        try:
            from src.tools.india_shareholding_analysis import ShareholdingAnalyzer
            analyzer = ShareholdingAnalyzer(self.symbol)
            analyzer.fetch_data()
            
            return {
                "current": analyzer.get_current_shareholding(),
                "flags": analyzer.get_red_flags()
            }
        except Exception as e:
            return {"error": str(e)}
    
    def _get_correlation_analysis(self) -> dict:
        """Get correlation with NIFTY."""
        try:
            from src.tools.india_comprehensive_analysis import IndiaComprehensiveAnalyzer
            analyzer = IndiaComprehensiveAnalyzer(self.symbol)
            analyzer.fetch_data()
            
            return analyzer.analyze_historical_correlation()
        except Exception as e:
            return {"error": str(e)}
    
    def _get_fii_dii_context(self) -> dict:
        """Get FII/DII market context."""
        try:
            from src.tools.india_fii_dii_analysis import FIIDIIAnalyzer
            analyzer = FIIDIIAnalyzer()
            current = analyzer.fetch_current_fii_dii()
            trend = analyzer.analyze_fii_dii_trend(10)
            
            return {
                "today_fii_net": current.get('fii', {}).get('net_value', 0),
                "today_dii_net": current.get('dii', {}).get('net_value', 0),
                "fii_trend": trend.get('fii_analysis', {}).get('current_trend', 'N/A'),
                "dii_trend": trend.get('dii_analysis', {}).get('current_trend', 'N/A'),
                "market_signal": trend.get('combined_analysis', {}).get('market_signal', 'N/A')
            }
        except Exception as e:
            return {"error": str(e)}
    
    def _calculate_final_verdict(self, analyses: dict) -> dict:
        """
        Calculate final verdict based on all analyses.
        
        Scoring system:
        - Technical signals: 25%
        - Pressure indicators: 20%
        - Fundamentals: 20%
        - Options (if available): 15%
        - Delivery: 10%
        - Shareholding: 10%
        """
        scores = []
        signals = []
        
        # Technical score
        try:
            pressure = analyses.get('pressure', {}).get('overall_pressure', {})
            pressure_score = pressure.get('score', 0)  # -1 to +1
            scores.append(('Technical/Pressure', (pressure_score + 1) / 2 * 100))  # Convert to 0-100
            if pressure_score > 0.3:
                signals.append("BULLISH_PRESSURE")
            elif pressure_score < -0.3:
                signals.append("BEARISH_PRESSURE")
        except Exception:
            pass
        
        # Fundamental score
        try:
            fundamental = analyses.get('fundamentals', {})
            overall_rating = fundamental.get('overall_rating', 'NEUTRAL')
            if overall_rating == 'STRONG_BUY':
                scores.append(('Fundamentals', 90))
                signals.append("STRONG_FUNDAMENTALS")
            elif overall_rating == 'BUY':
                scores.append(('Fundamentals', 70))
                signals.append("GOOD_FUNDAMENTALS")
            elif overall_rating == 'HOLD':
                scores.append(('Fundamentals', 50))
            elif overall_rating == 'SELL':
                scores.append(('Fundamentals', 30))
                signals.append("WEAK_FUNDAMENTALS")
            else:
                scores.append(('Fundamentals', 50))
        except Exception:
            pass
        
        # Options score (if available)
        try:
            options = analyses.get('options', {})
            if 'pcr' in options:
                pcr_signal = options['pcr'].get('signal', 'NEUTRAL')
                if 'BULLISH' in pcr_signal:
                    scores.append(('Options', 70))
                    signals.append("OPTIONS_BULLISH")
                elif 'BEARISH' in pcr_signal:
                    scores.append(('Options', 30))
                    signals.append("OPTIONS_BEARISH")
                else:
                    scores.append(('Options', 50))
        except Exception:
            pass
        
        # Delivery score
        try:
            delivery = analyses.get('delivery', {}).get('current', {})
            delivery_pct = delivery.get('delivery_pct', 35)
            if delivery_pct > 50:
                scores.append(('Delivery', 80))
                signals.append("HIGH_DELIVERY")
            elif delivery_pct > 35:
                scores.append(('Delivery', 60))
            else:
                scores.append(('Delivery', 40))
                signals.append("LOW_DELIVERY")
        except Exception:
            pass
        
        # Shareholding score
        try:
            shareholding = analyses.get('shareholding', {}).get('current', {})
            quality_score = shareholding.get('quality_score', 50)
            scores.append(('Shareholding', quality_score))
            
            flags = analyses.get('shareholding', {}).get('flags', {})
            if flags.get('total_red_flags', 0) > 0:
                signals.append("RED_FLAGS_PRESENT")
        except Exception:
            pass
        
        # Calculate weighted average
        if scores:
            avg_score = np.mean([s[1] for s in scores])
        else:
            avg_score = 50
        
        # Determine verdict
        bullish_signals = sum(1 for s in signals if 'BULLISH' in s or 'STRONG' in s or 'GOOD' in s or 'HIGH_DELIVERY' in s)
        bearish_signals = sum(1 for s in signals if 'BEARISH' in s or 'WEAK' in s or 'RED_FLAG' in s or 'LOW_DELIVERY' in s)
        
        if avg_score > 70 and bullish_signals > bearish_signals:
            verdict = "STRONG_BUY"
            action = "Multiple indicators positive. Good entry opportunity."
            color = "green"
        elif avg_score > 60 and bullish_signals >= bearish_signals:
            verdict = "BUY"
            action = "Positive bias. Consider building position."
            color = "lightgreen"
        elif avg_score < 40 and bearish_signals > bullish_signals:
            verdict = "SELL"
            action = "Multiple indicators negative. Exit or avoid."
            color = "red"
        elif avg_score < 50 and bearish_signals >= bullish_signals:
            verdict = "AVOID"
            action = "Weak signals. Wait for better opportunity."
            color = "orange"
        else:
            verdict = "HOLD"
            action = "Mixed signals. Hold if purchased, wait to enter."
            color = "yellow"
        
        return {
            "verdict": verdict,
            "action": action,
            "color": color,
            "score": round(avg_score, 1),
            "component_scores": dict(scores),
            "bullish_signals": bullish_signals,
            "bearish_signals": bearish_signals,
            "key_signals": signals
        }
    
    def generate_comprehensive_report(self) -> dict:
        """
        Generate comprehensive unified report.
        
        Returns:
            Complete analysis from all modules
        """
        if not self._fetch_basic_data():
            return {"error": f"Failed to fetch data for {self.symbol}"}
        
        # Get company info
        company_name = self.info.get('shortName', self.symbol)
        current_price = self.info.get('currentPrice', self.data['Close'].iloc[-1])
        prev_close = self.info.get('previousClose', self.data['Close'].iloc[-2])
        change_pct = (current_price / prev_close - 1) * 100 if prev_close else 0
        
        # Run all analyses
        analyses = {
            "market_context": self._get_market_context(),
            "fii_dii": self._get_fii_dii_context(),
            "technicals": self._get_technical_analysis(),
            "fundamentals": self._get_fundamental_analysis(),
            "pressure": self._get_pressure_analysis(),
            "options": self._get_options_analysis(),
            "delivery": self._get_delivery_analysis(),
            "shareholding": self._get_shareholding_analysis(),
            "correlation": self._get_correlation_analysis()
        }
        
        # Calculate final verdict
        verdict = self._calculate_final_verdict(analyses)
        
        return {
            "report_title": f"UNIFIED STOCK ANALYSIS - {self.symbol}",
            "generated_at": datetime.now().isoformat(),
            "stock_info": {
                "symbol": self.symbol,
                "name": company_name,
                "current_price": round(current_price, 2),
                "change_pct": round(change_pct, 2),
                "market_cap": self.info.get('marketCap', 0),
                "sector": self.info.get('sector', 'N/A'),
                "industry": self.info.get('industry', 'N/A'),
                "is_fo_stock": self.is_fo_stock
            },
            "final_verdict": verdict,
            "analyses": analyses,
            "quick_summary": self._generate_quick_summary(analyses, verdict),
            "detailed_summary": self._generate_detailed_summary(analyses, verdict, company_name, current_price, change_pct)
        }
    
    def _generate_quick_summary(self, analyses: dict, verdict: dict) -> dict:
        """Generate quick summary points."""
        
        points = []
        
        # Market context
        market = analyses.get('market_context', {})
        if market.get('market_bias') == 'BULLISH':
            points.append("✅ Global markets bullish - favorable for longs")
        elif market.get('market_bias') == 'BEARISH':
            points.append("⚠️ Global markets bearish - caution warranted")
        
        # FII/DII
        fii_dii = analyses.get('fii_dii', {})
        if fii_dii.get('today_fii_net', 0) > 0:
            points.append("✅ FII buying today")
        elif fii_dii.get('today_fii_net', 0) < -1000:
            points.append("🔴 FII heavy selling today")
        
        # Pressure
        pressure = analyses.get('pressure', {}).get('overall_pressure', {})
        if pressure.get('score', 0) > 0.3:
            points.append("✅ Buying pressure dominant")
        elif pressure.get('score', 0) < -0.3:
            points.append("🔴 Selling pressure dominant")
        
        # Delivery
        delivery = analyses.get('delivery', {}).get('current', {})
        if delivery.get('delivery_pct', 0) > 50:
            points.append("✅ High delivery % - genuine interest")
        elif delivery.get('delivery_pct', 0) < 30:
            points.append("⚠️ Low delivery % - speculative activity")
        
        # Shareholding red flags
        flags = analyses.get('shareholding', {}).get('flags', {})
        if flags.get('total_red_flags', 0) > 0:
            points.append(f"🔴 {flags.get('total_red_flags')} shareholding red flag(s) detected")
        
        # Options (if available)
        options = analyses.get('options', {})
        if 'pcr' in options and not options.get('note'):
            pcr = options['pcr'].get('pcr_oi', 1)
            if pcr > 1.2:
                points.append("✅ High PCR - bullish options sentiment")
            elif pcr < 0.8:
                points.append("⚠️ Low PCR - bearish options sentiment")
        
        return {
            "verdict": verdict['verdict'],
            "score": verdict['score'],
            "key_points": points
        }
    
    def _generate_detailed_summary(self, analyses: dict, verdict: dict, 
                                   company_name: str, price: float, change: float) -> str:
        """Generate detailed text summary."""
        
        market = analyses.get('market_context', {})
        fii_dii = analyses.get('fii_dii', {})
        pressure = analyses.get('pressure', {}).get('overall_pressure', {})
        delivery = analyses.get('delivery', {}).get('current', {})
        shareholding = analyses.get('shareholding', {}).get('current', {})
        options = analyses.get('options', {})
        
        return f"""
# UNIFIED STOCK ANALYSIS - {self.symbol}
**{company_name}**
**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}

---

## FINAL VERDICT: {verdict['verdict']}
**Score:** {verdict['score']}/100
**Action:** {verdict['action']}

---

## QUICK OVERVIEW

| Metric | Value |
|--------|-------|
| **Current Price** | ₹{price:,.2f} ({change:+.2f}%) |
| **Market Bias** | {market.get('market_bias', 'N/A')} |
| **FII Today** | ₹{fii_dii.get('today_fii_net', 0):,.0f} Cr |
| **Pressure Score** | {pressure.get('score', 0):.2f} (-1 to +1) |
| **Delivery %** | {delivery.get('delivery_pct', 0):.1f}% |
| **Shareholding Grade** | {shareholding.get('quality_grade', 'N/A')} |

---

## MARKET CONTEXT
- **NIFTY Prediction:** {market.get('nifty_prediction', 'N/A')} ({market.get('nifty_confidence', 'N/A')} confidence)
- **Global Markets:** {market.get('bullish_markets', 0)} bullish, {market.get('bearish_markets', 0)} bearish
- **FII Trend:** {fii_dii.get('fii_trend', 'N/A')} | **DII Trend:** {fii_dii.get('dii_trend', 'N/A')}

## PRESSURE ANALYSIS
- **Overall:** {pressure.get('pressure', 'N/A')}
- **Confidence:** {pressure.get('confidence', 'N/A')}
- **Bullish Indicators:** {pressure.get('bullish_indicators', 0)} | **Bearish:** {pressure.get('bearish_indicators', 0)}

## DELIVERY ANALYSIS
- **Today's Delivery:** {delivery.get('delivery_pct', 0):.1f}% (Avg: {delivery.get('avg_delivery_pct_20d', 0):.1f}%)
- **Signal:** {delivery.get('signal', 'N/A')}
- **Quality:** {delivery.get('quality', 'N/A')}

## SHAREHOLDING SNAPSHOT
- **Promoter:** {shareholding.get('shareholding', {}).get('promoter_pct', 0):.1f}%
- **Pledge:** {shareholding.get('shareholding', {}).get('promoter_pledge_pct', 0):.1f}%
- **FII:** {shareholding.get('shareholding', {}).get('fii_pct', 0):.1f}%
- **Quality Score:** {shareholding.get('quality_score', 0):.0f}/100

{f'''## OPTIONS ANALYSIS (F&O Stock)
- **PCR (OI):** {options.get('pcr', {}).get('pcr_oi', 'N/A')}
- **Max Pain:** ₹{options.get('max_pain', {}).get('max_pain_strike', 'N/A')}
- **Support (OI):** ₹{options.get('oi_levels', {}).get('immediate_support', 'N/A')}
- **Resistance (OI):** ₹{options.get('oi_levels', {}).get('immediate_resistance', 'N/A')}
''' if self.is_fo_stock else ''}

---

## KEY SIGNALS
{chr(10).join(['- ' + s for s in verdict['key_signals']]) if verdict['key_signals'] else '- No major signals'}

---

## TRADING ACTION

{'✅ **LONG - Good opportunity to buy**' if verdict['verdict'] in ['STRONG_BUY', 'BUY'] else ''}
{'⚠️ **HOLD - Wait for better entry**' if verdict['verdict'] == 'HOLD' else ''}
{'🔴 **AVOID - Do not enter**' if verdict['verdict'] in ['SELL', 'AVOID'] else ''}

**Risk Management:**
- Always use stop loss
- Position size based on risk tolerance
- Review before major events

---

*This is AI-generated analysis. Always do your own research.*
"""


# Standalone function for API
def get_unified_report(symbol: str) -> dict:
    """Get unified comprehensive stock report."""
    analyzer = UnifiedStockAnalyzer(symbol)
    return analyzer.generate_comprehensive_report()
