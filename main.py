import os, asyncio, base64, json, secrets, time
from typing import Optional
import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import edge_tts

BRIDGE_TOKEN = os.getenv('BRIDGE_TOKEN', '')
app = FastAPI(title='CP-E35A Camera Talk', version='0.2.0')
app.mount('/static', StaticFiles(directory='static'), name='static')
bridge: Optional[WebSocket] = None
bridge_connected_at = None
last_bridge_status = 'Not connected'

class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    provider: str = 'gemini'
    api_key: str = ''
    voice: str = 'Kore'
    style: str = 'Clear, natural, friendly announcement'

@app.get('/', response_class=HTMLResponse)
async def home():
    with open('templates/index.html', encoding='utf-8') as f:
        return f.read()

@app.get('/health')
async def health():
    return {'ok': True, 'service': 'cp-e35a-camera-talk', 'version': app.version,
            'bridge_connected': bridge is not None, 'camera_transport': 'not configured'}

@app.get('/api/status')
async def status():
    return {'server': 'online', 'bridge': 'connected' if bridge else 'disconnected',
            'camera': 'not verified', 'detail': last_bridge_status,
            'providers': ['gemini', 'elevenlabs', 'edge']}

async def gemini_tts(text: str, key: str, voice: str, style: str):
    if not key:
        raise HTTPException(400, 'Enter your Gemini API key in Provider settings.')
    url = 'https://generativelanguage.googleapis.com/v1beta/interactions'
    payload = {
        'model': 'gemini-3.8-flash-lite-tts',
        'input': [{'type': 'user_input', 'content': [{
            'type': 'text', 'text': text,
            'annotations': [{'type': 'speech_metadata', 'style': style or 'Clear, natural speech'}]
        }]}],
        'response_format': {'type': 'audio'},
        'generation_config': {'speech_config': [{'voice': voice or 'Kore'}]}
    }
    async with httpx.AsyncClient(timeout=90) as client:
        r = await client.post(url, headers={'x-goog-api-key': key, 'Content-Type': 'application/json'}, json=payload)
    if r.is_error:
        try: detail = r.json().get('error', {}).get('message', r.text)
        except Exception: detail = r.text
        raise HTTPException(r.status_code, f'Gemini TTS error: {detail[:700]}')
    data = r.json()
    audio = data.get('output_audio', {}).get('data')
    mime = data.get('output_audio', {}).get('mime_type', 'audio/wav')
    if not audio:
        # Accept audio parts if the API returns the content in the output list.
        for item in data.get('output', []):
            for part in item.get('content', []):
                if part.get('type') == 'audio' and part.get('data'):
                    audio, mime = part['data'], part.get('mime_type', mime)
                    break
            if audio: break
    if not audio:
        raise HTTPException(502, 'Gemini returned no audio data. Check model access and API key.')
    return base64.b64decode(audio), mime

async def elevenlabs_tts(text: str, key: str, voice: str, style: str):
    if not key:
        raise HTTPException(400, 'Enter your ElevenLabs API key in Provider settings.')
    voice_id = voice or '21m00Tcm4TlvDq8ikWAM'
    payload = {
        'text': text,
        'model_id': 'eleven_multilingual_v2',
        'voice_settings': {'stability': 0.55, 'similarity_boost': 0.75, 'style': 0.2, 'use_speaker_boost': True}
    }
    async with httpx.AsyncClient(timeout=90) as client:
        r = await client.post(f'https://api.elevenlabs.io/v1/text-to-speech/{voice_id}',
            headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'}, json=payload)
    if r.is_error:
        try: detail = r.json().get('detail', {}).get('message', r.text)
        except Exception: detail = r.text
        raise HTTPException(r.status_code, f'ElevenLabs TTS error: {str(detail)[:700]}')
    return r.content, 'audio/mpeg'

async def edge_tts_audio(text: str, voice: str):
    selected_voice = voice if voice and voice not in ('Kore', 'Puck', 'Charon', 'Fenrir', 'Aoede') else 'en-IN-PrabhatNeural'
    chunks = []
    async for item in edge_tts.Communicate(text, selected_voice, rate='+0%', volume='+0%').stream():
        if item['type'] == 'audio': chunks.append(item['data'])
    audio = b''.join(chunks)
    if not audio: raise HTTPException(502, 'Edge TTS returned no audio.')
    return audio, 'audio/mpeg'

@app.post('/api/speak')
async def speak(req: SpeakRequest):
    text = req.text.strip()
    if not text: raise HTTPException(400, 'Enter text to speak')
    provider = req.provider.lower().strip()
    if provider == 'gemini': audio, mime = await gemini_tts(text, req.api_key.strip(), req.voice, req.style)
    elif provider == 'elevenlabs': audio, mime = await elevenlabs_tts(text, req.api_key.strip(), req.voice, req.style)
    elif provider == 'edge': audio, mime = await edge_tts_audio(text, req.voice)
    else: raise HTTPException(400, 'Unsupported provider. Choose Gemini, ElevenLabs, or Edge TTS.')
    delivered = False
    if bridge is not None:
        try:
            await bridge.send_text(json.dumps({'type':'speak','text':text,'provider':provider,
                'audio_format':mime,'audio_base64':base64.b64encode(audio).decode()}))
            delivered = True
        except Exception: pass
    return Response(content=audio, media_type=mime, headers={
        'X-TTS-Provider': provider,
        'X-Camera-Bridge': 'connected' if delivered else 'disconnected',
        'X-Camera-Playback': 'not-verified'
    })

@app.websocket('/ws/bridge')
async def bridge_ws(ws: WebSocket):
    global bridge, bridge_connected_at, last_bridge_status
    await ws.accept()
    supplied = ws.query_params.get('token', '')
    if BRIDGE_TOKEN and not secrets.compare_digest(supplied, BRIDGE_TOKEN):
        await ws.close(code=1008, reason='Invalid bridge token')
        return
    bridge = ws
    bridge_connected_at = time.time()
    last_bridge_status = 'Bridge connected; camera audio driver is not installed/configured'
    try:
        await ws.send_text(json.dumps({'type':'hello','message':'Bridge connected to Render. This confirms cloud transport only, not camera talkback.'}))
        while True:
            msg = await ws.receive_text()
            try:
                data = json.loads(msg)
                if data.get('type') == 'status': last_bridge_status = str(data.get('message','Bridge online'))[:300]
            except json.JSONDecodeError: pass
    except WebSocketDisconnect: pass
    finally:
        if bridge is ws: bridge = None
        last_bridge_status = 'Bridge disconnected'
