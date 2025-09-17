# pocketshopscripts branch

This branch (named `pocketshopscripts`) contains the following scripts copied from the working workspace:

- `card_processing_bot.py` — Discord bot that watches a channel for CSV uploads, converts to products.json, and invokes the lister.
- `EbayMTGCardLister.py` — Main eBay lister that builds inventory items, offers, and publishes listings.
- `csv_to_json_converter.py` — CSV converter used by the bot to produce products for the lister.
- `cost_to_value_search.py` — Utility to search for profitable MTG box set deals.

Notes on state:

- The code in this branch is a direct copy from the workspace and may contain hardcoded tokens or placeholders. Please review environment variables and sensitive data before running anything.
- `EbayMTGCardLister.py` expects environment variables for eBay policy IDs and OAuth token. The bot expects `DISCORD_BOT_TOKEN` in env or replaced in the script.
- The branch is intended for you to push from your local machine (where you have GitHub push access). I created a git bundle as a fallback if pushing from this environment fails.

How to use:
1. Review and update any secrets or tokens in the environment variables.
2. Create a virtualenv and install dependencies (requests, discord.py, selenium, webdriver-manager if using cost_to_value_search).

Example:
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

3. Run the bot or lister as needed.
