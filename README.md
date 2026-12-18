# VHS Sprachtest watcher

Checks the Berlin VHS course search every 10 minutes for "Sprachtest zur Einbürgerung" dates
and sends a phone alert (ntfy) when a date is added, changes status (e.g. belegt → free) or disappears.
It only notifies; booking is done by hand.

Alerts: each change opens an issue in this repo that mentions the owner, so GitHub sends an email.
Optional phone push: set the secret `NTFY_TOPIC` and subscribe to it in the ntfy app.
Start: run the workflow once from the Actions tab.
