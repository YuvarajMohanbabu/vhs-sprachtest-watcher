# VHS Sprachtest watcher

Checks the Berlin VHS course search about once a minute (each run loops for 14 minutes; a new run starts every 10) for "Sprachtest zur Einbürgerung" dates
and sends a phone alert (ntfy) when a date has free places (a new open date, or a full date that opens up).
It only notifies; booking is done by hand.

Alerts: each change opens an issue in this repo that mentions the owner, so GitHub sends an email.
Optional phone push: set the secret `NTFY_TOPIC` and subscribe to it in the ntfy app.
Start: run the workflow once from the Actions tab.
