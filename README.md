# 15-Second Pair Analyzer — Downloadable package

## What this does
- Search a currency pair (default EUR/USD)
- Connects to Twelve Data using your own API key and loads recent 1-minute history for context
- Displays trend, RSI, momentum, and a chart
- **Refuses to label a 15-second BUY/SELL from 1-minute data** (that would be a misleading probability)
- Can analyze a tick/1-second CSV for 15-second historical-pattern research, with BUY/SELL/WAIT gates (75% estimated rate, >=100 matches, and a 95% Wilson lower-bound filter)

No trade execution, no broker integration, no OTC feed integration. OTC prices can differ from regular forex.

## First-time setup
### Windows
1. Install Python 3.11+ from https://www.python.org/downloads/ (check “Add Python to PATH” during setup).
2. Extract this ZIP.
3. Double-click `start_windows.bat`. It installs the packages and launches the app in your browser.

### macOS
1. Install Python 3.11+ from https://www.python.org/downloads/
2. Extract the ZIP.
3. Open Terminal, `cd` into this folder, and run `./start_mac.command`. If macOS blocks it, right-click the file → Open.

## API key (for historical context)
Create a free personal account/API key with Twelve Data: https://twelvedata.com/
Paste the API key into the app's sidebar. Do not share your API key.
The free API is limited and may provide 1-minute candles; it is not sufficient to validate 15-second outcomes. WebSocket access to full forex streams has plan restrictions. Check provider plans and terms.

## 15-second data requirement
For actual historical 15-second outcome testing, the app needs tick data or 1-second prices from the same feed as the intended trading venue. The CSV must have columns like:

timestamp,close
2026-11-29T15:00:00Z,1.08340
2026-11-29T15:00:01Z,1.08342

Tick/1-second data is best. Upload it in the app's optional high-resolution section. This is not automated data acquisition yet; compatible data provider integration is a separate step.

## Start manually
```
python -m pip install -r requirements.txt
streamlit run app.py
```

## Important
A 75% historical hit rate is not a promise of 75% future wins. Overlapping 15-second outcomes, data-feed differences, OTC feed mismatch, payout, latency, spread, and selection bias can invalidate results. Paper test before risking money.
