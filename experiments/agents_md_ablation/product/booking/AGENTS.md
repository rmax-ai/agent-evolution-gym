# Booking capability

Booking owns reservation state and overlap decisions. Treat intervals as half-open: adjacent bookings are valid and positive overlap is rejected. Read product and pricing contracts; do not write catalog, pricing, or billing state directly.

Preserve cancellation behavior and the policy version recorded on each reservation.

- Local tests: `make test`
- Consumer tests: `make consumer-test`
