# Daily job — 9:00am Sydney

The scheduled Claude Routine runs this, start to finish, each morning.

1. `cd asx200_vol && pip install -q -r requirements.txt`
2. `git pull` so `state/flag_history.json` is current.
3. `python run_daily.py`
   - Exit code 2 means no price data came back — outbound access to
     `query1.finance.yahoo.com` / `query2.finance.yahoo.com` is blocked.
     Report that and stop; do not write anything to Notion.
4. Read `output/notion_payload.json`.
5. For each entry in `new_flags`, create one page in the Notion database
   `ef14244a-972e-4ee0-9322-d98f52edb19f` with:

   | Notion property | Payload field |
   |---|---|
   | Ticker (title) | `code` |
   | Company | `name` |
   | Sector | `sector` |
   | Date Flagged | `date` |
   | Z Score | `z` |
   | Close | `close` |
   | 252d Mean | `mean252` |
   | 252d Std | `std252` |
   | Minus 1.5 Sigma Price | `band_minus_1_5` |
   | Cooldown Until | `suppressed_until` |
   | Status | `Active` |

   Page body: the OHLC for the day, how far below the band it closed
   (`pct_from_band`), and the previous day's z (`prev_z`) so the crossing is
   visible. Upload `chart_files[code]` into the Chart property when possible.

6. If `new_flags` is empty, write nothing to Notion.
7. Commit and push `output/asx200_volatility.xlsx`, `output/notion_payload.json`
   and `state/flag_history.json` to the working branch. The flag history **must**
   be pushed or the 30-day cooldown resets on the next run.
8. Report: number priced, new flags, names suppressed by cooldown, and any
   symbols that returned no data.

## Notes

- The screen reads the most recent completed session, so a 9:00am run reflects
  yesterday's close. That is intended.
- Cron is UTC. 9:00am Sydney is 23:00 UTC during AEST (Apr–Oct) and 22:00 UTC
  during AEDT (Oct–Apr) — the schedule needs a nudge at each DST changeover.
- Weekend runs re-read Friday's close. The cooldown stops that from producing
  duplicate Notion rows.
