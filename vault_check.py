import os
import time
import json
import requests
from typing import Set, Optional, Iterable, Tuple
from web3 import Web3
from dotenv import load_dotenv


# -------------------- Config --------------------

CHAT_IDS_FILE = "chat_ids.json"
DECIMALS_DIVISOR = 10 ** 18


# -------------------- Formatting --------------------

def human_units_18(raw: int) -> float:
    return raw / DECIMALS_DIVISOR


# -------------------- Persistence --------------------

def load_chat_ids() -> Set[str]:
    """Load saved chat IDs from disk (if file exists)."""
    try:
        with open(CHAT_IDS_FILE, "r") as f:
            return set(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        return set()

def save_chat_ids(chat_ids: Set[str]) -> None:
    """Save chat IDs to disk as JSON list."""
    try:
        with open(CHAT_IDS_FILE, "w") as f:
            json.dump(sorted(list(chat_ids)), f)
    except Exception as e:
        print(f"[warn] could not save chat IDs: {e}")


# -------------------- Telegram --------------------

def send_tg(bot_token: str, chat_ids: Iterable[str], msg: str) -> None:
    """Send a Telegram message to all chat_ids (list or set)."""
    chat_ids = list(chat_ids)
    if not bot_token or not chat_ids:
        print("[warn] Telegram not configured; skipping notify")
        return
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    for cid in chat_ids:
        try:
            r = requests.post(
                url,
                data={"chat_id": cid, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": True},
                timeout=10,
            )
            if not r.ok:
                print(f"[warn] Telegram send failed for chat {cid}: {r.status_code} {r.text[:200]}")
        except requests.RequestException as e:
            print(f"[warn] Telegram error for chat {cid}: {e}")

def fetch_new_chat_ids(bot_token: str, known_ids: Set[str], offset: Optional[int]) -> Tuple[Set[str], Optional[int]]:
    """
    Poll Telegram getUpdates and add any *private* chat that messages the bot.
    Returns (updated_known_ids, new_offset).
    """
    if not bot_token:
        return known_ids, offset

    url = f"https://api.telegram.org/bot{bot_token}/getUpdates"
    params = {}
    if offset is not None:
        params["offset"] = offset  # only NEW updates

    try:
        resp = requests.get(url, params=params, timeout=10).json()
        if not resp.get("ok"):
            return known_ids, offset

        new_offset = offset
        changed = False

        for upd in resp.get("result", []):
            # Always advance offset so we don't see this update again
            upd_id = upd.get("update_id", 0)
            new_offset = max(new_offset or 0, upd_id + 1)

            msg = (
                upd.get("message")
                or upd.get("edited_message")
                or upd.get("channel_post")
                or upd.get("callback_query", {}).get("message")
                or {}
            )
            chat = msg.get("chat") or {}
            chat_id = chat.get("id")
            chat_type = chat.get("type")

            # Add private DM chat IDs
            if chat_id and chat_type == "private":
                if str(chat_id) not in known_ids:
                    known_ids.add(str(chat_id))
                    changed = True

        if changed:
            save_chat_ids(known_ids)

        return known_ids, new_offset
    except Exception as e:
        print(f"[warn] fetch_new_chat_ids error: {e}")
        return known_ids, offset


# -------------------- Main --------------------

def main():
    load_dotenv()  # read .env

    RPC_URL = os.getenv("RPC_URL", "")
    VAULT_ADDRESS = os.getenv("VAULT_ADDRESS", "")
    BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
    POLL_SECONDS = int(os.getenv("POLL_SECONDS", "10"))

    if not RPC_URL or not VAULT_ADDRESS:
        raise SystemExit("Please set RPC_URL and VAULT_ADDRESS in your .env")

    # web3 + contract
    w3 = Web3(Web3.HTTPProvider(RPC_URL))
    with open("VaultABI.json") as f:
        VAULT_ABI = json.load(f)
    vault = w3.eth.contract(address=Web3.to_checksum_address(VAULT_ADDRESS), abi=VAULT_ABI)

    # initial read of allocation
    try:
        last = int(vault.functions.stablecoin_allocation().call())
        print(f"[init] allocation raw = {last}  (human={human_units_18(last):,.0f})")
    except Exception as e:
        raise SystemExit(f"Failed initial call to stablecoin_allocation(): {e}")

    # chat IDs: load from disk and keep learning via getUpdates
    chat_ids: Set[str] = load_chat_ids()
    update_offset: Optional[int] = None

    print(f"[info] monitoring vault {VAULT_ADDRESS}, chat IDs loaded: {sorted(list(chat_ids))}")

    while True:
        try:
            # learn any new DM senders
            chat_ids, update_offset = fetch_new_chat_ids(BOT_TOKEN, chat_ids, update_offset)

            # poll allocation
            current = int(vault.functions.stablecoin_allocation().call())

            # notify on increase
            if current > last:
                msg = (
                    "✅ <b>Vault size increased</b>\n"
                    f"From <b>{human_units_18(last):,.0f}</b> → <b>{human_units_18(current):,.0f}</b>\n"
                    f"Vault: <code>{VAULT_ADDRESS}</code>"
                )
                print(f"[notify] {human_units_18(last):,.0f} → {human_units_18(current):,.0f}")
                send_tg(BOT_TOKEN, chat_ids, msg)
                last = current
            elif current < last:
                # cap decreased; update baseline silently
                last = current

        except Exception as e:
            print(f"[warn] poll error: {e}")

        time.sleep(POLL_SECONDS)

if __name__ == "__main__":
    main()