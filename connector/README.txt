MarketMind MT5 connector (version 2)
====================================

What it is
  A small program for your Windows PC. Every minute it reads your MetaTrader 5 account (balance,
  equity, open positions, orders, recent deals) and sends the numbers to MarketMind. That check-in
  is also MarketMind's safety watcher: if it stops, real-money and automatic trading pause.
  It never sees your MT5 password and never moves money in or out.

Trading (only if you allow it)
  The first time it starts, it asks "Allow trading?". Type YES only if you want this PC to place
  the trades YOU approve in MarketMind. Anything else keeps it read-only. To change your answer
  later, edit "allow_trading" in connector_config.json (true or false) and restart it.
  When trading is allowed:
    - every order goes to MT5 with its stop-loss and target attached;
    - after the fill it checks the stop-loss is really on the position, and closes the trade at
      once if it can't be set;
    - it refuses trades when the price moved too far since you approved, or when the smallest
      MT5 size (0.01 lot) would risk more than your limit;
    - it only ever touches positions MarketMind opened (marked with its own number, 707007).
  MT5's "Algo Trading" button must be switched on too, and in MarketMind you switch trading on
  for the account (demo), or unlock real money with the checklist on the Trading page.

Setup (one time)
  1. Install Python 3.12 (64-bit) from python.org. During install tick "Add python.exe to PATH".
  2. Open MetaTrader 5 and log in to the account you added in MarketMind (demo or real must match).
  3. Unzip this folder somewhere, e.g. Documents\MarketMind Connector.
  4. Double-click run_connector.bat.
  5. Paste the connector code from MarketMind -> Connections (starts with mmc_). Press Enter.
  6. Answer the "Allow trading?" question.

Updating from version 1
  Unzip this folder over the old one (keep connector_config.json). It asks the trading question once.

Daily use
  Keep MT5 open and leave the black connector window running. If you close it, MarketMind
  shows your MT5 data as "old" and pauses real-money and automatic trading.

Several MT5 accounts?
  Make one connection per account in MarketMind and use a separate copy of this folder for each,
  with each terminal logged into its own account. If you have more than one MT5 installed, add
  "terminal_path": "C:\\Program Files\\...\\terminal64.exe" to connector_config.json.

Lost or leaked code?
  On the Connections page press "New connector code". The old code stops working at once.
  Then delete connector_config.json here and run run_connector.bat again.
