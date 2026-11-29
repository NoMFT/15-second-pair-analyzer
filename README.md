# FX signal lab
Upload app.py and requirements.txt to GitHub root; set Streamlit main file to app.py. Start Synthetic demo first. Settings > Secrets accepts:
```toml
TWELVE_DATA_API_KEY = "your key"
OTCHARTS_API_KEY = "your key"
```
Never commit secrets. One selected pair at a time; reset to switch. Live providers require streaming entitlement; OTCharts Lite choose Pocket Option book. 35 consecutive completed bars needed (up to 35 minutes for 60s). No historical warmup. Close browser or stop to end session; stream errors require restart. Demo is random synthetic data, not evidence of profitability. No real orders. Paper settlement is approximate and not broker-verified. Live API not tested with credentials. No persistent trade history beyond session. Not a guaranteed profitable strategy.