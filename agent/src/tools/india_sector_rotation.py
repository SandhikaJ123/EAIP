"""
India Sector Rotation Analysis Module

Sector rotation is a critical concept for identifying where smart money is flowing.

Key Concepts:
1. Economic Cycle Rotation:
   - Early Recovery: Financials, Consumer Discretionary
   - Expansion: Technology, Industrials
   - Late Cycle: Energy, Materials
   - Recession: Healthcare, Consumer Staples, Utilities

2. Relative Strength:
   - Sectors outperforming NIFTY = Money flowing in
   - Sectors underperforming = Money flowing out

3. Momentum Analysis:
   - 1-week vs 1-month momentum for rotation signals
   - Volume surge + performance = Strong rotation

Indian Market Sectors:
- Banking & Financials (heaviest weight in NIFTY)
- IT Services
- Oil & Gas / Energy
- FMCG / Consumer Staples
- Auto & Auto Components
- Metals & Mining
- Pharma & Healthcare
- Realty
- Infra & Capital Goods
- Telecom
"""

import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List
from concurrent.futures import ThreadPoolExecutor


class SectorRotationAnalyzer:
    """
    Analyze sector rotation patterns in Indian markets.
    """
    
    # Sector-wise representative stocks/indices
    SECTORS = {
        "Banking": {
            "index": "NIFTY_BANK",
            "stocks": ["HDFCBANK.NS", "ICICIBANK.NS", "SBIN.NS", "KOTAKBANK.NS", "AXISBANK.NS"],
            "etf": "^NSEBANK",
            "cycle": "Early/Mid"
        },
        "IT": {
            "index": "NIFTY_IT",
            "stocks": ["TCS.NS", "INFY.NS", "WIPRO.NS", "HCLTECH.NS", "TECHM.NS"],
            "etf": "^CNXIT",
            "cycle": "Mid"
        },
        "FMCG": {
            "index": "NIFTY_FMCG",
            "stocks": ["HINDUNILVR.NS", "ITC.NS", "NESTLEIND.NS", "BRITANNIA.NS", "DABUR.NS"],
            "etf": None,
            "cycle": "Defensive"
        },
        "Pharma": {
            "index": "NIFTY_PHARMA",
            "stocks": ["SUNPHARMA.NS", "DRREDDY.NS", "CIPLA.NS", "DIVISLAB.NS", "APOLLOHOSP.NS"],
            "etf": "^CNXPHARMA",
            "cycle": "Defensive"
        },
        "Auto": {
            "index": "NIFTY_AUTO",
            "stocks": ["MARUTI.NS", "TATAMOTORS.NS", "M&M.NS", "BAJAJ-AUTO.NS", "HEROMOTOCO.NS"],
            "etf": "^CNXAUTO",
            "cycle": "Early/Mid"
        },
        "Metals": {
            "index": "NIFTY_METAL",
            "stocks": ["TATASTEEL.NS", "HINDALCO.NS", "JSWSTEEL.NS", "COALINDIA.NS", "VEDL.NS"],
            "etf": "^CNXMETAL",
            "cycle": "Late"
        },
        "Energy": {
            "index": "NIFTY_ENERGY",
            "stocks": ["RELIANCE.NS", "ONGC.NS", "BPCL.NS", "IOC.NS", "NTPC.NS"],
            "etf": None,
            "cycle": "Late"
        },
        "Realty": {
            "index": "NIFTY_REALTY",
            "stocks": ["DLF.NS", "GODREJPROP.NS", "OBEROIRLTY.NS", "PRESTIGE.NS", "BRIGADE.NS"],
            "etf": "^CNXREALTY",
            "cycle": "Early"
        },
        "Infra": {
            "index": "NIFTY_INFRA",
            "stocks": ["LT.NS", "ADANIPORTS.NS", "POWERGRID.NS", "ULTRACEMCO.NS", "GRASIM.NS"],
            "etf": None,
            "cycle": "Mid"
        },
        "Financial_Services": {
            "index": "NIFTY_FIN_SERVICE",
            "stocks": ["BAJFINANCE.NS", "BAJAJFINSV.NS", "HDFCLIFE.NS", "SBILIFE.NS", "ICICIPRULI.NS"],
            "etf": None,
            "cycle": "Early/Mid"
        }
    }
    
    def __init__(self):
        """Initialize sector rotation analyzer."""
        self.sector_data = {}
        self.nifty_data = None
        
    def _fetch_sector_data(self, sector_name: str) -> dict:
        """Fetch data for a sector using its stocks."""
        sector_info = self.SECTORS.get(sector_name)
        if not sector_info:
            return None
        
        stocks = sector_info['stocks']
        prices = []
        
        for stock in stocks:
            try:
                ticker = yf.Ticker(stock)
                hist = ticker.history(period="3mo")
                if not hist.empty:
                    prices.append({
                        'symbol': stock,
                        'data': hist
                    })
            except Exception:
                continue
        
        if not prices:
            return None
        
        # Calculate sector average performance
        returns_1d = []
        returns_1w = []
        returns_1m = []
        returns_3m = []
        
        for p in prices:
            data = p['data']
            if len(data) >= 2:
                returns_1d.append((data['Close'].iloc[-1] / data['Close'].iloc[-2] - 1) * 100)
            if len(data) >= 5:
                returns_1w.append((data['Close'].iloc[-1] / data['Close'].iloc[-5] - 1) * 100)
            if len(data) >= 22:
                returns_1m.append((data['Close'].iloc[-1] / data['Close'].iloc[-22] - 1) * 100)
            if len(data) >= 63:
                returns_3m.append((data['Close'].iloc[-1] / data['Close'].iloc[0] - 1) * 100)
        
        return {
            'sector': sector_name,
            'cycle_phase': sector_info['cycle'],
            'stocks_analyzed': len(prices),
            'return_1d': np.mean(returns_1d) if returns_1d else 0,
            'return_1w': np.mean(returns_1w) if returns_1w else 0,
            'return_1m': np.mean(returns_1m) if returns_1m else 0,
            'return_3m': np.mean(returns_3m) if returns_3m else 0,
            'volatility': np.std(returns_1d) if returns_1d else 0
        }
    
    def fetch_all_sectors(self) -> bool:
        """Fetch data for all sectors in parallel."""
        try:
            # Fetch NIFTY for comparison
            nifty = yf.Ticker("^NSEI")
            self.nifty_data = nifty.history(period="3mo")
            
            if self.nifty_data.empty:
                return False
            
            # Fetch sectors in parallel
            with ThreadPoolExecutor(max_workers=5) as executor:
                futures = {
                    executor.submit(self._fetch_sector_data, sector): sector
                    for sector in self.SECTORS.keys()
                }
                
                for future in futures:
                    sector = futures[future]
                    try:
                        result = future.result()
                        if result:
                            self.sector_data[sector] = result
                    except Exception:
                        continue
            
            return len(self.sector_data) > 0
            
        except Exception:
            return False
    
    def calculate_relative_strength(self) -> dict:
        """
        Calculate relative strength of each sector vs NIFTY.
        
        Returns:
            Relative strength analysis
        """
        if not self.sector_data or self.nifty_data is None:
            self.fetch_all_sectors()
        
        if not self.sector_data:
            return {"error": "Failed to fetch sector data"}
        
        # NIFTY returns
        nifty_1d = (self.nifty_data['Close'].iloc[-1] / self.nifty_data['Close'].iloc[-2] - 1) * 100
        nifty_1w = (self.nifty_data['Close'].iloc[-1] / self.nifty_data['Close'].iloc[-5] - 1) * 100
        nifty_1m = (self.nifty_data['Close'].iloc[-1] / self.nifty_data['Close'].iloc[-22] - 1) * 100
        
        rs_data = []
        
        for sector, data in self.sector_data.items():
            # Relative return vs NIFTY
            rs_1d = data['return_1d'] - nifty_1d
            rs_1w = data['return_1w'] - nifty_1w
            rs_1m = data['return_1m'] - nifty_1m
            
            # Composite RS score
            rs_score = (rs_1d * 0.2) + (rs_1w * 0.3) + (rs_1m * 0.5)
            
            # Momentum (short vs long)
            momentum = rs_1w - rs_1m  # Positive = accelerating
            
            # Signal
            if rs_score > 3:
                signal = "STRONG_OUTPERFORM"
                recommendation = "Money flowing in. Overweight."
            elif rs_score > 1:
                signal = "OUTPERFORM"
                recommendation = "Relative strength positive."
            elif rs_score > -1:
                signal = "NEUTRAL"
                recommendation = "In line with market."
            elif rs_score > -3:
                signal = "UNDERPERFORM"
                recommendation = "Relative weakness."
            else:
                signal = "STRONG_UNDERPERFORM"
                recommendation = "Money flowing out. Underweight."
            
            rs_data.append({
                'sector': sector,
                'cycle_phase': data['cycle_phase'],
                'return_1d': round(data['return_1d'], 2),
                'return_1w': round(data['return_1w'], 2),
                'return_1m': round(data['return_1m'], 2),
                'rs_vs_nifty_1d': round(rs_1d, 2),
                'rs_vs_nifty_1w': round(rs_1w, 2),
                'rs_vs_nifty_1m': round(rs_1m, 2),
                'rs_score': round(rs_score, 2),
                'momentum': round(momentum, 2),
                'signal': signal,
                'recommendation': recommendation
            })
        
        # Sort by RS score
        rs_data.sort(key=lambda x: x['rs_score'], reverse=True)
        
        return {
            "analysis_date": datetime.now().strftime("%Y-%m-%d"),
            "nifty_returns": {
                "1d": round(nifty_1d, 2),
                "1w": round(nifty_1w, 2),
                "1m": round(nifty_1m, 2)
            },
            "sector_relative_strength": rs_data,
            "top_3_sectors": [s['sector'] for s in rs_data[:3]],
            "bottom_3_sectors": [s['sector'] for s in rs_data[-3:]]
        }
    
    def identify_rotation_pattern(self) -> dict:
        """
        Identify current rotation pattern and economic cycle phase.
        
        Returns:
            Rotation pattern analysis
        """
        if not self.sector_data:
            self.fetch_all_sectors()
        
        rs = self.calculate_relative_strength()
        
        if 'error' in rs:
            return rs
        
        # Analyze which cycle sectors are performing
        cycle_performance = {
            "Early": [],
            "Early/Mid": [],
            "Mid": [],
            "Late": [],
            "Defensive": []
        }
        
        for sector_data in rs['sector_relative_strength']:
            cycle = sector_data['cycle_phase']
            score = sector_data['rs_score']
            cycle_performance[cycle].append({
                'sector': sector_data['sector'],
                'score': score
            })
        
        # Calculate average score by cycle phase
        cycle_scores = {}
        for cycle, sectors in cycle_performance.items():
            if sectors:
                cycle_scores[cycle] = np.mean([s['score'] for s in sectors])
            else:
                cycle_scores[cycle] = 0
        
        # Determine market cycle
        sorted_cycles = sorted(cycle_scores.items(), key=lambda x: x[1], reverse=True)
        leading_cycle = sorted_cycles[0][0]
        
        # Interpretation
        if leading_cycle in ["Defensive"]:
            market_phase = "RISK_OFF"
            interpretation = "Defensive sectors leading. Market in caution mode. Expect volatility or correction."
        elif leading_cycle in ["Early", "Early/Mid"]:
            market_phase = "EARLY_EXPANSION"
            interpretation = "Early cycle sectors leading. Market recovering. Good for cyclicals."
        elif leading_cycle == "Mid":
            market_phase = "MID_EXPANSION"
            interpretation = "Mid cycle sectors leading. Healthy bull market phase."
        elif leading_cycle == "Late":
            market_phase = "LATE_CYCLE"
            interpretation = "Late cycle sectors leading. Be cautious. Cycle may be maturing."
        else:
            market_phase = "TRANSITION"
            interpretation = "Mixed signals. Market in transition."
        
        # Rotation signals
        rotation_signals = []
        
        # Compare 1-week vs 1-month to detect rotation
        for sector_data in rs['sector_relative_strength']:
            momentum = sector_data['momentum']
            if momentum > 2:
                rotation_signals.append(f"🔼 {sector_data['sector']}: Accelerating (money flowing IN)")
            elif momentum < -2:
                rotation_signals.append(f"🔽 {sector_data['sector']}: Decelerating (money flowing OUT)")
        
        return {
            "market_phase": market_phase,
            "leading_cycle": leading_cycle,
            "interpretation": interpretation,
            "cycle_scores": cycle_scores,
            "rotation_signals": rotation_signals[:5],  # Top 5 signals
            "recommendation": self._get_phase_recommendation(market_phase)
        }
    
    def _get_phase_recommendation(self, phase: str) -> str:
        """Get trading recommendation based on market phase."""
        recommendations = {
            "RISK_OFF": "Focus on defensive sectors (FMCG, Pharma). Reduce cyclical exposure. Hold cash.",
            "EARLY_EXPANSION": "Buy financials, autos, realty. These lead in recovery. Good time to take risk.",
            "MID_EXPANSION": "Stay invested. IT, Industrials, Mid-caps perform well. Momentum strategies work.",
            "LATE_CYCLE": "Book profits in cyclicals. Slowly shift to defensives. Avoid new aggressive positions.",
            "TRANSITION": "Wait for clarity. Focus on quality stocks. Avoid sector bets."
        }
        return recommendations.get(phase, "No specific recommendation.")
    
    def get_sector_heatmap(self) -> dict:
        """
        Generate sector performance heatmap data.
        
        Returns:
            Heatmap data for visualization
        """
        if not self.sector_data:
            self.fetch_all_sectors()
        
        heatmap = []
        
        for sector, data in self.sector_data.items():
            # Color coding based on performance
            ret_1d = data['return_1d']
            ret_1w = data['return_1w']
            ret_1m = data['return_1m']
            
            def get_color(ret):
                if ret > 3:
                    return "dark_green"
                elif ret > 1:
                    return "green"
                elif ret > -1:
                    return "neutral"
                elif ret > -3:
                    return "red"
                else:
                    return "dark_red"
            
            heatmap.append({
                'sector': sector,
                '1d_return': round(ret_1d, 2),
                '1d_color': get_color(ret_1d),
                '1w_return': round(ret_1w, 2),
                '1w_color': get_color(ret_1w),
                '1m_return': round(ret_1m, 2),
                '1m_color': get_color(ret_1m)
            })
        
        # Sort by 1-week return
        heatmap.sort(key=lambda x: x['1w_return'], reverse=True)
        
        return {
            "heatmap_data": heatmap,
            "best_sector_today": max(heatmap, key=lambda x: x['1d_return'])['sector'],
            "worst_sector_today": min(heatmap, key=lambda x: x['1d_return'])['sector'],
            "best_sector_week": max(heatmap, key=lambda x: x['1w_return'])['sector'],
            "worst_sector_week": min(heatmap, key=lambda x: x['1w_return'])['sector']
        }
    
    def get_comprehensive_report(self) -> dict:
        """
        Generate comprehensive sector rotation report.
        
        Returns:
            Complete sector rotation analysis
        """
        self.fetch_all_sectors()
        
        rs = self.calculate_relative_strength()
        rotation = self.identify_rotation_pattern()
        heatmap = self.get_sector_heatmap()
        
        return {
            "report_title": "SECTOR ROTATION ANALYSIS",
            "generated_at": datetime.now().isoformat(),
            "relative_strength": rs,
            "rotation_pattern": rotation,
            "heatmap": heatmap,
            "summary": self._generate_summary(rs, rotation, heatmap)
        }
    
    def _generate_summary(self, rs: dict, rotation: dict, heatmap: dict) -> str:
        """Generate human-readable summary."""
        
        return f"""
# SECTOR ROTATION ANALYSIS
**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}

---

## MARKET PHASE: {rotation.get('market_phase', 'N/A')}
**Leading Cycle:** {rotation.get('leading_cycle', 'N/A')}

{rotation.get('interpretation', '')}

---

## TOP PERFORMING SECTORS (Relative to NIFTY)

| Rank | Sector | 1D | 1W | 1M | RS Score |
|------|--------|-----|-----|-----|----------|
{chr(10).join([f"| {i+1} | {s['sector']} | {s['return_1d']:+.1f}% | {s['return_1w']:+.1f}% | {s['return_1m']:+.1f}% | {s['rs_score']:+.1f} |" for i, s in enumerate(rs.get('sector_relative_strength', [])[:5])])}

## BOTTOM PERFORMING SECTORS

| Rank | Sector | 1D | 1W | 1M | RS Score |
|------|--------|-----|-----|-----|----------|
{chr(10).join([f"| {i+1} | {s['sector']} | {s['return_1d']:+.1f}% | {s['return_1w']:+.1f}% | {s['return_1m']:+.1f}% | {s['rs_score']:+.1f} |" for i, s in enumerate(rs.get('sector_relative_strength', [])[-3:])])}

---

## ROTATION SIGNALS (Money Flow)

{chr(10).join(rotation.get('rotation_signals', ['No significant rotation detected']))}

---

## TRADING RECOMMENDATIONS

**Based on Current Phase ({rotation.get('market_phase', 'N/A')}):**
{rotation.get('recommendation', '')}

### Sector Allocation Suggestion:
- **Overweight:** {', '.join(rs.get('top_3_sectors', []))}
- **Underweight:** {', '.join(rs.get('bottom_3_sectors', []))}

---

## TODAY'S SNAPSHOT
- **Best Sector:** {heatmap.get('best_sector_today', 'N/A')}
- **Worst Sector:** {heatmap.get('worst_sector_today', 'N/A')}

## THIS WEEK'S SNAPSHOT
- **Best Sector:** {heatmap.get('best_sector_week', 'N/A')}
- **Worst Sector:** {heatmap.get('worst_sector_week', 'N/A')}

---

*Sector rotation is a key indicator of market cycle. Adjust portfolio allocation accordingly.*
"""


# Standalone functions for API
def get_sector_rotation() -> dict:
    """Get comprehensive sector rotation analysis."""
    analyzer = SectorRotationAnalyzer()
    return analyzer.get_comprehensive_report()


def get_sector_heatmap() -> dict:
    """Get sector performance heatmap."""
    analyzer = SectorRotationAnalyzer()
    analyzer.fetch_all_sectors()
    return analyzer.get_sector_heatmap()


def get_relative_strength() -> dict:
    """Get sector relative strength analysis."""
    analyzer = SectorRotationAnalyzer()
    analyzer.fetch_all_sectors()
    return analyzer.calculate_relative_strength()
