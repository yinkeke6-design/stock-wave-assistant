# CSI index constituents and weights snapshot collector

Uses documented AkShare `index_stock_cons_csindex(symbol)` and `index_stock_cons_weight_csindex(symbol)` interfaces. Supply index codes such as `000300` in a text file. The collector retains provider `日期`, source records, per-index/feed statuses and SHA-256.

Important boundary: this is a provider snapshot collector, not a reconstruction of all past effective constituent changes. A current snapshot cannot prove historical membership/weights. Repeated scheduled snapshots and original index notices/effective-date evidence are needed for strict PIT. Empty responses are `empty_unverified`.
