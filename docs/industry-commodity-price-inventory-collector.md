# Industry commodity price and inventory collector

Collects three documented source families: daily futures spot/basis (`futures_spot_price`), SHFE warehouse receipts (`futures_shfe_warehouse_receipt`), and commodity spot-price history (`futures_spot_sys`, 100ppi) for a configured commodity list.

This is a partial industry supply-demand evidence subset only. It does not establish complete industry inventory across exchanges, capacity, utilization, production costs or profit pools. Provider history and first-public timestamps require verification; strict PIT remains false. DCE warehouse receipt endpoint is currently reported as blocked by anti-scraping in AkShare docs.
