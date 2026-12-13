# Example evidence

The patch adds an executable regression test to the booking capability. It
uses a fresh SQLite database, proves that `[10:00, 11:00)` and `[11:00, 12:00)`
both succeed, and proves that a request beginning at `10:59` fails with the
stable `booking.overlap` error.

Replay with:

```sh
git apply --check examples/adjacent-bookings/patch.diff
git apply examples/adjacent-bookings/patch.diff
uv run python3 -m unittest discover -s product/tests -v
```
