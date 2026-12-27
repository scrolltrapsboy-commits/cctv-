# Laptop bridge test (Windows)

This is a temporary test mode. The laptop must stay on and connected to the same home Wi-Fi as the CP PLUS camera.

## 1. Wait for Render deployment
The website now has:
- **Test laptop connection**: verifies the authenticated laptop-to-Render WebSocket.
- **Get camera snapshot**: asks the laptop to read one RTSP frame and return it through Render.
- **Speech test**: generates audio and sends its payload to the laptop bridge. This proves delivery to the laptop only; it does NOT prove camera-speaker talkback.

## 2. Copy the Render bridge token
In Render, open the deployed service -> Environment -> copy the value of `BRIDGE_TOKEN`.
Do not share this token publicly.

## 3. Prepare the laptop
Install Python 3.11 or 3.12. Download/clone this repository, open PowerShell in the repository folder, then run:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r bridge_requirements.txt
```

If PowerShell blocks activation, run this once in that PowerShell window:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## 4. Create a local .env file
Create a file named `.env` in the repository root (next to `bridge_agent.py`). Put these values in it:

```dotenv
RENDER_WS_URL=wss://YOUR-ACTUAL-RENDER-HOST
BRIDGE_TOKEN=PASTE_THE_RENDER_BRIDGE_TOKEN
CAMERA_RTSP_URL=rtsp://CAMERA_USERNAME:CAMERA_PASSWORD@192.168.31.25:5543/live/channel0
```

Replace the Render host with the exact host of your deployed website (without a trailing slash), and replace camera username/password with the camera's RTSP credentials. Keep this .env file private; it is ignored by Git.

## 5. Start the bridge
With the laptop connected to the same Wi-Fi as the camera, run:

```powershell
python bridge_agent.py
```

Leave this window open during the test. It will reconnect automatically if the WebSocket drops.

## 6. Test from the website
1. Refresh your Render website.
2. Click **Test laptop connection**. It should show the laptop name and a successful response.
3. Click **Get camera snapshot**. A real frame should appear if the RTSP URL and credentials are correct.
4. Use the speech test. It only confirms the audio reaches the laptop bridge. Camera speaker talkback is not implemented in this test build.

## What this test does not yet implement
- PTZ commands.
- Sending audio into the CP PLUS camera speaker.
- Laptop-off / 24-hour independent operation.

Those require separate camera-control and talkback drivers. Do not treat a successful bridge ping or snapshot as proof that PTZ or talkback works.
