MarketMind MT5 connector — read-only
====================================

What it is
  A small program for your Windows PC. It reads your MetaTrader 5 account (balance, equity,
  open positions, orders, recent deals) every minute and sends the numbers to MarketMind.
  It never places or closes trades, and it never sees your MT5 password.

Setup (one time)
  1. Install Python 3.12 (64-bit) from python.org. During install tick "Add python.exe to PATH".
  2. Open MetaTrader 5 and log in to the account you added in MarketMind (demo or real must match).
  3. Unzip this folder somewhere, e.g. Documents\MarketMind Connector.
  4. Double-click run_connector.bat.
  5. Paste the connector code from MarketMind -> Connections (starts with mmc_). Press Enter.

Daily use
  Keep MT5 open and leave the black connector window running. If you close it, MarketMind
  shows your MT5 data as "old" until you start it again.

Several MT5 accounts?
  Make one connection per account in MarketMind and use a separate copy of this folder for each,
  with each terminal logged into its own account. If you have more than one MT5 installed, add
  "terminal_path": "C:\\Program Files\\...\\terminal64.exe" to connector_config.json.

Lost or leaked code?
  On the Connections page press "New connector code". The old code stops working at once.
  Then delete connector_config.json here and run run_connector.bat again.
