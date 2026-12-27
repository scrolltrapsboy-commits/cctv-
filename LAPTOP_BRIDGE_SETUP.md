# CP PLUS Camera Control Center

## Implemented in this revision
- Authenticated laptop-to-Render bridge.
- ONVIF media-profile discovery and automatic RTSP URI selection.
- Camera snapshot and MJPEG frame relay through the laptop.
- ONVIF PTZ directional controls.
- QR-code decoding from the current camera frame.
- Gemini text/vision assistant and browser wake phrase `Hey Gemini`.
- Gemini TTS and Edge TTS browser audio preview.
- Honest talkback diagnostic; camera-speaker audio return is not yet implemented.

## Existing laptop .env
Keep the current private .env. Add the ONVIF credentials you already configured in ezyKam+; this is the bridge's local login, not another camera setup:

```dotenv
CAMERA_IP=192.168.31.25
ONVIF_HOST=192.168.31.25
ONVIF_PORT=8000
ONVIF_USER=your-camera-onvif-username
ONVIF_PASSWORD=your-existing-onvif-password
```

Leave `CAMERA_RTSP_URL` blank to prefer the ONVIF-discovered media profile URI. If the camera returns an unusable URI, add the working RTSP URL locally. Never commit or send camera passwords.

## Fresh Windows install
Close the old bridge process first. From a new PowerShell window:

```powershell
$ErrorActionPreference = "Stop"
Set-Location $HOME
if (Test-Path "$HOME\cctv") { Remove-Item "$HOME\cctv" -Recurse -Force }
git clone https://github.com/scrolltrapsboy-commits/cctv-.git "$HOME\cctv"
Set-Location "$HOME\cctv"
py -3.11 -m venv .venv
if (!(Test-Path ".venv\Scripts\python.exe")) { py -3.12 -m venv .venv }
if (!(Test-Path ".venv\Scripts\python.exe")) { throw "Install Python 3.11 or 3.12 first." }
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r bridge_requirements.txt
if (!(Test-Path ".env")) { Copy-Item ".env.example" ".env" }
notepad .env
```

In that local file, keep the existing `RENDER_WS_URL` and `BRIDGE_TOKEN`, set the ONVIF fields above, then save and start:

```powershell
.\.venv\Scripts\python.exe bridge_agent.py
```

Keep the terminal open. The laptop must stay powered on and connected to the same LAN as the camera.

## Verification sequence
1. Hard-refresh the deployed dashboard (Ctrl+F5).
2. Confirm the laptop bridge is connected.
3. Run camera diagnostics. It should report ONVIF authentication and discovered profiles, plus whether RTSP returned a decodable frame.
4. Take a snapshot. Do not start the feed until a snapshot succeeds.
5. Start the live feed.
6. Use the directional PTZ controls; verify the camera physically moves.
7. Use Scan QR in camera view with a QR code visible in the camera image.
8. Enter the Gemini API key in the dashboard, ask a camera question, then enable Hey Gemini. Chrome/Edge microphone permission and an open dashboard tab are required.

## Important boundaries
- A successful TCP probe or bridge ping does not prove video is working; a real decoded frame is the video pass condition.
- The live browser view is a frame relay through the laptop, not a direct public RTSP stream.
- The wake phrase uses the browser microphone and Web Speech recognition. It is not an always-on camera microphone service.
- Gemini answers are played through the browser's audio output. This revision does not send Gemini speech to the CP-E35A's built-in speaker.
- Camera speaker talkback still needs a verified CP PLUS/ezyKam+ audio-return transport or SDK. The camera's RTSP audio track is one-way camera-to-client and is not speaker talkback.
