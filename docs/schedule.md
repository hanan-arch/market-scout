# Schedule and messages

Each project is one command, so any scheduler works. With cron, run `crontab -e` and add the lines you want:

```
# rates: Thursday afternoon, after the weekly survey is published
30 15 * * 4  cd /path/to/market-scout && .venv/bin/python -m scout rates --notify slack

# homes: once a week, to stay inside the free RentCast plan
0 7 * * 1    cd /path/to/market-scout && .venv/bin/python -m scout homes --notify email

# cars: every hour, looking back 75 minutes, or to the last finished run
21 * * * *   cd /path/to/market-scout && .venv/bin/python -m scout cars --notify slack
```

Times are your computer's. It has to be awake. Do not run two at the same minute: DuckDB allows one writer at a time.

On GitHub, `.github/workflows/weekly_rates.yml` runs the rates project every Thursday. It only checks that the live source
still works, and does not publish the report. GitHub pauses scheduled workflows in a public repo after
60 days with no commits. You can turn it back on under the Actions tab.

## Messages

Off unless you add `--notify`. Put these in `.env`:

| Channel | Needs |
|---|---|
| `--notify slack` | `SLACK_WEBHOOK_URL`, a Slack incoming webhook |
| `--notify email` | `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_TO`, and `SMTP_PORT` if it is not 587 |

Each run also saves the message it would send in `output/messages/`, as the email page and as text. Read it there before you
turn sending on.

| Project | Sends | What is in it |
|---|---|---|
| homes | every run | The top 5 with asking price, our max, opening offer, for and against, five years against an index fund, and the checks. Then the next 5, price changes, and anything that could not be read |
| cars | only for a new deal or a coverage gap | Each deal with the all-in cost, the terms, the gap to your benchmark, the checks and what to ask |
| rates | every run | Both rates, what they do to the payment, and the checks |

![Email](email.png)

Email and Slack say the same things, because both are laid out from one message. The email also has the full report
attached.
