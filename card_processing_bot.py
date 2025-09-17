import discord
import os
import csv
import json
import requests
import asyncio
import io

# --- Import logic from your existing scripts ---
# We will assume your other scripts can be imported.
# This might require minor adjustments to them (e.g., ensuring they don't run code automatically when imported).
from EbayMTGCardLister import main as run_ebay_lister, fetch_scryfall_data
from EbayMTGCardLister import save_token
from csv_to_json_converter import process_csv_content

# --- Configuration ---
# IMPORTANT: Do NOT commit your bot token to source control.
# Set your Discord bot token in an environment variable named `DISCORD_BOT_TOKEN`.
# Example (PowerShell): $env:DISCORD_BOT_TOKEN = "your_token_here"
# The default below is a placeholder so the script won't accidentally run with a real token.
DISCORD_BOT_TOKEN = os.getenv('DISCORD_BOT_TOKEN', 'YOUR_DISCORD_BOT_TOKEN')
# The channel the bot will listen for CSV uploads in.
LISTEN_CHANNEL_NAME = "datadump"
# The channel where the bot will post results and the bulk CSV.
RESULTS_CHANNEL_NAME = "results"
ALERTS_CHANNEL_NAME = "alerts"
PRICE_THRESHOLD = 1.00

# --- Bot Setup ---
intents = discord.Intents.default()
intents.messages = True
intents.message_content = True
client = discord.Client(intents=intents)

async def send_status(channel, message):
    """Sends a status update to the specified channel."""
    print(f"[STATUS] {message}")
    await channel.send(f":robot: {message}")

@client.event
async def on_ready():
    print(f"Logged in as {client.user}")
    print(f"Listening for CSVs in channel: #{LISTEN_CHANNEL_NAME}")
    print(f"Posting results in channel: #{RESULTS_CHANNEL_NAME}")

@client.event
async def on_message(message):
    if message.author == client.user:
        return

    # Simple ping command for health checks
    if message.content.strip().lower() == "!ping":
        try:
            await message.channel.send("pong")
        except Exception:
            # ignore send errors
            pass
        return

    # Check if the message is in the correct channel and has a CSV attachment
    if message.channel.name == LISTEN_CHANNEL_NAME and message.attachments:
        attachment = message.attachments[0]
        if attachment.filename.lower().endswith('.csv'):
            # Find the results channel
            results_channel = discord.utils.get(message.guild.channels, name=RESULTS_CHANNEL_NAME)
            if not results_channel:
                await message.channel.send(f"Error: Cannot find results channel `#{RESULTS_CHANNEL_NAME}`. Please create it.")
                return

            await send_status(results_channel, f"New file detected: `{attachment.filename}`. Starting processing...")
            
            try:
                # Download CSV content
                csv_content_bytes = await attachment.read()
                csv_content_text = csv_content_bytes.decode('utf-8')
                
                # Use your existing CSV processor to get a list of card names
                # We assume process_csv_file takes the CSV text and returns a list of dicts like [{'name': 'Card Name'}, ...]
                card_list = process_csv_content(io.StringIO(csv_content_text))

                high_value_cards = []
                low_value_cards = []

                await send_status(results_channel, f"Checking prices for {len(card_list)} cards. This may take a moment...")

                # Process each card to check its price
                def normalize_grade(g: str) -> str:
                    if not g:
                        return "NM"
                    s = g.strip().lower()
                    if s in ("nm", "near mint", "near_mint", "mint"):
                        return "NM"
                    if s in ("ex", "excellent", "lp", "lightly played", "lightly_played"):
                        return "EX"
                    if s in ("vg", "very good", "moderately played", "mp", "moderately_played"):
                        return "VG"
                    if s in ("p", "poor", "heavily played", "hp", "heavily_played"):
                        return "P"
                    # Support damaged synonyms so the bot will produce 'DAMAGED' which the lister now maps to FOR_PARTS_OR_NOT_WORKING
                    if s in ("damaged", "dmg", "for parts", "for_parts", "for_parts_or_not_working", "parts"):
                        return "DAMAGED"
                    # Fallback: take first two characters uppercase if it looks like NM/EX/VG/P
                    s2 = s.replace(" ", "")[:2].upper()
                    if s2 in ("NM", "EX", "VG", "P"):
                        return s2
                    return "NM"

                for i, card in enumerate(card_list):
                    card_name = card.get("name")
                    if not card_name:
                        continue

                    await send_status(results_channel, f"Checking ({i+1}/{len(card_list)}): {card_name}...")
                    
                    # Use the function from your eBay lister to get Scryfall data
                    scryfall_data = fetch_scryfall_data(card_name)
                    await asyncio.sleep(0.1) # Be kind to the Scryfall API

                    if scryfall_data:
                        price_str = scryfall_data.get('prices', {}).get('usd', '0')
                        price = float(price_str) if price_str else 0.0

                        card_info_for_output = {
                            "name": scryfall_data.get("name"),
                            "set": scryfall_data.get("set_name"),
                            "price": price,
                            "grade": normalize_grade(card.get("grade", "NM"))
                        }

                        if price >= PRICE_THRESHOLD:
                            high_value_cards.append(card_info_for_output)
                        else:
                            low_value_cards.append(card_info_for_output)
                    else:
                        await send_status(results_channel, f"⚠️ Could not find price data for `{card_name}`. Skipping.")

                # --- Handle High-Value Cards ---
                if high_value_cards:
                    await send_status(results_channel, f"Found {len(high_value_cards)} cards valued at ${PRICE_THRESHOLD} or more. Creating `products.json` for eBay listing.")
                    
                    # Create the products.json file expected by the eBay lister
                    with open("products.json", "w") as f:
                        json.dump(high_value_cards, f, indent=2)
                    
                    await send_status(results_channel, "Handing off to the eBay lister script...")
                    
                    # Capture the output from the lister script to post it to Discord
                    lister_output_capture = io.StringIO()
                    import sys
                    original_stdout = sys.stdout
                    sys.stdout = lister_output_capture
                    
                    try:
                        run_ebay_lister()
                    finally:
                        sys.stdout = original_stdout # Restore stdout
                    
                    lister_output = lister_output_capture.getvalue()
                    
                    # Send the lister's output to Discord
                    await send_status(results_channel, "--- eBay Lister Output ---")
                    if len(lister_output) > 1950:
                        for chunk in [lister_output[i:i+1950] for i in range(0, len(lister_output), 1950)]:
                            await results_channel.send(f"```
{chunk}
```")
                    else:
                        await results_channel.send(f"```
{lister_output}
```")
                    await send_status(results_channel, "--- End eBay Lister Output ---")

                    # If the lister output contains authentication errors, leave a hint for admins
                    lower_out = lister_output.lower()
                    auth_signals = ["401", "unauthorized", "invalid token", "token expired", "authentication failed"]
                    if any(sig in lower_out for sig in auth_signals):
                        hint = (
                            "It looks like the eBay OAuth token may be invalid or expired. "
                            "If you're an admin, DM me with: `!set-ebay-token <your_new_token>` to update it."
                        )
                        try:
                            await message.author.send(hint)
                        except Exception:
                            await results_channel.send(f"{message.author.mention} {hint} (Could not DM — user DMs may be closed)")

                        # Also post a persistent alert in the alerts channel so admins who monitor alerts see it
                        alerts_channel = discord.utils.get(message.guild.channels, name=ALERTS_CHANNEL_NAME)
                        if alerts_channel:
                            alert_text = (
                                "🚨 eBay OAuth token issue detected by the lister. The eBay token appears invalid or expired.\n"
                                "Steps to fix:\n"
                                "1) Generate a new eBay OAuth token from your eBay developer account (or your token provider).\n"
                                "2) DM this bot in Discord with the command: `!set-ebay-token <your_new_token>` (the bot will save it to disk).\n"
                                "3) After updating, re-run the data dump or reprocess the affected file.\n\n"
                                "If you cannot DM the bot, mention an admin in #alerts so they can update the token."
                            )
                            try:
                                await alerts_channel.send(alert_text)
                            except Exception:
                                # If sending to alerts fails, fall back to the results channel
                                await results_channel.send("⚠️ Failed to post to #alerts — please check bot permissions.")
                    if high_value_cards:
                        await send_status(results_channel, f"Found {len(high_value_cards)} cards valued at ${PRICE_THRESHOLD} or more. Creating eBay product lists (max 5 cards per list).")
                        # Split high_value_cards into chunks of 5
                        def chunk_cards(cards, chunk_size=5):
                            for i in range(0, len(cards), chunk_size):
                                yield cards[i:i+chunk_size]
                        for idx, chunk in enumerate(chunk_cards(high_value_cards, 5), start=1):
                            products_filename = f"products_{idx}.json"
                            with open(products_filename, "w") as f:
                                json.dump(chunk, f, indent=2)
                            await send_status(results_channel, f"Handing off to the eBay lister script for batch {idx} ({len(chunk)} cards)...")
                            lister_output_capture = io.StringIO()
                            import sys
                            original_stdout = sys.stdout
                            sys.stdout = lister_output_capture
                            try:
                                run_ebay_lister(products_filename)  # Pass filename if your lister supports it
                            finally:
                                sys.stdout = original_stdout # Restore stdout
                            lister_output = lister_output_capture.getvalue()
                            await send_status(results_channel, f"--- eBay Lister Output (Batch {idx}) ---")
                            if len(lister_output) > 1950:
                                for chunk_text in [lister_output[i:i+1950] for i in range(0, len(lister_output), 1950)]:
                                    await results_channel.send(f"```
{chunk_text}
```")
                            else:
                                await results_channel.send(f"```
{lister_output}
```")
                            await send_status(results_channel, f"--- End eBay Lister Output (Batch {idx}) ---")

                            # Check for authentication-related messages and hint how to update token
                            lower_out = lister_output.lower()
                            auth_signals = ["401", "unauthorized", "invalid token", "token expired", "authentication failed"]
                            if any(sig in lower_out for sig in auth_signals):
                                hint = (
                                    f"Batch {idx}: The lister output looks like an authentication error. "
                                    "Admins can update the token by DMing me: `!set-ebay-token <your_new_token>`"
                                )
                                try:
                                    await message.author.send(hint)
                                except Exception:
                                    await results_channel.send(f"{message.author.mention} {hint} (Could not DM — user DMs may be closed)")

                # --- Handle Low-Value Cards ---
                if low_value_cards:
                    await send_status(results_channel, f"Found {len(low_value_cards)} cards valued under ${PRICE_THRESHOLD}. Creating a new CSV for them.")
                    
                    # Create a new CSV file in memory
                    output_csv = io.StringIO()
                    writer = csv.writer(output_csv)
                    writer.writerow(['Name', 'Set', 'Price', 'Grade']) # Header
                    for card in low_value_cards:
                        writer.writerow([card['name'], card['set'], card['price'], card['grade']])
                    
                    output_csv.seek(0) # Rewind the file to the beginning
                    
                    # Upload the new CSV to the results channel
                    await results_channel.send(
                        content="Here is the list of low-value cards:",
                        file=discord.File(fp=io.BytesIO(output_csv.getvalue().encode()), filename="low_value_cards.csv")
                    )

                await send_status(results_channel, "✅ Processing complete.")

            except Exception as e:
                await send_status(results_channel, f"An error occurred: {e}")

    # --- Watch for token update files posted to the alerts channel ---
    if message.channel.name == ALERTS_CHANNEL_NAME and message.attachments:
        # Look for .txt files that contain the token in the expected format
        for attachment in message.attachments:
            if attachment.filename.lower().endswith('.txt'):
                try:
                    file_bytes = await attachment.read()
                    text = file_bytes.decode('utf-8').strip()
                    if not text:
                        await message.channel.send(f"{message.author.mention} The .txt file appears empty. Please include the token or `!set-ebay-token <token>` in the file.")
                        continue

                    # Accept either a raw token on the first non-empty line or a line like: !set-ebay-token <token>
                    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
                    token = None
                    if first_line.lower().startswith('!set-ebay-token'):
                        parts = first_line.split()
                        if len(parts) >= 2:
                            token = parts[1]
                    else:
                        token = first_line

                    if not token:
                        await message.channel.send(f"{message.author.mention} Could not parse a token from the .txt file. Expected `!set-ebay-token <token>` or the raw token on the first line.")
                        continue

                    # Save the token using the lister's save_token() function
                    saved = save_token(token)
                    if saved:
                        await message.channel.send(f"{message.author.mention} ✅ eBay token updated and saved to disk.")
                    else:
                        await message.channel.send(f"{message.author.mention} ❌ Failed to save the token. Check bot permissions and file system access.")
                except Exception as e:
                    await message.channel.send(f"{message.author.mention} Error reading the .txt file: {e}")

    # Also accept token updates typed directly into the alerts channel
    if message.channel.name == ALERTS_CHANNEL_NAME and not message.attachments:
        content = message.content.strip()
        if not content:
            return

        # Two accepted formats:
        # 1) !set-ebay-token <token>
        # 2) a single-line raw token
        token = None
        if content.lower().startswith('!set-ebay-token'):
            parts = content.split()
            if len(parts) >= 2:
                token = parts[1]
        else:
            # If the message is a single non-empty line and reasonably short/long (heuristic), treat as token
            lines = [ln for ln in content.splitlines() if ln.strip()]
            if len(lines) == 1 and 10 <= len(lines[0]) <= 1000:
                token = lines[0].strip()

        if token:
            try:
                saved = save_token(token)
                if saved:
                    await message.channel.send(f"{message.author.mention} ✅ eBay token updated and saved to disk.")
                else:
                    await message.channel.send(f"{message.author.mention} ❌ Failed to save the token. Check bot permissions and file system access.")
            except Exception as e:
                await message.channel.send(f"{message.author.mention} Error saving the token: {e}")
        else:
            # Not a token command or raw token; ignore silently
            pass


def start_bot():
    # Safety: refuse to run if the token has not been set via environment variable
    if DISCORD_BOT_TOKEN in (None, "", "YOUR_DISCORD_BOT_TOKEN"):
        print("ERROR: Discord bot token not set. Please set the DISCORD_BOT_TOKEN environment variable before running.")
        print("See README.md for instructions. Do not place your token directly in source code.")
        return
    client.run(DISCORD_BOT_TOKEN)

if __name__ == "__main__":
    start_bot()
