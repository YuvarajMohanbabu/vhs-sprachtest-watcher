# VHS Sprachtest watcher

Checks the Berlin VHS course search about once a minute (06:00-19:00 Berlin) for
"Sprachtest zur Einbürgerung" dates.

- **Alert**: when a date has free places, a GitHub issue mentions the owner (GitHub emails it)
  and, with the secret `NTFY_TOPIC`, a phone push goes out via ntfy.
- **Auto-booking**: with the secrets `VHS_EMAIL_WIFE`/`VHS_PASSWORD_WIFE` and
  `VHS_EMAIL_ME`/`VHS_PASSWORD_ME`, each person is booked once, wife first, on the earliest date
  with a free place between 16.02.2027 and 30.04.2027 (`BOOK_FROM`/`BOOK_TO` in `watcher.py`).
  Every attempt opens an issue `AUTO-BOOKING <who>: <result> ...`; a `booked` or `unclear` issue
  stops further bookings for that person. Delete a person's password secret to switch it off.
- **Practice**: Actions -> watch -> Run workflow -> tick *booking_check*. Walks basket, checkout and
  login with a full date for both logins, then empties the basket. Books nothing.
- Each run checks for 14 minutes, then starts the next run; GitHub's hourly timer is only a backup.
