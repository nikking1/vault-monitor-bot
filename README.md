# Vault Monitor Bot

A simple Python script to monitor an on-chain vault allocation and send Telegram alerts when it increases.

## Setup

1. Clone the repo

2. Create `.env` file:
   ```bash
   RPC_URL=https://rpc.example.com
   VAULT_ADDRESS=0xYourVault
   TELEGRAM_BOT_TOKEN=YourBotToken
   POLL_SECONDS=10

3. Install dependencies:
pip install web3 python-dotenv requests


4. Run:
python main.py