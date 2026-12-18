# VHS Sprachtest watcher

Checks the Berlin VHS course search every 10 minutes for "Sprachtest zur Einbürgerung" dates
and sends a phone alert (ntfy) when a date is added, changes status (e.g. belegt → free) or disappears.
It only notifies; booking is done by hand.

Setup: add two repo secrets, `NTFY_TOPIC` (any hard-to-guess name) and `NOTIFY_EMAIL` (where alerts go),
then run the workflow once from the Actions tab. Alerts arrive by email from ntfy.sh; the ntfy app is optional.
