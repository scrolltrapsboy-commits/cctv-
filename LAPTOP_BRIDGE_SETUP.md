# CP PLUS Camera Control Center — fresh setup

## What the dashboard now contains
- Server and laptop-bridge status.
- Camera diagnostics: TCP checks for the RTSP port, ONVIF port 8000 and service port 6668; RTSP checks for both `/live/channel0` and `/live/channel1`.
- Camera snapshot and a browser live-feed view (MJPEG snapshots relayed through the laptop).
- ONVIF media-profile discovery and stream-URI selection; stream URLs are not returned to the browser.\n- ONVIF PTZ directional controls (requires the ONVIF username/password in the private laptop `.env`).\n- QR decoding from the current camera frame.
- Camera talkback diagnostic (does not claim speaker playback until a compatible audio-return protocol is verified).\n- Gemini text/vision assistant and browser wake phrase `Hey Gemini` (requires a Gemini API key and the dashboard tab/microphone to remain active).
- Gemini TTS generation and browser audio preview, plus Edge TTS fallback.

## Fresh laptop install (Windows PowerShell)
Close the old bridge window first. Run this from a new PowerShell window:

```powershell
$ErrorActionPreference = "Stop"
cd $HOME
if (Test-Path "$HOME\cctv") { Remove-Item "$HOME\cctv" -Recurse -Force }
git clone https://github.com/scrolltrapsboy-commits/cctv-.git "$HOME\cctv"
cd "$HOME\cctv"
py -3.11 -m venv .venv
if (!(Test-Path ".venv\Scripts\python.exe")) { py -3.12 -m venv .venv }
if (!(Test-Path ".venv\Scripts\python.exe")) { throw "Install Python 3.11 or 3.12 first." }
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r bridge_requirements.txt
$token = Read-Host "Paste BRIDGE_TOKEN from Render > service > Environment"
$render = Read-Host "Enter the exact Render service URL (https://your-service.onrender.com)"
$rtsp = Read-Host "Enter the full camera RTSP URL including credentials"
@"
RENDER_WS_URL=$($render.TrimEnd('/') -replace '^https://','wss://' -replace '^http://','ws://')
BRIDGE_TOKEN=$token
CAMERA_RTSP_URL=$rtsp
ONVIF_HOST=192.168.31.25
ONVIF_PORT=8000
"@ | Set-Content -Encoding ASCII .env
.\.venv\Scripts\python.exe bridge_agent.py
```

Keep the PowerShell window open. The bridge is the laptop-to-camera local network connection. Do not paste the RTSP password into the website or GitHub.

## Existing .env update\n\nThe ONVIF switch/password you already configured in ezyKam+ are camera-side settings. The bridge also needs those same ONVIF login values locally to authenticate its ONVIF requests. Add the following lines to the existing private `.env` file (do not send the password in chat or commit it):\n\n```dotenv\nCAMERA_IP=192.168.31.25\nONVIF_HOST=192.168.31.25\nONVIF_PORT=8000\nONVIF_USER=your-camera-onvif-username\nONVIF_PASSWORD=your-existing-onvif-password\n```\n\nLeave `CAMERA_RTSP_URL` blank to let the bridge discover the stream URI from ONVIF first. If ONVIF discovery cannot return a URI, add the working RTSP URL locally.\n\n## Test sequence
1. Open the deployed Render website and hard-refresh it (Ctrl+F5).
2. Click **Test server ↔ laptop**.
3. Click **Run camera diagnostics** and read the port results and each RTSP path result.
4. Click **Take snapshot**. A successful frame appears below the controls.
5. Click **Start live feed**. It relays repeated frames; this is not a direct browser-to-camera RTSP connection.
6. Generate speech and play it using the browser audio player.
7. The PTZ and talkback buttons currently report unsupported drivers honestly; they do not send camera movement or speaker audio.

## Important limitations
- A bridge ping only proves laptop-to-Render connectivity.
- RTSP must work locally from the laptop before the website can show a picture. The diagnostics now distinguish TCP reachability from RTSP frame retrieval, but incorrect RTSP credentials/path still need correcting.
- Camera talkback on this model appears to use the camera vendor's P2P speaker protocol; the RTSP audio track is camera-to-client and cannot be used as a return audio channel. The talkback driver is not yet implemented.
- The PTZ driver is not yet implemented in this repository. A reachable ONVIF port alone is not proof of PTZ operation.
- The laptop must remain on and on the same LAN as the camera for this test architecture.
