"""
India Buying/Selling Pressure Analysis Module

Analyzes buying and selling pressure using multiple indicators:
- On-Balance Volume (OBV)
- Accumulation/Distribution Line
- Money Flow Index (MFI)
- Chaikin Money Flow (CMF)
- Volume Price Trend (VPT)
- Relative Volume Analysis
- Price-Volume Divergence
- Intraday Pressure Zones
"""

import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Optional


class PressureAnalyzer:
    """
    Comprehensive buying/selling pressure analysis for Indian stocks.
    """
    
    def __init__(self, symbol: str):
        """
        Initialize pressure analyzer.
        
        Args:
            symbol: Stock symbol (e.g., 'RELIANCE.NS')
        """
        self.symbol = symbol if '.NS' in symbol or '.BO' in symbol else f"{symbol}.NS"
        self.data = None
        self.intraday_data = None
        self.ticker = None
        
    def fetch_data(self, period: str = "3mo", interval: str = "1d") -> bool:
        """
        Fetch historical data for pressure analysis.
        
        Args:
            period: Data period (e.g., '3mo', '6mo', '1y')
            interval: Data interval (e.g., '1d', '1h', '5m')
            
        Returns:
            True if data fetched successfully
        """
        try:
            self.ticker = yf.Ticker(self.symbol)
            self.data = self.ticker.history(period=period, interval=interval)
            
            if self.data.empty:
                return False
                
            # Fetch intraday data for today's analysis
            self.intraday_data = self.ticker.history(period="5d", interval="5m")
            
            return True
        except Exception:
            return False
    
    def calculate_obv(self) -> dict:
        """
        Calculate On-Balance Volume (OBV).
        
        OBV adds volume on up days and subtracts on down days.
        Rising OBV = Buying pressure, Falling OBV = Selling pressure
        
        Returns:
            OBV analysis results
        """
        if self.data is None or len(self.data) < 20:
            return {"error": "Insufficient data"}
        
        df = self.data.copy()
        
        # Calculate OBV
        df['price_change'] = df['Close'].diff()
        df['obv'] = 0
        
        obv_values = [0]
        for i in range(1, len(df)):
            if df['price_change'].iloc[i] > 0:
                obv_values.append(obv_values[-1] + df['Volume'].iloc[i])
            elif df['price_change'].iloc[i] < 0:
                obv_values.append(obv_values[-1] - df['Volume'].iloc[i])
            else:
                obv_values.append(obv_values[-1])
        
        df['obv'] = obv_values
        
        # OBV trend (20-day EMA)
        df['obv_ema'] = df['obv'].ewm(span=20, adjust=False).mean()
        
        # Analysis
        current_obv = df['obv'].iloc[-1]
        obv_ema = df['obv_ema'].iloc[-1]
        obv_5d_ago = df['obv'].iloc[-5] if len(df) >= 5 else df['obv'].iloc[0]
        obv_20d_ago = df['obv'].iloc[-20] if len(df) >= 20 else df['obv'].iloc[0]
        
        # Price vs OBV divergence
        price_change_20d = (df['Close'].iloc[-1] / df['Close'].iloc[-20] - 1) * 100 if len(df) >= 20 else 0
        obv_change_20d = ((current_obv - obv_20d_ago) / abs(obv_20d_ago) * 100) if obv_20d_ago != 0 else 0
        
        # Divergence detection
        divergence = "NONE"
        if price_change_20d > 2 and obv_change_20d < -5:
            divergence = "BEARISH_DIVERGENCE"  # Price up, OBV down
        elif price_change_20d < -2 and obv_change_20d > 5:
            divergence = "BULLISH_DIVERGENCE"  # Price down, OBV up
        
        # Current pressure signal
        if current_obv > obv_ema:
            pressure_signal = "BUYING"
            strength = min(100, abs((current_obv - obv_ema) / obv_ema * 100)) if obv_ema != 0 else 50
        else:
            pressure_signal = "SELLING"
            strength = min(100, abs((obv_ema - current_obv) / obv_ema * 100)) if obv_ema != 0 else 50
        
        return {
            "indicator": "On-Balance Volume (OBV)",
            "current_obv": int(current_obv),
            "obv_ema_20": int(obv_ema),
            "obv_5d_change_pct": round((current_obv - obv_5d_ago) / abs(obv_5d_ago) * 100, 2) if obv_5d_ago != 0 else 0,
            "obv_20d_change_pct": round(obv_change_20d, 2),
            "pressure_signal": pressure_signal,
            "signal_strength": round(strength, 1),
            "divergence": divergence,
            "interpretation": f"{'Accumulation' if pressure_signal == 'BUYING' else 'Distribution'} detected. "
                             f"{'Warning: ' + divergence.replace('_', ' ').lower() + ' - price may reverse!' if divergence != 'NONE' else ''}"
        }
    
    def calculate_mfi(self, period: int = 14) -> dict:
        """
        Calculate Money Flow Index (MFI).
        
        MFI is like RSI but incorporates volume.
        MFI > 80 = Overbought (selling pressure building)
        MFI < 20 = Oversold (buying pressure building)
        
        Args:
            period: MFI calculation period
            
        Returns:
            MFI analysis results
        """
        if self.data is None or len(self.data) < period + 1:
            return {"error": "Insufficient data"}
        
        df = self.data.copy()
        
        # Typical price
        df['typical_price'] = (df['High'] + df['Low'] + df['Close']) / 3
        
        # Raw money flow
        df['raw_money_flow'] = df['typical_price'] * df['Volume']
        
        # Positive and negative money flow
        df['price_change'] = df['typical_price'].diff()
        df['positive_flow'] = df.apply(lambda x: x['raw_money_flow'] if x['price_change'] > 0 else 0, axis=1)
        df['negative_flow'] = df.apply(lambda x: x['raw_money_flow'] if x['price_change'] < 0 else 0, axis=1)
        
        # Rolling sums
        df['positive_flow_sum'] = df['positive_flow'].rolling(window=period).sum()
        df['negative_flow_sum'] = df['negative_flow'].rolling(window=period).sum()
        
        # Money flow ratio and MFI
        df['money_flow_ratio'] = df['positive_flow_sum'] / df['negative_flow_sum']
        df['mfi'] = 100 - (100 / (1 + df['money_flow_ratio']))
        
        current_mfi = df['mfi'].iloc[-1]
        prev_mfi = df['mfi'].iloc[-2]
        
        # Determine pressure
        if current_mfi > 80:
            pressure = "EXTREME_BUYING"
            signal = "OVERBOUGHT - Selling pressure may build"
        elif current_mfi > 60:
            pressure = "STRONG_BUYING"
            signal = "Strong buying pressure"
        elif current_mfi > 40:
            pressure = "NEUTRAL"
            signal = "Balanced buying/selling"
        elif current_mfi > 20:
            pressure = "STRONG_SELLING"
            signal = "Strong selling pressure"
        else:
            pressure = "EXTREME_SELLING"
            signal = "OVERSOLD - Buying pressure may build"
        
        # Trend
        if current_mfi > prev_mfi:
            trend = "INCREASING"
        else:
            trend = "DECREASING"
        
        return {
            "indicator": "Money Flow Index (MFI)",
            "current_mfi": round(current_mfi, 2),
            "previous_mfi": round(prev_mfi, 2),
            "trend": trend,
            "pressure": pressure,
            "signal": signal,
            "overbought_threshold": 80,
            "oversold_threshold": 20,
            "interpretation": f"MFI at {round(current_mfi, 1)} indicates {pressure.replace('_', ' ').lower()}. {signal}."
        }
    
    def calculate_cmf(self, period: int = 20) -> dict:
        """
        Calculate Chaikin Money Flow (CMF).
        
        CMF measures buying/selling pressure over a period.
        CMF > 0 = Buying pressure, CMF < 0 = Selling pressure
        
        Args:
            period: CMF calculation period
            
        Returns:
            CMF analysis results
        """
        if self.data is None or len(self.data) < period:
            return {"error": "Insufficient data"}
        
        df = self.data.copy()
        
        # Money Flow Multiplier
        df['mf_multiplier'] = ((df['Close'] - df['Low']) - (df['High'] - df['Close'])) / (df['High'] - df['Low'])
        df['mf_multiplier'] = df['mf_multiplier'].fillna(0)
        
        # Money Flow Volume
        df['mf_volume'] = df['mf_multiplier'] * df['Volume']
        
        # CMF = Sum(MF Volume) / Sum(Volume) over period
        df['cmf'] = df['mf_volume'].rolling(window=period).sum() / df['Volume'].rolling(window=period).sum()
        
        current_cmf = df['cmf'].iloc[-1]
        prev_cmf = df['cmf'].iloc[-2]
        cmf_5d_ago = df['cmf'].iloc[-5] if len(df) >= 5 else df['cmf'].iloc[0]
        
        # Pressure interpretation
        if current_cmf > 0.25:
            pressure = "STRONG_BUYING"
            strength = "Heavy accumulation"
        elif current_cmf > 0.05:
            pressure = "BUYING"
            strength = "Moderate buying pressure"
        elif current_cmf > -0.05:
            pressure = "NEUTRAL"
            strength = "Balanced"
        elif current_cmf > -0.25:
            pressure = "SELLING"
            strength = "Moderate selling pressure"
        else:
            pressure = "STRONG_SELLING"
            strength = "Heavy distribution"
        
        # Trend
        trend = "IMPROVING" if current_cmf > prev_cmf else "WEAKENING"
        
        return {
            "indicator": "Chaikin Money Flow (CMF)",
            "current_cmf": round(current_cmf, 4),
            "previous_cmf": round(prev_cmf, 4),
            "cmf_5d_ago": round(cmf_5d_ago, 4),
            "pressure": pressure,
            "strength": strength,
            "trend": trend,
            "interpretation": f"CMF at {round(current_cmf, 3)} shows {strength.lower()}. Trend is {trend.lower()}."
        }
    
    def calculate_vpt(self) -> dict:
        """
        Calculate Volume Price Trend (VPT).
        
        VPT = Previous VPT + (Volume × (Close - Previous Close) / Previous Close)
        Rising VPT = Buying pressure, Falling VPT = Selling pressure
        
        Returns:
            VPT analysis results
        """
        if self.data is None or len(self.data) < 20:
            return {"error": "Insufficient data"}
        
        df = self.data.copy()
        
        # Calculate VPT
        df['price_change_pct'] = df['Close'].pct_change()
        df['vpt'] = (df['Volume'] * df['price_change_pct']).cumsum()
        
        # VPT moving average
        df['vpt_ma'] = df['vpt'].rolling(window=10).mean()
        
        current_vpt = df['vpt'].iloc[-1]
        vpt_ma = df['vpt_ma'].iloc[-1]
        vpt_5d_ago = df['vpt'].iloc[-5] if len(df) >= 5 else df['vpt'].iloc[0]
        
        # Pressure signal
        if current_vpt > vpt_ma:
            pressure = "BUYING"
        else:
            pressure = "SELLING"
        
        # Trend strength
        vpt_change = current_vpt - vpt_5d_ago
        if abs(vpt_change) > abs(current_vpt) * 0.1:
            trend_strength = "STRONG"
        else:
            trend_strength = "MODERATE"
        
        return {
            "indicator": "Volume Price Trend (VPT)",
            "current_vpt": int(current_vpt),
            "vpt_ma_10": int(vpt_ma),
            "vpt_5d_change": int(vpt_change),
            "pressure": pressure,
            "trend_strength": trend_strength,
            "interpretation": f"VPT shows {pressure.lower()} pressure with {trend_strength.lower()} momentum."
        }
    
    def calculate_accumulation_distribution(self) -> dict:
        """
        Calculate Accumulation/Distribution Line.
        
        Measures cumulative flow of money into/out of a security.
        
        Returns:
            A/D Line analysis results
        """
        if self.data is None or len(self.data) < 20:
            return {"error": "Insufficient data"}
        
        df = self.data.copy()
        
        # CLV (Close Location Value)
        df['clv'] = ((df['Close'] - df['Low']) - (df['High'] - df['Close'])) / (df['High'] - df['Low'])
        df['clv'] = df['clv'].fillna(0)
        
        # A/D Line
        df['ad'] = (df['clv'] * df['Volume']).cumsum()
        
        # A/D EMA
        df['ad_ema'] = df['ad'].ewm(span=20, adjust=False).mean()
        
        current_ad = df['ad'].iloc[-1]
        ad_ema = df['ad_ema'].iloc[-1]
        ad_5d_ago = df['ad'].iloc[-5] if len(df) >= 5 else df['ad'].iloc[0]
        
        # Price comparison for divergence
        price_change = df['Close'].iloc[-1] - df['Close'].iloc[-5] if len(df) >= 5 else 0
        ad_change = current_ad - ad_5d_ago
        
        # Divergence detection
        divergence = "NONE"
        if price_change > 0 and ad_change < 0:
            divergence = "BEARISH_DIVERGENCE"
        elif price_change < 0 and ad_change > 0:
            divergence = "BULLISH_DIVERGENCE"
        
        # Pressure
        if current_ad > ad_ema:
            pressure = "ACCUMULATION"
        else:
            pressure = "DISTRIBUTION"
        
        return {
            "indicator": "Accumulation/Distribution Line",
            "current_ad": int(current_ad),
            "ad_ema_20": int(ad_ema),
            "ad_5d_change": int(ad_change),
            "pressure": pressure,
            "divergence": divergence,
            "interpretation": f"{pressure} phase detected. "
                             f"{'Warning: ' + divergence.replace('_', ' ').lower() + '!' if divergence != 'NONE' else 'A/D confirms price trend.'}"
        }
    
    def calculate_volume_pressure(self) -> dict:
        """
        Calculate volume-based buying/selling pressure.
        
        Analyzes volume on up-candles vs down-candles.
        
        Returns:
            Volume pressure analysis
        """
        if self.data is None or len(self.data) < 20:
            return {"error": "Insufficient data"}
        
        df = self.data.copy()
        
        # Determine candle direction
        df['candle_direction'] = np.where(df['Close'] >= df['Open'], 'UP', 'DOWN')
        
        # Recent analysis (last 20 days)
        recent_df = df.tail(20)
        
        # Volume on up vs down candles
        up_volume = recent_df[recent_df['candle_direction'] == 'UP']['Volume'].sum()
        down_volume = recent_df[recent_df['candle_direction'] == 'DOWN']['Volume'].sum()
        total_volume = up_volume + down_volume
        
        up_days = len(recent_df[recent_df['candle_direction'] == 'UP'])
        down_days = len(recent_df[recent_df['candle_direction'] == 'DOWN'])
        
        # Pressure ratio
        buying_pressure_pct = (up_volume / total_volume * 100) if total_volume > 0 else 50
        selling_pressure_pct = (down_volume / total_volume * 100) if total_volume > 0 else 50
        
        # Average volume per direction
        avg_up_volume = up_volume / up_days if up_days > 0 else 0
        avg_down_volume = down_volume / down_days if down_days > 0 else 0
        
        # Determine dominant pressure
        if buying_pressure_pct > 60:
            dominant = "STRONG_BUYING"
        elif buying_pressure_pct > 52:
            dominant = "MILD_BUYING"
        elif selling_pressure_pct > 60:
            dominant = "STRONG_SELLING"
        elif selling_pressure_pct > 52:
            dominant = "MILD_SELLING"
        else:
            dominant = "NEUTRAL"
        
        # Volume conviction
        if avg_up_volume > avg_down_volume * 1.5:
            conviction = "HIGH_BUYING_CONVICTION"
        elif avg_down_volume > avg_up_volume * 1.5:
            conviction = "HIGH_SELLING_CONVICTION"
        else:
            conviction = "MIXED_CONVICTION"
        
        return {
            "indicator": "Volume Pressure Analysis",
            "period_days": 20,
            "up_days": int(up_days),
            "down_days": int(down_days),
            "buying_volume": int(up_volume),
            "selling_volume": int(down_volume),
            "buying_pressure_pct": round(buying_pressure_pct, 1),
            "selling_pressure_pct": round(selling_pressure_pct, 1),
            "avg_volume_on_up_days": int(avg_up_volume),
            "avg_volume_on_down_days": int(avg_down_volume),
            "dominant_pressure": dominant,
            "conviction": conviction,
            "interpretation": f"{dominant.replace('_', ' ')} with {conviction.replace('_', ' ').lower()}. "
                             f"Buying volume: {round(buying_pressure_pct, 1)}%, Selling volume: {round(selling_pressure_pct, 1)}%"
        }
    
    def calculate_intraday_pressure(self) -> dict:
        """
        Calculate intraday buying/selling pressure using 5-minute data.
        
        Returns:
            Intraday pressure zones and analysis
        """
        if self.intraday_data is None or len(self.intraday_data) < 50:
            return {"error": "Insufficient intraday data"}
        
        # Get today's data
        df = self.intraday_data.copy()
        today = df.index[-1].date()
        today_df = df[df.index.date == today]
        
        if len(today_df) < 10:
            # Use last available day
            available_dates = df.index.date
            last_date = available_dates[-1]
            today_df = df[df.index.date == last_date]
        
        if len(today_df) < 10:
            return {"error": "Insufficient intraday data for today"}
        
        # Candle direction
        today_df = today_df.copy()
        today_df['direction'] = np.where(today_df['Close'] >= today_df['Open'], 'UP', 'DOWN')
        
        # Calculate pressure by time zone
        today_df['hour'] = today_df.index.hour
        today_df['minute'] = today_df.index.minute
        
        # Opening pressure (first 30 min: 9:15-9:45)
        opening = today_df[(today_df['hour'] == 9) & (today_df['minute'] >= 15) | 
                          (today_df['hour'] == 9) & (today_df['minute'] < 45)]
        
        # Mid-day pressure (11:00-14:00)
        midday = today_df[(today_df['hour'] >= 11) & (today_df['hour'] < 14)]
        
        # Closing pressure (last 30 min: 15:00-15:30)
        closing = today_df[(today_df['hour'] == 15)]
        
        def analyze_zone(zone_df, zone_name):
            if len(zone_df) == 0:
                return {"zone": zone_name, "status": "No data"}
            
            up_vol = zone_df[zone_df['direction'] == 'UP']['Volume'].sum()
            down_vol = zone_df[zone_df['direction'] == 'DOWN']['Volume'].sum()
            total = up_vol + down_vol
            
            buy_pct = (up_vol / total * 100) if total > 0 else 50
            
            if buy_pct > 60:
                pressure = "BUYING"
            elif buy_pct < 40:
                pressure = "SELLING"
            else:
                pressure = "NEUTRAL"
            
            return {
                "zone": zone_name,
                "buying_pct": round(buy_pct, 1),
                "selling_pct": round(100 - buy_pct, 1),
                "pressure": pressure
            }
        
        # Overall today's pressure
        total_up = today_df[today_df['direction'] == 'UP']['Volume'].sum()
        total_down = today_df[today_df['direction'] == 'DOWN']['Volume'].sum()
        total_vol = total_up + total_down
        overall_buy_pct = (total_up / total_vol * 100) if total_vol > 0 else 50
        
        # VWAP comparison for pressure
        today_df['vwap'] = (today_df['Close'] * today_df['Volume']).cumsum() / today_df['Volume'].cumsum()
        current_price = today_df['Close'].iloc[-1]
        current_vwap = today_df['vwap'].iloc[-1]
        
        if current_price > current_vwap * 1.002:
            vwap_signal = "ABOVE_VWAP_BULLISH"
        elif current_price < current_vwap * 0.998:
            vwap_signal = "BELOW_VWAP_BEARISH"
        else:
            vwap_signal = "AT_VWAP_NEUTRAL"
        
        return {
            "indicator": "Intraday Pressure Analysis",
            "date": str(today_df.index[-1].date()),
            "zones": {
                "opening": analyze_zone(opening, "Opening (9:15-9:45)"),
                "midday": analyze_zone(midday, "Midday (11:00-14:00)"),
                "closing": analyze_zone(closing, "Closing (15:00-15:30)")
            },
            "overall": {
                "buying_pressure_pct": round(overall_buy_pct, 1),
                "selling_pressure_pct": round(100 - overall_buy_pct, 1),
                "dominant": "BUYING" if overall_buy_pct > 55 else "SELLING" if overall_buy_pct < 45 else "NEUTRAL"
            },
            "current_price": round(current_price, 2),
            "vwap": round(current_vwap, 2),
            "vwap_signal": vwap_signal,
            "interpretation": f"Today's dominant pressure: {'BUYING' if overall_buy_pct > 55 else 'SELLING' if overall_buy_pct < 45 else 'NEUTRAL'} "
                             f"({round(overall_buy_pct, 1)}% buy volume). Price is {vwap_signal.replace('_', ' ').lower()}."
        }
    
    def calculate_relative_volume(self) -> dict:
        """
        Calculate Relative Volume (RVOL) to detect unusual activity.
        
        RVOL > 2 indicates unusual volume (potential big moves)
        
        Returns:
            Relative volume analysis
        """
        if self.data is None or len(self.data) < 20:
            return {"error": "Insufficient data"}
        
        df = self.data.copy()
        
        # Average volume (20-day)
        avg_volume = df['Volume'].tail(20).mean()
        
        # Today's volume
        current_volume = df['Volume'].iloc[-1]
        
        # RVOL
        rvol = current_volume / avg_volume if avg_volume > 0 else 1
        
        # Interpretation
        if rvol > 3:
            activity = "EXTREMELY_HIGH"
            signal = "Major institutional activity likely"
        elif rvol > 2:
            activity = "VERY_HIGH"
            signal = "Significant unusual activity"
        elif rvol > 1.5:
            activity = "HIGH"
            signal = "Above average interest"
        elif rvol > 0.8:
            activity = "NORMAL"
            signal = "Normal trading activity"
        else:
            activity = "LOW"
            signal = "Below average interest - possible accumulation in quiet"
        
        # Volume trend (5-day)
        vol_5d = df['Volume'].tail(5).tolist()
        vol_trend = "INCREASING" if vol_5d[-1] > vol_5d[0] else "DECREASING"
        
        return {
            "indicator": "Relative Volume (RVOL)",
            "current_volume": int(current_volume),
            "avg_volume_20d": int(avg_volume),
            "rvol": round(rvol, 2),
            "activity_level": activity,
            "volume_trend_5d": vol_trend,
            "signal": signal,
            "interpretation": f"RVOL is {round(rvol, 2)}x average. {activity.replace('_', ' ')} activity. {signal}."
        }
    
    def get_comprehensive_pressure_report(self) -> dict:
        """
        Generate comprehensive buying/selling pressure report.
        
        Returns:
            Complete pressure analysis with all indicators
        """
        if not self.fetch_data():
            return {"error": f"Failed to fetch data for {self.symbol}"}
        
        # Calculate all indicators
        obv = self.calculate_obv()
        mfi = self.calculate_mfi()
        cmf = self.calculate_cmf()
        vpt = self.calculate_vpt()
        ad = self.calculate_accumulation_distribution()
        vol_pressure = self.calculate_volume_pressure()
        intraday = self.calculate_intraday_pressure()
        rvol = self.calculate_relative_volume()
        
        # Aggregate signals
        signals = []
        
        # OBV signal
        if 'pressure_signal' in obv:
            signals.append(1 if obv['pressure_signal'] == 'BUYING' else -1)
        
        # MFI signal
        if 'pressure' in mfi:
            if 'BUYING' in mfi['pressure']:
                signals.append(1)
            elif 'SELLING' in mfi['pressure']:
                signals.append(-1)
            else:
                signals.append(0)
        
        # CMF signal
        if 'pressure' in cmf:
            if 'BUYING' in cmf['pressure']:
                signals.append(1)
            elif 'SELLING' in cmf['pressure']:
                signals.append(-1)
            else:
                signals.append(0)
        
        # VPT signal
        if 'pressure' in vpt:
            signals.append(1 if vpt['pressure'] == 'BUYING' else -1)
        
        # A/D signal
        if 'pressure' in ad:
            signals.append(1 if ad['pressure'] == 'ACCUMULATION' else -1)
        
        # Volume pressure signal
        if 'dominant_pressure' in vol_pressure:
            if 'BUYING' in vol_pressure['dominant_pressure']:
                signals.append(1)
            elif 'SELLING' in vol_pressure['dominant_pressure']:
                signals.append(-1)
            else:
                signals.append(0)
        
        # Calculate overall score
        if signals:
            avg_signal = sum(signals) / len(signals)
            
            if avg_signal > 0.5:
                overall = "STRONG_BUYING_PRESSURE"
                confidence = "HIGH"
            elif avg_signal > 0.2:
                overall = "MODERATE_BUYING_PRESSURE"
                confidence = "MEDIUM"
            elif avg_signal > -0.2:
                overall = "NEUTRAL_PRESSURE"
                confidence = "LOW"
            elif avg_signal > -0.5:
                overall = "MODERATE_SELLING_PRESSURE"
                confidence = "MEDIUM"
            else:
                overall = "STRONG_SELLING_PRESSURE"
                confidence = "HIGH"
        else:
            overall = "UNKNOWN"
            confidence = "LOW"
            avg_signal = 0
        
        # Check for divergences
        divergences = []
        if obv.get('divergence') and obv['divergence'] != 'NONE':
            divergences.append(f"OBV: {obv['divergence']}")
        if ad.get('divergence') and ad['divergence'] != 'NONE':
            divergences.append(f"A/D: {ad['divergence']}")
        
        # Get stock info
        try:
            info = self.ticker.info
            company_name = info.get('shortName', self.symbol)
            current_price = info.get('currentPrice', self.data['Close'].iloc[-1])
        except Exception:
            company_name = self.symbol
            current_price = self.data['Close'].iloc[-1]
        
        return {
            "symbol": self.symbol,
            "company_name": company_name,
            "current_price": round(current_price, 2),
            "analysis_timestamp": datetime.now().isoformat(),
            "overall_assessment": {
                "pressure": overall,
                "confidence": confidence,
                "score": round(avg_signal, 2),  # -1 to +1 scale
                "bullish_indicators": sum(1 for s in signals if s > 0),
                "bearish_indicators": sum(1 for s in signals if s < 0),
                "neutral_indicators": sum(1 for s in signals if s == 0)
            },
            "divergence_warnings": divergences if divergences else ["No divergences detected"],
            "indicators": {
                "obv": obv,
                "mfi": mfi,
                "cmf": cmf,
                "vpt": vpt,
                "accumulation_distribution": ad,
                "volume_pressure": vol_pressure,
                "relative_volume": rvol
            },
            "intraday_analysis": intraday,
            "summary": self._generate_summary(overall, confidence, avg_signal, divergences, rvol, mfi, cmf)
        }
    
    def _generate_summary(self, overall: str, confidence: str, score: float, 
                         divergences: list, rvol: dict, mfi: dict, cmf: dict) -> str:
        """Generate human-readable summary."""
        
        summary = f"""
# BUYING/SELLING PRESSURE REPORT - {self.symbol}
**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}

---

## OVERALL VERDICT
**Pressure:** {overall.replace('_', ' ')}
**Confidence:** {confidence}
**Score:** {round(score, 2)} (Scale: -1.0 Selling to +1.0 Buying)

---

## KEY FINDINGS

### Money Flow Index (MFI)
- Current: {mfi.get('current_mfi', 'N/A')}
- Status: {mfi.get('pressure', 'N/A').replace('_', ' ')}
- {mfi.get('signal', '')}

### Chaikin Money Flow (CMF)
- Current: {cmf.get('current_cmf', 'N/A')}
- Status: {cmf.get('pressure', 'N/A').replace('_', ' ')}

### Relative Volume
- RVOL: {rvol.get('rvol', 'N/A')}x average
- Activity: {rvol.get('activity_level', 'N/A').replace('_', ' ')}

---

## DIVERGENCE ALERTS
{chr(10).join(['- ' + d for d in divergences]) if divergences else '- No price-volume divergences detected'}

---

## TRADING IMPLICATIONS

{'✅ **BULLISH BIAS**: Multiple indicators showing buying pressure. Look for dips to buy.' if score > 0.3 else ''}
{'❌ **BEARISH BIAS**: Multiple indicators showing selling pressure. Avoid fresh longs.' if score < -0.3 else ''}
{'⚖️ **NEUTRAL**: Mixed signals. Wait for clearer direction.' if -0.3 <= score <= 0.3 else ''}

**Risk Warning:** Always use stop losses. Pressure indicators work best with price action confirmation.
"""
        return summary


# Standalone functions for API endpoints
def analyze_pressure(symbol: str) -> dict:
    """
    Analyze buying/selling pressure for a stock.
    
    Args:
        symbol: Stock symbol
        
    Returns:
        Comprehensive pressure analysis
    """
    analyzer = PressureAnalyzer(symbol)
    return analyzer.get_comprehensive_pressure_report()


def get_pressure_summary(symbol: str) -> dict:
    """
    Get quick pressure summary for a stock.
    
    Args:
        symbol: Stock symbol
        
    Returns:
        Quick summary with key metrics
    """
    analyzer = PressureAnalyzer(symbol)
    if not analyzer.fetch_data():
        return {"error": f"Failed to fetch data for {symbol}"}
    
    mfi = analyzer.calculate_mfi()
    cmf = analyzer.calculate_cmf()
    vol = analyzer.calculate_volume_pressure()
    rvol = analyzer.calculate_relative_volume()
    
    return {
        "symbol": analyzer.symbol,
        "mfi": mfi.get('current_mfi'),
        "mfi_signal": mfi.get('pressure'),
        "cmf": cmf.get('current_cmf'),
        "cmf_signal": cmf.get('pressure'),
        "buying_pressure_pct": vol.get('buying_pressure_pct'),
        "rvol": rvol.get('rvol'),
        "dominant_pressure": vol.get('dominant_pressure')
    }
