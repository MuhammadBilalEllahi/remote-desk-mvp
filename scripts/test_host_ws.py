import asyncio
import json
import ssl
import traceback

import websockets


async def main():
    url = "wss://pg.bilalellahi.com/ws/host/cadafee8"
    ctx = ssl.create_default_context()
    try:
        async with websockets.connect(
            url, ssl=ctx, open_timeout=25, ping_interval=20
        ) as ws:
            print("OK connected")
            await ws.send(
                json.dumps(
                    {
                        "type": "host_hello",
                        "device_id": "cadafee8",
                        "hostname": "test",
                        "platform": "Windows",
                        "screen_width": 1920,
                        "screen_height": 1080,
                    }
                )
            )
            print("recv:", await asyncio.wait_for(ws.recv(), 10))
    except Exception as e:
        print("FAIL type:", type(e).__name__)
        print("FAIL repr:", repr(e))
        print("FAIL str:", str(e))
        traceback.print_exc()


asyncio.run(main())
