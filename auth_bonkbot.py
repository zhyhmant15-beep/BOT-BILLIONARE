import asyncio
from telethon import TelegramClient

API_ID = int(input("Enter API_ID: ").strip())
API_HASH = input("Enter API_HASH: ").strip()
SESSION = input("Enter session file path (e.g. ./bonk.session): ").strip()

async def main():
    client = TelegramClient(SESSION, API_ID, API_HASH)
    await client.start()
    print("Session saved to", SESSION)
    await client.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
