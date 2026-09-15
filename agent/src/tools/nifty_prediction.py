"""
NIFTY Prediction Based on Global Market Movements
Analyzes historical data (300+ sessions) to predict NIFTY behavior
based on overnight global market movements.

Key Insight: Global markets (US, Asian) close/open before Indian markets,
providing predictive signals for NIFTY's direction.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:
    yf = None


def _to_native(obj: Any) -> Any:
    """Convert numpy/pandas types to native Python types."""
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


class NiftyPredictor:
    """
    Predicts NIFTY behavior based on global market movements.
    
    Uses historical correlation data from 300+ trading sessions to determine:
    - Probability of NIFTY UP when specific markets are UP
    - Combined prediction when multiple markets show same direction
    - Accuracy of predictions based on historical data
    """
    
    # Markets that influence NIFTY (ordered by trading hours relative to India)
    GLOBAL_MARKETS = {
        # US Markets (close ~6:30 AM IST, before India opens)
        "S&P_500": {"symbol": "^GSPC", "name": "S&P 500", "region": "US", "weight": 0.25},
        "NASDAQ": {"symbol": "^IXIC", "name": "NASDAQ", "region": "US", "weight": 0.20},
        "DOW_JONES": {"symbol": "^DJI", "name": "Dow Jones", "region": "US", "weight": 0.15},
        
        # Asian Markets (trade during/before India market hours)
        "NIKKEI": {"symbol": "^N225", "name": "Nikkei 225", "region": "Asia", "weight": 0.15},
        "HANG_SENG": {"symbol": "^HSI", "name": "Hang Seng", "region": "Asia", "weight": 0.10},
        
        # European Markets (overlap with India morning)
        "DAX": {"symbol": "^GDAXI", "name": "DAX", "region": "Europe", "weight": 0.10},
        "FTSE": {"symbol": "^FTSE", "name": "FTSE 100", "region": "Europe", "weight": 0.05}
    }
    
    def __init__(self):
        """Initialize predictor."""
        self.nifty_data = None
        self.global_data = {}
        self.correlation_matrix = None
        self.prediction_stats = {}
        
    def fetch_historical_data(self, period: str = "2y") -> bool:
        """
        Fetch historical data for NIFTY and all global markets.
        
        Args:
            period: Data period (default 2y for ~500 sessions)
        
        Returns:
            True if data fetched successfully
        """
        if yf is None:
            return False
        
        try:
            # Fetch NIFTY data
            nifty = yf.Ticker("^NSEI")
            self.nifty_data = nifty.history(period=period, interval="1d")
            
            if self.nifty_data.empty:
                return False
            
            # Fetch global market data
            for market_key, market_info in self.GLOBAL_MARKETS.items():
                try:
                    ticker = yf.Ticker(market_info["symbol"])
                    data = ticker.history(period=period, interval="1d")
                    if not data.empty:
                        self.global_data[market_key] = data
                except Exception:
                    continue
            
            return len(self.global_data) > 0
        
        except Exception:
            return False
    
    def analyze_market_influence(self) -> dict:
        """
        Analyze how each global market's movement influences NIFTY.
        
        Returns:
            Dict with influence statistics for each market
        """
        if self.nifty_data is None or not self.global_data:
            return {"error": "Data not loaded. Call fetch_historical_data() first."}
        
        # Calculate NIFTY daily returns - use date strings for alignment
        nifty_df = self.nifty_data.copy()
        nifty_df['date'] = nifty_df.index.strftime('%Y-%m-%d')
        nifty_df['return'] = nifty_df['Close'].pct_change()
        nifty_returns_indexed = nifty_df.set_index('date')['return'].dropna()
        
        results = {}
        
        for market_key, market_data in self.global_data.items():
            try:
                market_info = self.GLOBAL_MARKETS[market_key]
                
                # Calculate market daily returns with date string index
                market_df = market_data.copy()
                market_df['date'] = market_df.index.strftime('%Y-%m-%d')
                market_df['return'] = market_df['Close'].pct_change()
                
                # For US markets: shift forward by 1 trading day
                # US market close on day N predicts NIFTY on day N+1
                if market_info["region"] == "US":
                    market_df['date_shifted'] = market_df['date'].shift(-1)
                    market_returns_indexed = market_df.dropna().set_index('date_shifted')['return']
                else:
                    # Same day for Asian/European (trading overlaps)
                    market_returns_indexed = market_df.set_index('date')['return'].dropna()
                
                # Align using inner join on date strings
                combined = pd.DataFrame({
                    'nifty': nifty_returns_indexed,
                    'market': market_returns_indexed
                }).dropna()
                
                if len(combined) < 100:
                    continue
                
                # Calculate statistics
                total_sessions = len(combined)
                
                # When market was UP
                market_up = combined['market'] > 0
                market_down = combined['market'] < 0
                market_strong_up = combined['market'] > 0.005  # >0.5%
                market_strong_down = combined['market'] < -0.005  # <-0.5%
                
                # NIFTY behavior when market UP
                nifty_up_when_market_up = (combined.loc[market_up, 'nifty'] > 0).sum()
                nifty_down_when_market_up = (combined.loc[market_up, 'nifty'] < 0).sum()
                total_market_up = market_up.sum()
                
                # NIFTY behavior when market DOWN
                nifty_up_when_market_down = (combined.loc[market_down, 'nifty'] > 0).sum()
                nifty_down_when_market_down = (combined.loc[market_down, 'nifty'] < 0).sum()
                total_market_down = market_down.sum()
                
                # NIFTY behavior when market STRONGLY UP
                nifty_up_when_strong_up = (combined.loc[market_strong_up, 'nifty'] > 0).sum()
                total_strong_up = market_strong_up.sum()
                
                # NIFTY behavior when market STRONGLY DOWN
                nifty_down_when_strong_down = (combined.loc[market_strong_down, 'nifty'] < 0).sum()
                total_strong_down = market_strong_down.sum()
                
                # Average NIFTY return based on market direction
                avg_nifty_when_market_up = combined.loc[market_up, 'nifty'].mean() * 100
                avg_nifty_when_market_down = combined.loc[market_down, 'nifty'].mean() * 100
                
                # Correlation
                correlation = combined['nifty'].corr(combined['market'])
                
                # Predictive accuracy
                correct_predictions = ((market_up) & (combined['nifty'] > 0)).sum() + \
                                     ((market_down) & (combined['nifty'] < 0)).sum()
                predictive_accuracy = correct_predictions / total_sessions * 100
                
                results[market_key] = {
                    "name": market_info["name"],
                    "region": market_info["region"],
                    "weight": market_info["weight"],
                    "sessions_analyzed": total_sessions,
                    "correlation": round(correlation, 3),
                    "predictive_accuracy_pct": round(predictive_accuracy, 1),
                    "when_market_up": {
                        "total_days": int(total_market_up),
                        "nifty_up": int(nifty_up_when_market_up),
                        "nifty_down": int(nifty_down_when_market_up),
                        "nifty_up_probability": round(nifty_up_when_market_up / total_market_up * 100, 1) if total_market_up > 0 else 0,
                        "avg_nifty_return_pct": round(avg_nifty_when_market_up, 3)
                    },
                    "when_market_down": {
                        "total_days": int(total_market_down),
                        "nifty_up": int(nifty_up_when_market_down),
                        "nifty_down": int(nifty_down_when_market_down),
                        "nifty_down_probability": round(nifty_down_when_market_down / total_market_down * 100, 1) if total_market_down > 0 else 0,
                        "avg_nifty_return_pct": round(avg_nifty_when_market_down, 3)
                    },
                    "when_market_strong_up": {
                        "total_days": int(total_strong_up),
                        "nifty_up_probability": round(nifty_up_when_strong_up / total_strong_up * 100, 1) if total_strong_up > 0 else 0
                    },
                    "when_market_strong_down": {
                        "total_days": int(total_strong_down),
                        "nifty_down_probability": round(nifty_down_when_strong_down / total_strong_down * 100, 1) if total_strong_down > 0 else 0
                    }
                }
                
            except Exception as e:
                continue
        
        self.prediction_stats = results
        return results
    
    def analyze_combined_signals(self) -> dict:
        """
        Analyze NIFTY behavior when multiple markets show the same direction.
        
        Returns:
            Combined signal analysis
        """
        if self.nifty_data is None or not self.global_data:
            return {"error": "Data not loaded"}
        
        # Calculate NIFTY returns with date string index
        nifty_df = self.nifty_data.copy()
        nifty_df['date'] = nifty_df.index.strftime('%Y-%m-%d')
        nifty_df['return'] = nifty_df['Close'].pct_change()
        
        # Build combined dataframe with all market returns
        all_returns = {'nifty': nifty_df.set_index('date')['return']}
        
        for market_key, market_data in self.global_data.items():
            market_df = market_data.copy()
            market_df['date'] = market_df.index.strftime('%Y-%m-%d')
            market_df['return'] = market_df['Close'].pct_change()
            market_info = self.GLOBAL_MARKETS[market_key]
            
            # Shift US markets forward by 1 trading day
            if market_info["region"] == "US":
                market_df['date_shifted'] = market_df['date'].shift(-1)
                all_returns[market_key] = market_df.dropna().set_index('date_shifted')['return']
            else:
                all_returns[market_key] = market_df.set_index('date')['return']
        
        combined = pd.DataFrame(all_returns).dropna()
        
        if len(combined) < 100:
            return {"error": "Insufficient aligned data"}
        
        total_sessions = len(combined)
        
        # Count bullish markets (excluding nifty)
        market_cols = [c for c in combined.columns if c != 'nifty']
        combined['bullish_count'] = (combined[market_cols] > 0).sum(axis=1)
        combined['bearish_count'] = (combined[market_cols] < 0).sum(axis=1)
        
        # Analyze NIFTY behavior based on number of bullish markets
        results = {
            "total_sessions": total_sessions,
            "total_markets_tracked": len(market_cols),
            "scenarios": {}
        }
        
        # Scenario: All markets bullish
        all_bullish = combined['bullish_count'] == len(market_cols)
        if all_bullish.sum() > 0:
            nifty_up_all_bullish = (combined.loc[all_bullish, 'nifty'] > 0).sum()
            results["scenarios"]["all_markets_bullish"] = {
                "sessions": int(all_bullish.sum()),
                "nifty_up": int(nifty_up_all_bullish),
                "nifty_up_probability": round(nifty_up_all_bullish / all_bullish.sum() * 100, 1),
                "avg_nifty_return_pct": round(combined.loc[all_bullish, 'nifty'].mean() * 100, 3)
            }
        
        # Scenario: Most markets bullish (>=5 out of 7)
        most_bullish = combined['bullish_count'] >= 5
        if most_bullish.sum() > 0:
            nifty_up_most_bullish = (combined.loc[most_bullish, 'nifty'] > 0).sum()
            results["scenarios"]["most_markets_bullish"] = {
                "definition": "5+ markets UP",
                "sessions": int(most_bullish.sum()),
                "nifty_up": int(nifty_up_most_bullish),
                "nifty_up_probability": round(nifty_up_most_bullish / most_bullish.sum() * 100, 1),
                "avg_nifty_return_pct": round(combined.loc[most_bullish, 'nifty'].mean() * 100, 3)
            }
        
        # Scenario: All markets bearish
        all_bearish = combined['bearish_count'] == len(market_cols)
        if all_bearish.sum() > 0:
            nifty_down_all_bearish = (combined.loc[all_bearish, 'nifty'] < 0).sum()
            results["scenarios"]["all_markets_bearish"] = {
                "sessions": int(all_bearish.sum()),
                "nifty_down": int(nifty_down_all_bearish),
                "nifty_down_probability": round(nifty_down_all_bearish / all_bearish.sum() * 100, 1),
                "avg_nifty_return_pct": round(combined.loc[all_bearish, 'nifty'].mean() * 100, 3)
            }
        
        # Scenario: Most markets bearish (>=5 out of 7)
        most_bearish = combined['bearish_count'] >= 5
        if most_bearish.sum() > 0:
            nifty_down_most_bearish = (combined.loc[most_bearish, 'nifty'] < 0).sum()
            results["scenarios"]["most_markets_bearish"] = {
                "definition": "5+ markets DOWN",
                "sessions": int(most_bearish.sum()),
                "nifty_down": int(nifty_down_most_bearish),
                "nifty_down_probability": round(nifty_down_most_bearish / most_bearish.sum() * 100, 1),
                "avg_nifty_return_pct": round(combined.loc[most_bearish, 'nifty'].mean() * 100, 3)
            }
        
        # Scenario: Mixed signals (roughly equal bullish/bearish)
        mixed = (combined['bullish_count'] >= 3) & (combined['bullish_count'] <= 4)
        if mixed.sum() > 0:
            nifty_up_mixed = (combined.loc[mixed, 'nifty'] > 0).sum()
            results["scenarios"]["mixed_signals"] = {
                "definition": "3-4 markets UP, 3-4 markets DOWN",
                "sessions": int(mixed.sum()),
                "nifty_up": int(nifty_up_mixed),
                "nifty_up_probability": round(nifty_up_mixed / mixed.sum() * 100, 1),
                "avg_nifty_return_pct": round(combined.loc[mixed, 'nifty'].mean() * 100, 3)
            }
        
        # US Markets specific (most important overnight indicator)
        us_markets = ['S&P_500', 'NASDAQ', 'DOW_JONES']
        us_cols = [c for c in us_markets if c in combined.columns]
        
        if us_cols:
            combined['us_bullish'] = (combined[us_cols] > 0).all(axis=1)
            combined['us_bearish'] = (combined[us_cols] < 0).all(axis=1)
            
            if combined['us_bullish'].sum() > 0:
                nifty_up_us_bull = (combined.loc[combined['us_bullish'], 'nifty'] > 0).sum()
                results["scenarios"]["all_us_markets_bullish"] = {
                    "sessions": int(combined['us_bullish'].sum()),
                    "nifty_up": int(nifty_up_us_bull),
                    "nifty_up_probability": round(nifty_up_us_bull / combined['us_bullish'].sum() * 100, 1),
                    "avg_nifty_return_pct": round(combined.loc[combined['us_bullish'], 'nifty'].mean() * 100, 3)
                }
            
            if combined['us_bearish'].sum() > 0:
                nifty_down_us_bear = (combined.loc[combined['us_bearish'], 'nifty'] < 0).sum()
                results["scenarios"]["all_us_markets_bearish"] = {
                    "sessions": int(combined['us_bearish'].sum()),
                    "nifty_down": int(nifty_down_us_bear),
                    "nifty_down_probability": round(nifty_down_us_bear / combined['us_bearish'].sum() * 100, 1),
                    "avg_nifty_return_pct": round(combined.loc[combined['us_bearish'], 'nifty'].mean() * 100, 3)
                }
        
        return results
    
    def get_current_prediction(self) -> dict:
        """
        Get prediction for NIFTY based on current global market status.
        
        Returns:
            Prediction with probabilities and confidence
        """
        if yf is None:
            return {"error": "yfinance not available"}
        
        # Get current/latest market status
        current_status = {}
        
        for market_key, market_info in self.GLOBAL_MARKETS.items():
            try:
                ticker = yf.Ticker(market_info["symbol"])
                hist = ticker.history(period="2d")
                
                if len(hist) >= 2:
                    current = hist['Close'].iloc[-1]
                    prev = hist['Close'].iloc[-2]
                    change_pct = ((current / prev) - 1) * 100
                    
                    current_status[market_key] = {
                        "name": market_info["name"],
                        "region": market_info["region"],
                        "change_pct": round(change_pct, 2),
                        "direction": "UP" if change_pct > 0 else "DOWN" if change_pct < 0 else "FLAT",
                        "weight": market_info["weight"]
                    }
            except Exception:
                continue
        
        if not current_status:
            return {"error": "Could not fetch current market data"}
        
        # Calculate prediction
        bullish_count = sum(1 for m in current_status.values() if m["direction"] == "UP")
        bearish_count = sum(1 for m in current_status.values() if m["direction"] == "DOWN")
        total_markets = len(current_status)
        
        # Weighted sentiment
        weighted_sentiment = sum(
            m["change_pct"] * m["weight"] 
            for m in current_status.values()
        )
        
        # Base prediction from historical stats
        prediction = {
            "timestamp": datetime.now().isoformat(),
            "current_market_status": current_status,
            "summary": {
                "bullish_markets": bullish_count,
                "bearish_markets": bearish_count,
                "total_markets": total_markets,
                "weighted_sentiment": round(weighted_sentiment, 3)
            }
        }
        
        # Generate prediction based on historical patterns
        if self.prediction_stats:
            # Use historical probabilities
            probabilities = []
            
            for market_key, status in current_status.items():
                if market_key in self.prediction_stats:
                    stats = self.prediction_stats[market_key]
                    if status["direction"] == "UP":
                        prob = stats["when_market_up"]["nifty_up_probability"]
                    else:
                        prob = 100 - stats["when_market_down"]["nifty_down_probability"]
                    
                    probabilities.append({
                        "market": market_key,
                        "direction": status["direction"],
                        "nifty_up_probability": prob,
                        "weight": status["weight"]
                    })
            
            # Weighted average probability
            if probabilities:
                weighted_prob = sum(p["nifty_up_probability"] * p["weight"] for p in probabilities) / \
                               sum(p["weight"] for p in probabilities)
                
                prediction["prediction"] = {
                    "nifty_up_probability": round(weighted_prob, 1),
                    "nifty_down_probability": round(100 - weighted_prob, 1),
                    "predicted_direction": "UP" if weighted_prob > 55 else "DOWN" if weighted_prob < 45 else "UNCERTAIN",
                    "confidence": "HIGH" if abs(weighted_prob - 50) > 15 else "MEDIUM" if abs(weighted_prob - 50) > 8 else "LOW",
                    "individual_signals": probabilities
                }
        else:
            # Simple prediction without historical data
            if bullish_count > bearish_count + 2:
                predicted_dir = "UP"
                confidence = "HIGH" if bullish_count >= 6 else "MEDIUM"
            elif bearish_count > bullish_count + 2:
                predicted_dir = "DOWN"
                confidence = "HIGH" if bearish_count >= 6 else "MEDIUM"
            else:
                predicted_dir = "UNCERTAIN"
                confidence = "LOW"
            
            prediction["prediction"] = {
                "predicted_direction": predicted_dir,
                "confidence": confidence,
                "note": "Based on simple market count. Run full analysis for probability-based prediction."
            }
        
        return prediction
    
    def generate_prediction_report(self) -> dict:
        """
        Generate complete prediction report with historical analysis.
        """
        # Fetch data if not already done
        if self.nifty_data is None:
            self.fetch_historical_data()
        
        # Run analyses
        market_influence = self.analyze_market_influence()
        combined_signals = self.analyze_combined_signals()
        current_prediction = self.get_current_prediction()
        
        # Generate insights
        insights = self._generate_insights(market_influence, combined_signals)
        
        # Generate summary text
        summary = self._generate_summary_text(market_influence, combined_signals, current_prediction, insights)
        
        return _to_native({
            "title": "NIFTY Prediction Based on Global Markets (300+ Sessions)",
            "analysis_timestamp": datetime.now().isoformat(),
            "market_influence": market_influence,
            "combined_signals": combined_signals,
            "current_prediction": current_prediction,
            "insights": insights,
            "summary": summary
        })
    
    def _generate_insights(self, market_influence: dict, combined_signals: dict) -> list:
        """Generate actionable insights."""
        insights = []
        
        # Best predictor
        if market_influence and not market_influence.get("error"):
            best_predictor = max(
                market_influence.items(),
                key=lambda x: x[1].get("predictive_accuracy_pct", 0)
            )
            insights.append(
                f"🎯 Best Predictor: {best_predictor[1]['name']} with {best_predictor[1]['predictive_accuracy_pct']}% accuracy"
            )
            
            # US Markets insight
            us_markets = {k: v for k, v in market_influence.items() if v.get("region") == "US"}
            if us_markets:
                avg_us_accuracy = sum(m["predictive_accuracy_pct"] for m in us_markets.values()) / len(us_markets)
                insights.append(
                    f"🇺🇸 US Markets (overnight indicator) average accuracy: {avg_us_accuracy:.1f}%"
                )
            
            # Highest probability scenario
            if "S&P_500" in market_influence:
                sp = market_influence["S&P_500"]
                if sp["when_market_up"]["nifty_up_probability"] > 65:
                    insights.append(
                        f"📈 When S&P 500 is UP → NIFTY UP probability: {sp['when_market_up']['nifty_up_probability']}%"
                    )
                if sp["when_market_down"]["nifty_down_probability"] > 65:
                    insights.append(
                        f"📉 When S&P 500 is DOWN → NIFTY DOWN probability: {sp['when_market_down']['nifty_down_probability']}%"
                    )
        
        # Combined signals insights
        if combined_signals and not combined_signals.get("error"):
            scenarios = combined_signals.get("scenarios", {})
            
            if "all_markets_bullish" in scenarios:
                prob = scenarios["all_markets_bullish"]["nifty_up_probability"]
                if prob > 70:
                    insights.append(
                        f"🌍 When ALL global markets are UP → NIFTY UP: {prob}% probability"
                    )
            
            if "all_us_markets_bullish" in scenarios:
                prob = scenarios["all_us_markets_bullish"]["nifty_up_probability"]
                insights.append(
                    f"🇺🇸 When ALL US markets are UP overnight → NIFTY UP: {prob}% probability"
                )
        
        return insights
    
    def _generate_summary_text(self, market_influence: dict, combined_signals: dict, 
                               current_prediction: dict, insights: list) -> str:
        """Generate human-readable summary."""
        lines = [
            "# NIFTY PREDICTION REPORT",
            f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "---",
            "",
            "## CURRENT PREDICTION",
        ]
        
        if current_prediction and not current_prediction.get("error"):
            pred = current_prediction.get("prediction", {})
            summary = current_prediction.get("summary", {})
            
            lines.extend([
                f"**Predicted Direction:** {pred.get('predicted_direction', 'N/A')}",
                f"**NIFTY UP Probability:** {pred.get('nifty_up_probability', 'N/A')}%",
                f"**Confidence:** {pred.get('confidence', 'N/A')}",
                "",
                f"Current Global Status: {summary.get('bullish_markets', 0)} bullish, {summary.get('bearish_markets', 0)} bearish",
                "",
            ])
            
            # Current market status
            lines.append("### Current Market Status:")
            for market, status in current_prediction.get("current_market_status", {}).items():
                icon = "🟢" if status["direction"] == "UP" else "🔴" if status["direction"] == "DOWN" else "⚪"
                lines.append(f"- {icon} {status['name']}: {status['change_pct']:+.2f}%")
        
        lines.extend([
            "",
            "---",
            "",
            "## HISTORICAL ANALYSIS (300+ Sessions)",
            "",
            "### Individual Market Influence on NIFTY:",
            "",
            "| Market | Predictive Accuracy | When UP → NIFTY UP | When DOWN → NIFTY DOWN |",
            "|--------|--------------------|--------------------|------------------------|",
        ])
        
        if market_influence and not market_influence.get("error"):
            for market_key, stats in market_influence.items():
                lines.append(
                    f"| {stats['name']} | {stats['predictive_accuracy_pct']}% | "
                    f"{stats['when_market_up']['nifty_up_probability']}% | "
                    f"{stats['when_market_down']['nifty_down_probability']}% |"
                )
        
        lines.extend([
            "",
            "### Combined Signal Scenarios:",
            "",
        ])
        
        if combined_signals and not combined_signals.get("error"):
            scenarios = combined_signals.get("scenarios", {})
            
            if "all_us_markets_bullish" in scenarios:
                s = scenarios["all_us_markets_bullish"]
                lines.append(f"- **All US Markets UP** ({s['sessions']} days): NIFTY UP {s['nifty_up_probability']}%")
            
            if "all_us_markets_bearish" in scenarios:
                s = scenarios["all_us_markets_bearish"]
                lines.append(f"- **All US Markets DOWN** ({s['sessions']} days): NIFTY DOWN {s['nifty_down_probability']}%")
            
            if "all_markets_bullish" in scenarios:
                s = scenarios["all_markets_bullish"]
                lines.append(f"- **All Global Markets UP** ({s['sessions']} days): NIFTY UP {s['nifty_up_probability']}%")
            
            if "all_markets_bearish" in scenarios:
                s = scenarios["all_markets_bearish"]
                lines.append(f"- **All Global Markets DOWN** ({s['sessions']} days): NIFTY DOWN {s['nifty_down_probability']}%")
            
            if "mixed_signals" in scenarios:
                s = scenarios["mixed_signals"]
                lines.append(f"- **Mixed Signals** ({s['sessions']} days): NIFTY UP {s['nifty_up_probability']}%")
        
        lines.extend([
            "",
            "### Key Insights:",
            "",
        ])
        
        for insight in insights:
            lines.append(f"- {insight}")
        
        lines.extend([
            "",
            "---",
            "",
            "## HOW TO USE THIS FOR TRADING",
            "",
            "**Pre-Market Routine (Before 9:15 AM IST):**",
            "1. Check US market close (S&P 500, NASDAQ, Dow Jones) - closed at ~6:30 AM IST",
            "2. Check Asian markets opening (Nikkei, Hang Seng)",
            "3. Check SGX Nifty for real-time indication",
            "4. Use the probabilities above to set your bias for the day",
            "",
            "**Rules of Thumb:**",
            "- All US markets UP overnight → Lean bullish for opening",
            "- All US markets DOWN overnight → Lean bearish for opening",
            "- Mixed signals → Wait for first 15-30 min price action",
            "",
            "**Risk Management:**",
            "- These are probabilities, not certainties",
            "- Always use stop losses",
            "- Combine with technical analysis for entry/exit",
            "",
            "---",
            "",
            "## DISCLAIMER",
            "This prediction is based on historical correlation analysis and is for educational purposes only. "
            "Past performance does not guarantee future results. Always do your own research."
        ])
        
        return "\n".join(lines)


# =============================================================================
# Public API
# =============================================================================

def predict_nifty() -> dict:
    """
    Main function to get NIFTY prediction based on global markets.
    
    Returns:
        Complete prediction report with historical analysis
    """
    predictor = NiftyPredictor()
    return predictor.generate_prediction_report()


def get_current_nifty_prediction() -> dict:
    """
    Get quick prediction for NIFTY based on current global market status.
    """
    predictor = NiftyPredictor()
    predictor.fetch_historical_data()
    predictor.analyze_market_influence()
    return predictor.get_current_prediction()


def analyze_market_influence_on_nifty() -> dict:
    """
    Analyze how each global market influences NIFTY.
    """
    predictor = NiftyPredictor()
    predictor.fetch_historical_data()
    return predictor.analyze_market_influence()


# Tool specification
TOOL_SPEC = {
    "name": "nifty_prediction",
    "description": """Predict NIFTY direction based on global market movements.
    
    Uses 300+ sessions of historical data to determine:
    - Probability of NIFTY UP when S&P 500 was UP overnight
    - Probability of NIFTY DOWN when US markets were DOWN
    - Combined signals when multiple markets show same direction
    - Current prediction based on today's global market status
    """,
    "parameters": {
        "type": "object",
        "properties": {},
        "required": []
    }
}


if __name__ == "__main__":
    report = predict_nifty()
    print(report.get("summary", ""))
