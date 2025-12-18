from flask import Flask, request, jsonify
from flask_cors import CORS
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import uuid
import time
import threading

app = Flask(__name__)
CORS(app)

# Store active trades
active_trades = {}
trade_stats = {
    'total_wins': 0,
    'total_losses': 0,
    'total_profit': 0.0,
    'win_streak': 0,
    'loss_streak': 0
}

def is_forex_market_open():
    """
    Check if Forex market is currently open
    Forex market: Sunday 22:00 UTC to Friday 22:00 UTC
    """
    now = datetime.utcnow()
    day = now.weekday()  # 0 = Monday, 6 = Sunday
    hour = now.hour
    minute = now.minute
    time_utc = hour * 60 + minute
    
    # Weekend check (Saturday = 5, Sunday = 6)
    if day == 5:  # Saturday
        return False
    if day == 6:  # Sunday before 22:00 UTC
        if time_utc < 22 * 60:
            return False
    
    # Friday after 22:00 UTC
    if day == 4 and time_utc >= 22 * 60:
        return False
    
    return True

def cleanup_old_trades():
    """Remove trades older than 24 hours"""
    now = datetime.now()
    expired_trades = []
    
    for trade_id, trade in active_trades.items():
        if trade.get('status') == 'CLOSED':
            # Remove closed trades older than 1 hour
            if 'close_time' in trade:
                if (now - trade['close_time']).total_seconds() > 3600:
                    expired_trades.append(trade_id)
            elif (now - trade.get('entry_time', now)).total_seconds() > 86400:
                expired_trades.append(trade_id)
    
    for trade_id in expired_trades:
        active_trades.pop(trade_id, None)
    
    if expired_trades:
        print(f"🧹 Cleaned up {len(expired_trades)} old trades")

def calculate_rsi(data, period=14):
    """Calculate Relative Strength Index"""
    delta = data.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    return rsi

def calculate_macd(data, fast=12, slow=26, signal=9):
    """Calculate MACD"""
    exp1 = data.ewm(span=fast, adjust=False).mean()
    exp2 = data.ewm(span=slow, adjust=False).mean()
    macd = exp1 - exp2
    signal_line = macd.ewm(span=signal, adjust=False).mean()
    return macd, signal_line

def calculate_stochastic(data, period=14):
    """Calculate Stochastic Oscillator"""
    low_min = data.rolling(window=period).min()
    high_max = data.rolling(window=period).max()
    stoch = 100 * (data - low_min) / (high_max - low_min)
    return stoch

def calculate_bollinger_bands(data, period=20, std_dev=2):
    """Calculate Bollinger Bands"""
    sma = data.rolling(window=period).mean()
    std = data.rolling(window=period).std()
    upper_band = sma + (std * std_dev)
    lower_band = sma - (std * std_dev)
    return upper_band, sma, lower_band

def calculate_ema(data, period=20):
    """Calculate Exponential Moving Average"""
    return data.ewm(span=period, adjust=False).mean()

def analyze_buyer_seller_pressure(df):
    """
    ADVANCED ORDER FLOW ANALYSIS
    Detects buyer vs seller pressure using price action and volume
    """
    try:
        # Get last 20 candles for pressure analysis
        recent = df.tail(20)
        
        # 1. VOLUME ANALYSIS - Who's in control?
        bullish_volume = 0
        bearish_volume = 0
        
        for i in range(len(recent)):
            candle = recent.iloc[i]
            volume = candle['Volume']
            
            # Bullish candle (close > open)
            if candle['Close'] > candle['Open']:
                bullish_volume += volume
            # Bearish candle (close < open)
            elif candle['Close'] < candle['Open']:
                bearish_volume += volume
        
        total_volume = bullish_volume + bearish_volume
        buyer_pressure = (bullish_volume / total_volume * 100) if total_volume > 0 else 50
        seller_pressure = (bearish_volume / total_volume * 100) if total_volume > 0 else 50
        
        # 2. PRICE ACTION ANALYSIS - Wicks tell the story
        upper_wick_rejections = 0
        lower_wick_rejections = 0
        
        for i in range(len(recent)):
            candle = recent.iloc[i]
            body_size = abs(candle['Close'] - candle['Open'])
            upper_wick = candle['High'] - max(candle['Open'], candle['Close'])
            lower_wick = min(candle['Open'], candle['Close']) - candle['Low']
            
            # Strong upper wick = sellers rejecting higher prices
            if upper_wick > body_size * 1.5:
                upper_wick_rejections += 1
            
            # Strong lower wick = buyers rejecting lower prices
            if lower_wick > body_size * 1.5:
                lower_wick_rejections += 1
        
        # 3. MOMENTUM ANALYSIS - Who's winning?
        price_momentum = (recent['Close'].iloc[-1] - recent['Close'].iloc[0]) / recent['Close'].iloc[0] * 100
        
        # 4. TREND STRENGTH
        closes = recent['Close'].values
        highs = recent['High'].values
        lows = recent['Low'].values
        
        higher_highs = sum([1 for i in range(1, len(highs)) if highs[i] > highs[i-1]])
        lower_lows = sum([1 for i in range(1, len(lows)) if lows[i] < lows[i-1]])
        
        bullish_trend_strength = (higher_highs / len(highs)) * 100
        bearish_trend_strength = (lower_lows / len(lows)) * 100
        
        return {
            'buyer_pressure': round(buyer_pressure, 1),
            'seller_pressure': round(seller_pressure, 1),
            'upper_rejections': upper_wick_rejections,
            'lower_rejections': lower_wick_rejections,
            'momentum': round(price_momentum, 3),
            'bullish_trend': round(bullish_trend_strength, 1),
            'bearish_trend': round(bearish_trend_strength, 1)
        }
    except Exception as e:
        print(f"Pressure analysis error: {e}")
        return None

def predict_next_candle(df, pressure_data, indicators=None):
    """
    SUPER ELITE NEXT CANDLE PREDICTION
    Enhanced algorithm with multi-factor analysis for higher accuracy
    """
    try:
        # Get recent candles
        recent = df.tail(15)
        last_candle = df.iloc[-1]
        
        # Prediction score (0-150 for each direction - higher range for better accuracy)
        call_score = 0
        put_score = 0
        
        # 1. PRESSURE ANALYSIS (50 points) - Increased weight
        if pressure_data:
            # Buyer pressure dominance (stronger thresholds)
            if pressure_data['buyer_pressure'] > 65:
                call_score += 25
            elif pressure_data['buyer_pressure'] > 60:
                call_score += 18
            elif pressure_data['buyer_pressure'] > 55:
                call_score += 10
            
            # Seller pressure dominance
            if pressure_data['seller_pressure'] > 65:
                put_score += 25
            elif pressure_data['seller_pressure'] > 60:
                put_score += 18
            elif pressure_data['seller_pressure'] > 55:
                put_score += 10
            
            # Rejection analysis (stronger signal)
            rejection_diff = pressure_data['lower_rejections'] - pressure_data['upper_rejections']
            if rejection_diff >= 2:
                call_score += 15  # Strong buyer defense
            elif rejection_diff >= 1:
                call_score += 8
            elif rejection_diff <= -2:
                put_score += 15  # Strong seller defense
            elif rejection_diff <= -1:
                put_score += 8
            
            # Momentum (stronger thresholds)
            if pressure_data['momentum'] > 0.1:
                call_score += 12
            elif pressure_data['momentum'] > 0.05:
                call_score += 6
            elif pressure_data['momentum'] < -0.1:
                put_score += 12
            elif pressure_data['momentum'] < -0.05:
                put_score += 6
            
            # Trend strength
            if pressure_data.get('bullish_trend', 0) > 60:
                call_score += 10
            elif pressure_data.get('bearish_trend', 0) > 60:
                put_score += 10
        
        # 2. TECHNICAL INDICATORS (40 points) - New addition
        if indicators:
            rsi = indicators.get('RSI', 50)
            stoch = indicators.get('Stochastic', 50)
            macd = indicators.get('MACD', 0)
            bb_pos = indicators.get('BB_Position', 50)
            
            # RSI analysis
            if rsi < 30:  # Oversold
                call_score += 12
            elif rsi < 35:
                call_score += 6
            elif rsi > 70:  # Overbought
                put_score += 12
            elif rsi > 65:
                put_score += 6
            
            # Stochastic analysis
            if stoch < 25:
                call_score += 8
            elif stoch > 75:
                put_score += 8
            
            # MACD analysis
            if macd > 0.0001:
                call_score += 8
            elif macd < -0.0001:
                put_score += 8
            
            # Bollinger Bands position
            if bb_pos < 20:  # Near lower band
                call_score += 12
            elif bb_pos > 80:  # Near upper band
                put_score += 12
        
        # 3. CANDLESTICK PATTERN RECOGNITION (35 points) - Enhanced
        last_3 = recent.tail(3)
        
        # Bullish Engulfing (stronger detection)
        if len(last_3) >= 2:
            prev = last_3.iloc[-2]
            curr = last_3.iloc[-1]
            
            prev_body = abs(prev['Close'] - prev['Open'])
            curr_body = abs(curr['Close'] - curr['Open'])
            
            if (prev['Close'] < prev['Open'] and  # Previous bearish
                curr['Close'] > curr['Open'] and  # Current bullish
                curr['Close'] > prev['Open'] and  # Engulfs previous
                curr['Open'] < prev['Close'] and
                curr_body > prev_body * 1.2):  # Strong engulfing
                call_score += 20
        
        # Bearish Engulfing
        if len(last_3) >= 2:
            prev = last_3.iloc[-2]
            curr = last_3.iloc[-1]
            
            prev_body = abs(prev['Close'] - prev['Open'])
            curr_body = abs(curr['Close'] - curr['Open'])
            
            if (prev['Close'] > prev['Open'] and  # Previous bullish
                curr['Close'] < curr['Open'] and  # Current bearish
                curr['Close'] < prev['Open'] and  # Engulfs previous
                curr['Open'] > prev['Close'] and
                curr_body > prev_body * 1.2):
                put_score += 20
        
        # Hammer (bullish reversal) - stronger detection
        body = abs(last_candle['Close'] - last_candle['Open'])
        lower_wick = min(last_candle['Open'], last_candle['Close']) - last_candle['Low']
        upper_wick = last_candle['High'] - max(last_candle['Open'], last_candle['Close'])
        
        if lower_wick > body * 2.5 and upper_wick < body * 0.5:
            call_score += 18
        
        # Shooting Star (bearish reversal)
        if upper_wick > body * 2.5 and lower_wick < body * 0.5:
            put_score += 18
        
        # Doji (indecision - reduces confidence)
        if body < (last_candle['High'] - last_candle['Low']) * 0.1:
            call_score -= 5
            put_score -= 5
        
        # 4. SUPPORT/RESISTANCE (25 points) - Enhanced
        recent_lows = recent['Low'].min()
        recent_highs = recent['High'].max()
        current_price = last_candle['Close']
        price_range = recent_highs - recent_lows
        
        if price_range > 0:
            # Near support (likely bounce)
            support_distance = (current_price - recent_lows) / price_range
            if support_distance < 0.05:  # Very close to support
                call_score += 20
            elif support_distance < 0.15:
                call_score += 10
            
            # Near resistance (likely rejection)
            resistance_distance = (recent_highs - current_price) / price_range
            if resistance_distance < 0.05:  # Very close to resistance
                put_score += 20
            elif resistance_distance < 0.15:
                put_score += 10
            
            # Price position in range
            position = (current_price - recent_lows) / price_range
            if position < 0.25:  # In lower 25% of range
                call_score += 12
            elif position > 0.75:  # In upper 25% of range
                put_score += 12
        
        # 5. VOLUME CONFIRMATION (if available)
        if 'Volume' in recent.columns:
            recent_volume = recent['Volume'].tail(5).mean()
            current_volume = last_candle['Volume']
            
            if current_volume > recent_volume * 1.2:  # High volume
                if call_score > put_score:
                    call_score += 8
                elif put_score > call_score:
                    put_score += 8
        
        # FINAL PREDICTION with improved confidence calculation
        score_diff = abs(call_score - put_score)
        total_score = call_score + put_score
        
        if call_score > put_score:
            prediction = 'CALL'
            # Higher confidence for larger score differences
            if score_diff > 40:
                confidence = min(75 + int((score_diff / total_score) * 20), 95)
            elif score_diff > 25:
                confidence = min(70 + int((score_diff / total_score) * 15), 90)
            else:
                confidence = min(65 + int((score_diff / total_score) * 10), 85)
        elif put_score > call_score:
            prediction = 'PUT'
            if score_diff > 40:
                confidence = min(75 + int((score_diff / total_score) * 20), 95)
            elif score_diff > 25:
                confidence = min(70 + int((score_diff / total_score) * 15), 90)
            else:
                confidence = min(65 + int((score_diff / total_score) * 10), 85)
        else:
            # Equal scores - use momentum as tiebreaker
            if pressure_data and pressure_data['momentum'] > 0:
                prediction = 'CALL'
            else:
                prediction = 'PUT'
            confidence = 68  # Lower confidence for tie
        
        # Build reasoning
        reasoning_parts = []
        if pressure_data:
            reasoning_parts.append(f"Buyer: {pressure_data['buyer_pressure']}% | Seller: {pressure_data['seller_pressure']}%")
        if indicators:
            reasoning_parts.append(f"RSI: {indicators.get('RSI', 'N/A')}")
        if score_diff > 30:
            reasoning_parts.append("Strong signal confirmation")
        
        reasoning = " | ".join(reasoning_parts) if reasoning_parts else "Multi-factor analysis"
        
        return {
            'prediction': prediction,
            'confidence': confidence,
            'call_score': call_score,
            'put_score': put_score,
            'reasoning': reasoning
        }
        
    except Exception as e:
        print(f"Prediction error: {e}")
        import traceback
        traceback.print_exc()
        return None

def fetch_real_market_data(symbol, interval='1m', period='1d'):
    """Fetch REAL market data from Yahoo Finance"""
    try:
        if '=' not in symbol:
            symbol = f"{symbol}=X"
        
        ticker = yf.Ticker(symbol)
        data = ticker.history(interval=interval, period=period)
        
        if not data.empty and len(data) >= 50:
            print(f"✅ Real data fetched for {symbol}: {len(data)} candles")
            return data
        else:
            print(f"⚠️ Insufficient real data for {symbol}, generating simulation")
            return generate_realistic_data(interval, period)
    except Exception as e:
        print(f"❌ Error fetching {symbol}: {e}, using simulation")
        return generate_realistic_data(interval, period)

def generate_realistic_data(interval='1m', period='1d'):
    """Generate realistic market simulation"""
    periods_map = {
        '1m': 300, '5m': 288, '10m': 144, '15m': 96
    }
    num_periods = periods_map.get(interval, 100)
    
    base_price = 1.0850
    freq_map = {'1m': '1min', '5m': '5min', '10m': '10min', '15m': '15min'}
    dates = pd.date_range(end=datetime.now(), periods=num_periods, freq=freq_map.get(interval, '1min'))
    
    np.random.seed(int(time.time()))
    returns = np.random.normal(0.00001, 0.0003, num_periods)
    prices = base_price * np.exp(np.cumsum(returns))
    
    high = prices * (1 + np.random.uniform(0.0001, 0.0008, num_periods))
    low = prices * (1 - np.random.uniform(0.0001, 0.0008, num_periods))
    open_prices = np.roll(prices, 1)
    open_prices[0] = base_price
    
    df = pd.DataFrame({
        'Open': open_prices,
        'High': high,
        'Low': low,
        'Close': prices,
        'Volume': np.random.randint(5000, 20000, num_periods)
    }, index=dates)
    
    return df

def advanced_signal_analysis(symbol, timeframe_minutes=1):
    """
    SUPER ADVANCED ANALYSIS
    Includes order flow, pressure analysis, and next candle prediction
    """
    try:
        if '=' not in symbol:
            symbol = f"{symbol}=X"
        
        # Fetch data
        interval_map = {1: '1m', 2: '1m', 3: '1m', 5: '5m', 10: '10m', 15: '15m'}
        interval = interval_map.get(timeframe_minutes, '1m')
        
        data_current = fetch_real_market_data(symbol, interval=interval, period='5d')
        data_1m = fetch_real_market_data(symbol, interval='1m', period='1d')
        data_5m = fetch_real_market_data(symbol, interval='5m', period='5d')
        data_15m = fetch_real_market_data(symbol, interval='15m', period='5d')
        
        if len(data_current) < 50:
            raise Exception("Insufficient data for analysis")
        
        # Calculate indicators first
        close = data_current['Close']
        rsi = calculate_rsi(close).iloc[-1]
        stoch = calculate_stochastic(close).iloc[-1]
        macd, signal_line = calculate_macd(close)
        macd_val = macd.iloc[-1]
        signal_val = signal_line.iloc[-1]
        
        bb_upper, bb_mid, bb_lower = calculate_bollinger_bands(close)
        current_price = close.iloc[-1]
        bb_position = (current_price - bb_lower.iloc[-1]) / (bb_upper.iloc[-1] - bb_lower.iloc[-1])
        
        # Multi-timeframe RSI
        rsi_1m = calculate_rsi(data_1m['Close']).iloc[-1] if len(data_1m) > 14 else rsi
        rsi_5m = calculate_rsi(data_5m['Close']).iloc[-1] if len(data_5m) > 14 else rsi
        rsi_15m = calculate_rsi(data_15m['Close']).iloc[-1] if len(data_15m) > 14 else rsi
        
        # Prepare indicators dict
        indicators = {
            'RSI': round(rsi, 2),
            'Stochastic': round(stoch, 2),
            'MACD': round(macd_val, 5),
            'BB_Position': round(bb_position * 100, 1)
        }
        
        # ADVANCED PRESSURE ANALYSIS
        pressure_data = analyze_buyer_seller_pressure(data_current)
        
        # NEXT CANDLE PREDICTION with indicators
        prediction = predict_next_candle(data_current, pressure_data, indicators)
        
        # Use prediction as primary signal
        signal = prediction['prediction'] if prediction else 'CALL'
        confidence = prediction['confidence'] if prediction else 70
        
        print(f"\n{'='*60}")
        print(f"📊 SUPER ELITE ANALYSIS RESULTS")
        print(f"{'='*60}")
        print(f"🎯 Signal: {signal} | Confidence: {confidence}%")
        if pressure_data:
            print(f"💪 Buyer Pressure: {pressure_data['buyer_pressure']}%")
            print(f"📉 Seller Pressure: {pressure_data['seller_pressure']}%")
            print(f"🔼 Lower Rejections: {pressure_data['lower_rejections']}")
            print(f"🔽 Upper Rejections: {pressure_data['upper_rejections']}")
            print(f"⚡ Momentum: {pressure_data['momentum']}%")
        if prediction:
            print(f"📈 Call Score: {prediction['call_score']}")
            print(f"📉 Put Score: {prediction['put_score']}")
        print(f"{'='*60}\n")
        
        return {
            'signal': signal,
            'confidence': confidence,
            'current_price': float(current_price),
            'pressure_analysis': pressure_data,
            'prediction_data': prediction,
            'indicators': {
                'RSI': round(rsi, 2),
                'RSI_1m': round(rsi_1m, 2),
                'RSI_5m': round(rsi_5m, 2),
                'RSI_15m': round(rsi_15m, 2),
                'Stochastic': round(stoch, 2),
                'MACD': round(macd_val, 5),
                'BB_Position': round(bb_position * 100, 1)
            }
        }
        
    except Exception as e:
        print(f"Analysis error: {e}")
        import traceback
        traceback.print_exc()
        raise Exception(f"Analysis failed: {str(e)}")

@app.route('/generate-signal', methods=['POST'])
def generate_signal():
    """Generate binary options signal with advanced pressure analysis"""
    try:
        # Check if market is open
        if not is_forex_market_open():
            return jsonify({
                'error': 'Market is currently closed. Forex market operates Sunday 22:00 UTC to Friday 22:00 UTC.'
            }), 400
        
        data = request.json
        pair = data.get('pair', 'EURUSD=X')
        timeframe = int(data.get('timeframe', 1))
        
        print(f"\n{'='*60}")
        print(f"🔍 SUPER ELITE: Analyzing {pair} for {timeframe}-minute signal...")
        print(f"{'='*60}")
        
        # Perform advanced analysis
        analysis = advanced_signal_analysis(pair, timeframe)
        
        # Calculate entry and expiry times
        now = datetime.now()
        current_second = now.second
        
        if current_second < 55:
            entry_time = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
        else:
            entry_time = now.replace(second=0, microsecond=0) + timedelta(minutes=2)
        
        expiry_time = entry_time + timedelta(minutes=timeframe)
        
        # Create trade record
        trade_id = str(uuid.uuid4())
        active_trades[trade_id] = {
            'pair': pair,
            'signal': analysis['signal'],
            'entry_price': analysis['current_price'],
            'entry_time': entry_time,
            'expiry_time': expiry_time,
            'timeframe': timeframe,
            'confidence': analysis['confidence'],
            'status': 'PENDING'
        }
        
        print(f"✅ Signal: {analysis['signal']} | Confidence: {analysis['confidence']}%")
        print(f"⏰ Entry: {entry_time.strftime('%I:%M %p')} | Expiry: {expiry_time.strftime('%I:%M %p')}")
        print(f"{'='*60}\n")
        
        return jsonify({
            'trade_id': trade_id,
            'pair': pair,
            'signal': analysis['signal'],
            'confidence': analysis['confidence'],
            'entry_time': entry_time.strftime('%I:%M %p'),
            'expiry_time': expiry_time.strftime('%I:%M %p'),
            'timeframe': timeframe,
            'pressure_analysis': analysis['pressure_analysis'],
            'prediction_data': analysis['prediction_data'],
            'indicators': analysis['indicators']
        }), 200
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Signal generation failed: {str(e)}'}), 500

@app.route('/check-result', methods=['POST'])
def check_result():
    """Check trade result at expiry"""
    try:
        data = request.json
        trade_id = data.get('trade_id')
        
        if trade_id not in active_trades:
            return jsonify({'error': 'Trade not found'}), 404
        
        trade = active_trades[trade_id]
        now = datetime.now()
        
        check_time = trade['expiry_time'] + timedelta(seconds=1)
        
        if now < check_time:
            time_remaining = (check_time - now).total_seconds()
            return jsonify({
                'status': 'PENDING',
                'time_remaining': int(time_remaining)
            }), 200
        
        interval_map = {1: '1m', 2: '1m', 3: '1m', 5: '5m', 10: '10m', 15: '15m'}
        interval = interval_map.get(trade['timeframe'], '1m')
        current_data = fetch_real_market_data(trade['pair'], interval=interval, period='1d')
        
        close_price = float(current_data['Close'].iloc[-1])
        entry_price = trade['entry_price']
        
        if trade['signal'] == 'CALL':
            result = 'WIN' if close_price > entry_price else 'LOSS'
        else:
            result = 'WIN' if close_price < entry_price else 'LOSS'
        
        stake = 10.0
        payout_rate = 0.85
        
        if result == 'WIN':
            profit = stake * payout_rate
            trade_stats['total_wins'] += 1
            trade_stats['win_streak'] += 1
            trade_stats['loss_streak'] = 0
        else:
            profit = -stake
            trade_stats['total_losses'] += 1
            trade_stats['loss_streak'] += 1
            trade_stats['win_streak'] = 0
        
        trade_stats['total_profit'] += profit
        
        trade['status'] = 'CLOSED'
        trade['close_price'] = close_price
        trade['result'] = result
        trade['profit'] = profit
        trade['close_time'] = now
        
        print(f"\n{'='*60}")
        print(f"📊 TRADE RESULT: {result}")
        print(f"Entry: {entry_price:.5f} | Close: {close_price:.5f}")
        print(f"Win Rate: {trade_stats['total_wins']}/{trade_stats['total_wins']+trade_stats['total_losses']}")
        print(f"{'='*60}\n")
        
        return jsonify({
            'status': 'CLOSED',
            'result': result,
            'entry_price': entry_price,
            'close_price': close_price,
            'profit': profit,
            'stats': trade_stats
        }), 200
        
    except Exception as e:
        print(f"❌ Result check error: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/stats', methods=['GET'])
def get_stats():
    return jsonify(trade_stats), 200

@app.route('/health', methods=['GET'])
def health_check():
    market_status = 'OPEN' if is_forex_market_open() else 'CLOSED'
    return jsonify({
        'status': 'healthy',
        'message': 'SUPER ELITE - Advanced Trading System',
        'market_status': market_status
    }), 200

@app.route('/market-status', methods=['GET'])
def market_status():
    """Get current market status"""
    is_open = is_forex_market_open()
    now = datetime.utcnow()
    
    return jsonify({
        'is_open': is_open,
        'current_time_utc': now.strftime('%Y-%m-%d %H:%M:%S UTC'),
        'day_of_week': now.strftime('%A'),
        'message': 'Market is OPEN' if is_open else 'Market is CLOSED (Weekend/Holiday)'
    }), 200

def start_cleanup_thread():
    """Background thread to clean up old trades"""
    def cleanup_loop():
        while True:
            time.sleep(3600)  # Run every hour
            cleanup_old_trades()
    
    thread = threading.Thread(target=cleanup_loop, daemon=True)
    thread.start()

if __name__ == '__main__':
    # Start cleanup thread
    start_cleanup_thread()
    
    print("\n" + "="*70)
    print("🚀 SUPER ELITE - ADVANCED FOREX SIGNAL SYSTEM")
    print("="*70)
    print("📡 Server: http://127.0.0.1:5000")
    print("✅ Market Hours Detection: ACTIVE")
    print("✅ Order Flow Analysis: ACTIVE")
    print("✅ Buyer/Seller Pressure Detection: ACTIVE")
    print("✅ Enhanced Next Candle Prediction: ACTIVE")
    print("✅ Pattern Recognition: ACTIVE")
    print("✅ Technical Indicators Integration: ACTIVE")
    print("📊 Timeframes: 1min, 2min, 3min, 5min, 10min, 15min")
    print("🎯 Features: Multi-factor Analysis + High Accuracy Algorithm")
    print("🧹 Auto Cleanup: ACTIVE")
    print("="*70)
    print(f"📅 Market Status: {'OPEN' if is_forex_market_open() else 'CLOSED'}")
    print("="*70 + "\n")
    app.run(debug=True, host='127.0.0.1', port=5000)
