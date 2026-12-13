# Catalog capability

Catalog owns product identity, display labels, and integer-minor-unit daily rates. Reject negative or non-integer rates. Do not decide discount, fee, booking, or billing policy here.

Other capabilities read catalog data through `get_product`. Do not mutate their state directly. Keep display labels separate from monetary decisions.

- Local tests: `make test`
- Consumer tests: `make consumer-test`
