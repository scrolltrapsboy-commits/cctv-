import os, asyncio, base64, json, secrets, time, uuid
from typing import Optional
import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import HTMLResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import edge_tts

BRIDGE_TOKEN = os.getenv("BRIDGE_TOKEN", "")
app = FastAPI(title="CP-E35A Camera Talk", version="0.3.0")
app.mount("/static", StaticFiles(directory="static"), name="static")
bridge: Optional[WebSocket] = None
bridge_lock = asyncio.Lock()
pending: dict[str, asyncio.Future] = {}
last_bridge_status = "Not connected"
bridge_connected_at = None

class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    provider: str = "edge"
    api_key: str = ""
    voice: str = "Kore"
    style: str = "Clear, natural, friendly announcement"

@app.get("/", response_class=HTMLResponse)
async def home():
    with open("templates/index.html", encoding="utf-8") as f:
        return f.read()

@app.get("/health")
async def health():
    return {"ok": True, "service": "cp-e35a-camera-talk", "version": app.version,
            "bridge_connected": bridge is not None, "camera_transport": "laptop bridge"}

@app.get("/api/status")
async def status():
    return {"server": "online", "bridge": "connected" if bridge else "disconnected",
            "camera": "available through bridge" if bridge else "waiting for laptop bridge",
            "detail": last_bridge_status, "bridge_connected_at": bridge_connected_at,
            "providers": ["gemini", "elevenlabs", "edge"]}

async def bridge_request(command: dict, timeout: float = 20):
    if bridge is None:
        raise HTTPException(503, "Laptop bridge is offline. Start bridge_agent.py on the computer connected to the camera Wi-Fi.")
    request_id = uuid.uuid4().hex
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    pending[request_id] = future
    try:
        await bridge.send_text(json.dumps({"type": "command", "id": request_id, **command}))
        return await asyncio.wait_for(future, timeout=timeout)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Laptop bridge did not respond before timeout.")
    except Exception as exc:
        raise HTTPException(502, f"Bridge request failed: {type(exc).__name__}")
    finally:
        pending.pop(request_id, None)

@app.post("/api/bridge/test")
async def bridge_test():
    result = await bridge_request({"action": "ping"}, timeout=8)
    return {"ok": bool(result.get("ok")), "result": result}

@app.post("/api/camera/snapshot")
async def camera_snapshot():
    result = await bridge_request({"action": "snapshot"}, timeout=20)
    if not result.get("ok") or not result.get("image_base64"):
        raise HTTPException(502, result.get("error", "Laptop could not retrieve a camera frame."))
    return {"ok": True, "mime_type": "image/jpeg", "image_base64": result["image_base64"]}

async def gemini_tts(text: str, key: str, voice: str, style: str):
    if not key: raise HTTPException(400, "Enter your Gemini API key.")
    url = "https://generativelanguage.googleapis.com/v1beta/interactions"
    payload = {"model": "gemini-3.8-flash-lite-tts", "input": [{"type": "user_input", "content": [{"type": "text", "text": text, "annotations": [{"type": "speech_metadata", "style": style}]}]}], "response_format": {"type": "audio"}, "generation_config": {"speech_config": [{"voice": voice}]} }
    async with httpx.AsyncClient(timeout=90) as client:
        r = await client.post(url, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=payload)
    if r.is_error: raise HTTPException(r.status_code, "Gemini TTS error: " + r.text[:500])
    data = r.json(); audio = data.get("output_audio", {}).get("data")
    if not audio:
        for item in data.get("output", []):
            for part in item.get("content", []):
                if part.get("type") == "audio" and part.get("data"): audio = part["data"]; break
            if audio: break
    if not audio: raise HTTPException(502, "Gemini returned no audio.")
    return base64.b64decode(audio), data.get("output_audio", {}).get("mime_type", "audio/wav")

async def elevenlabs_tts(text: str, key: str, voice: str):
    if not key: raise HTTPException(400, "Enter your ElevenLabs API key.")
    async with httpx.AsyncClient(timeout=90) as client:
        r = await client.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice or '21m00Tcm4TlvDq8ikWAM'}", headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"}, json={"text": text, "model_id": "eleven_multilingual_v2"})
    if r.is_error: raise HTTPException(r.status_code, "ElevenLabs TTS error: " + r.text[:500])
    return r.content, "audio/mpeg"

async def edge_tts_audio(text: str, voice: str):
    selected = voice if voice and voice not in ("Kore", "Puck", "Charon", "Fenrir", "Aoede") else "en-IN-PrabhatNeural"
    chunks = []
    async for item in edge_tts.Communicate(text, selected).stream():
        if item["type"] == "audio": chunks.append(item["data"])
    audio = b"".join(chunks)
    if not audio: raise HTTPException(502, "Edge TTS returned no audio.")
    return audio, "audio/mpeg"

@app.post("/api/speak")
async def speak(req: SpeakRequest):
    text = req.text.strip()
    if not text: raise HTTPException(400, "Enter text to speak.")
    provider = req.provider.lower()
    if provider == "gemini": audio, mime = await gemini_tts(text, req.api_key.strip(), req.voice, req.style)
    elif provider == "elevenlabs": audio, mime = await elevenlabs_tts(text, req.api_key.strip(), req.voice)
    elif provider == "edge": audio, mime = await edge_tts_audio(text, req.voice)
    else: raise HTTPException(400, "Unsupported TTS provider.")
    delivered = False
    if bridge is not None:
        try:
            await bridge.send_text(json.dumps({"type": "speak_audio", "text": text, "audio_format": mime, "audio_base64": base64.b64encode(audio).decode()}))
            delivered = True
        except Exception: pass
    return Response(audio, media_type=mime, headers={"X-TTS-Provider": provider, "X-Camera-Bridge": "connected" if delivered else "disconnected", "X-Camera-Playback": "not-verified"})

@app.websocket("/ws/bridge")
async def bridge_ws(ws: WebSocket):
    global bridge, bridge_connected_at, last_bridge_status
    await ws.accept()
    supplied = ws.query_params.get("token", "")
    if not BRIDGE_TOKEN or not secrets.compare_digest(supplied, BRIDGE_TOKEN):
        await ws.close(code=1008, reason="Invalid or missing bridge token")
        return
    async with bridge_lock:
        old = bridge
        bridge = ws
    if old and old is not ws:
        try: await old.close(code=1000, reason="Replaced by a newer bridge connection")
        except Exception: pass
    bridge_connected_at = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    last_bridge_status = "Laptop bridge connected; camera has not yet been tested."
    try:
        await ws.send_text(json.dumps({"type": "hello", "message": "Authenticated bridge connected to Render."}))
        while True:
            data = json.loads(await ws.receive_text())
            if data.get("type") == "result":
                future = pending.get(str(data.get("id", "")))
                if future and not future.done(): future.set_result(data)
            elif data.get("type") == "status":
                last_bridge_status = str(data.get("message", "Laptop bridge online"))[:300]
    except (WebSocketDisconnect, json.JSONDecodeError):
        pass
    finally:
        async with bridge_lock:
            if bridge is ws: bridge = None
        last_bridge_status = "Laptop bridge disconnected"

