# CP-E35A Camera Talk — Render package

## Deploy to Render
1. Upload this folder to a GitHub repository.
2. In Render, choose **New → Blueprint** and connect that repository. Render reads `render.yaml`.
3. Wait for deployment, then open the generated `https://...onrender.com` URL.
4. In **Speech provider**, Gemini is selected by default. Paste a Gemini API key, select a voice, then click **Save settings**.
5. Enter a message and click **Generate speech**. The generated WAV audio should play in the page.

Get a Gemini API key from https://aistudio.google.com/apikey . The key is saved in the browser's local storage, not on Render. It is sent over HTTPS to this server only when you generate speech. Do not use this page on a shared or untrusted computer. Changing browser/device clears the need to enter the key again.

## Providers
- **Google Gemini TTS** (default): `gemini-3.8-flash-lite-tts` through Gemini API Interactions (`v1beta`).
- **ElevenLabs TTS**: `eleven_multilingual_v2` through the Text-to-Speech API.
- **Edge TTS**: no API key required; fallback provider.

API keys are never stored in the Render service or logged by the application. The server does not persist them. Browser local storage is used so you can change provider/key in the website without redeploying.

## Important camera limitation
This deployment generates speech and previews it in the browser. It does **not** yet transmit audio to the CP-E35A speaker. The authenticated camera talkback transport (the camera app's native TUTK channel) is not included. A connected WebSocket bridge alone does not prove camera playback.

## Render settings
The included `render.yaml` configures the Python web service. No API key is required as a Render environment variable because the key is entered in the website. Keep the generated `BRIDGE_TOKEN` secret if you later use the bridge.

## Local test (Windows PowerShell)
```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000 .
