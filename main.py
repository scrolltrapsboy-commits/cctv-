import os, asyncio, base64, json, secrets, time, uuid, socket
from typing import Optional
import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import edge_tts

BRIDGE_TOKEN=os.getenv("BRIDGE_TOKEN","")
GEMINI_TTS_MODEL=os.getenv("GEMINI_TTS_MODEL","gemini-3.1-flash-tts-preview")
app=FastAPI(title="CP PLUS Camera Console",version="1.0.0")
app.mount("/static",StaticFiles(directory="static"),name="static")
bridge:Optional[WebSocket]=None
bridge_lock=asyncio.Lock()
pending={}
last_bridge_status="Not connected"
bridge_connected_at=None

class AssistantRequest(BaseModel):
    question:str=Field(min_length=1,max_length=1000)
    api_key:str=Field(min_length=10,max_length=256)
    include_camera:bool=True
    model:str="gemini-3.8-flash"

class SpeakRequest(BaseModel):
    text:str=Field(min_length=1,max_length=500)
    provider:str="edge"
    api_key:str=""
    voice:str="Kore"
    style:str="Clear, natural, friendly announcement"

async def bridge_request(command,timeout=20):
    if bridge is None: raise HTTPException(503,"Laptop bridge is offline.")
    rid=uuid.uuid4().hex; loop=asyncio.get_running_loop(); fut=loop.create_future(); pending[rid]=fut
    try:
        await bridge.send_text(json.dumps({"type":"command","id":rid,**command}))
        return await asyncio.wait_for(fut,timeout)
    except asyncio.TimeoutError: raise HTTPException(504,"Laptop bridge timed out.")
    except HTTPException: raise
    except Exception as e: raise HTTPException(502,f"Bridge error: {type(e).__name__}: {e}")
    finally: pending.pop(rid,None)

@app.get("/",response_class=HTMLResponse)
async def home():
    with open("templates/index.html",encoding="utf-8") as f:return f.read()

@app.get("/health")
async def health(): return {"ok":True,"service":"cp-e35a-camera-talk","version":app.version}

@app.get("/api/status")
async def status():
    return {"server":"online","bridge":"connected" if bridge else "disconnected",
      "bridge_detail":last_bridge_status,"bridge_connected_at":bridge_connected_at,
      "camera":"not_tested","video":"not_started","talkback":"not_supported_until_camera_driver_is_verified"}

@app.post("/api/bridge/test")
async def bridge_test(): return await bridge_request({"action":"ping"},8)

@app.post("/api/camera/diagnostics")
async def camera_diagnostics(): return await bridge_request({"action":"diagnostics"},35)

@app.post("/api/camera/snapshot")
async def camera_snapshot():
    r=await bridge_request({"action":"snapshot"},30)
    if not r.get("ok"): raise HTTPException(502,r.get("error","Snapshot failed"))
    return {"ok":True,"mime_type":"image/jpeg","image_base64":r["image_base64"],"width":r.get("width"),"height":r.get("height"),"stream_url":"/api/camera/mjpeg"}

async def mjpeg_generator():
    boundary=b"--frame\r\n"
    while True:
        try:
            r=await bridge_request({"action":"snapshot"},25)
            if r.get("ok"):
                data=base64.b64decode(r["image_base64"])
                yield boundary+b"Content-Type: image/jpeg\r\nContent-Length: "+str(len(data)).encode()+b"\r\n\r\n"+data+b"\r\n"
            await asyncio.sleep(0.7)
        except Exception:
            await asyncio.sleep(2)
@app.get("/api/camera/mjpeg")
async def camera_mjpeg():
    if bridge is None: raise HTTPException(503,"Laptop bridge is offline.")
    return StreamingResponse(mjpeg_generator(),media_type="multipart/x-mixed-replace; boundary=frame",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})

@app.post("/api/camera/qr")
async def camera_qr(): return await bridge_request({"action":"qr_scan"},30)

@app.post("/api/camera/ptz")
async def camera_ptz(direction:str="stop",speed:float=0.45,duration:float=0.45):
    if direction not in {"left","right","up","down","stop"}: raise HTTPException(400,"Invalid PTZ direction")
    return await bridge_request({"action":"ptz_move","direction":direction,"speed":max(0.1,min(speed,1.0)),"duration":max(0.15,min(duration,1.2))},20)

@app.post("/api/camera/ptz-test")
async def ptz_test(): return await bridge_request({"action":"ptz_test"},25)

@app.post("/api/camera/talkback-test")
async def talkback_test():
    r=await bridge_request({"action":"talkback_test"},15)
    return r

async def gemini_tts(text,key,voice,style):
    if not key: raise HTTPException(400,"Gemini API key is missing.")
    url=f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_TTS_MODEL}:generateContent"
    body={"contents":[{"parts":[{"text":text,"speech_metadata":{"style":style}}]}],
      "generationConfig":{"responseModalities":["AUDIO"],"speechConfig":{"voiceConfig":{"prebuiltVoiceConfig":{"voiceName":voice}}}}}
    async with httpx.AsyncClient(timeout=90) as c:
        r=await c.post(url,headers={"x-goog-api-key":key,"Content-Type":"application/json"},json=body)
    if r.is_error: raise HTTPException(502,f"Gemini HTTP {r.status_code}: {r.text[:900]}")
    data=r.json(); audio=None; mime="audio/wav"
    for candidate in data.get("candidates",[]):
        for part in candidate.get("content",{}).get("parts",[]):
            inline=part.get("inlineData") or part.get("inline_data") or {}
            if inline.get("data"):
                audio=inline["data"];mime=inline.get("mimeType") or inline.get("mime_type") or mime;break
        if audio:break
    if not audio:
        details=data.get("promptFeedback") or data.get("error") or data
        raise HTTPException(502,"Gemini returned no audio. Response: "+json.dumps(details)[:900])
    return base64.b64decode(audio),mime

async def edge_audio(text,voice):
    v=voice if voice.startswith(("en-","ml-")) else "en-IN-PrabhatNeural"
    chunks=[]
    async for item in edge_tts.Communicate(text,v).stream():
        if item["type"]=="audio":chunks.append(item["data"])
    audio=b"".join(chunks)
    if not audio:raise HTTPException(502,"Edge TTS returned empty audio.")
    return audio,"audio/mpeg"

@app.post("/api/assistant")
async def gemini_assistant(req:AssistantRequest):
    prompt=("You are Gemini, a concise helpful home camera assistant. Answer the user's question. "
            "When a camera image is supplied, describe only visible evidence, do not identify people, "
            "do not infer sensitive traits, and clearly state uncertainty. "
            "If the frame does not show the requested information, say so.\nQuestion: "+req.question)
    parts=[{"text":prompt}]
    if req.include_camera:
        snap=await bridge_request({"action":"snapshot"},30)
        if snap.get("ok") and snap.get("image_base64"):
            parts.append({"inline_data":{"mime_type":"image/jpeg","data":snap["image_base64"]}})
    url=f"https://generativelanguage.googleapis.com/v1beta/models/{req.model}:generateContent"
    async with httpx.AsyncClient(timeout=90) as client:
        response=await client.post(url,headers={"x-goog-api-key":req.api_key,"Content-Type":"application/json"},
          json={"contents":[{"parts":parts}],"generationConfig":{"temperature":0.3,"maxOutputTokens":700}})
    if response.is_error: raise HTTPException(502,f"Gemini HTTP {response.status_code}: {response.text[:700]}")
    data=response.json()
    answer="".join(p.get("text","") for p in data.get("candidates",[{}])[0].get("content",{}).get("parts",[])).strip()
    if not answer: raise HTTPException(502,"Gemini returned no text answer.")
    return {"ok":True,"answer":answer,"model":req.model,"camera_used":len(parts)>1}

@app.post("/api/speak")
async def speak(req:SpeakRequest):
    if req.provider.lower()=="gemini":audio,mime=await gemini_tts(req.text.strip(),req.api_key.strip(),req.voice,req.style)
    elif req.provider.lower()=="edge":audio,mime=await edge_audio(req.text.strip(),req.voice)
    else:raise HTTPException(400,"Provider not supported.")
    delivered=False
    if bridge is not None:
        try:
            await bridge.send_text(json.dumps({"type":"speak_audio","text":req.text,"audio_format":mime,"audio_base64":base64.b64encode(audio).decode()}))
            delivered=True
        except Exception:pass
    return Response(audio,media_type=mime,headers={"X-TTS-Provider":req.provider,"X-Bridge-Delivery":str(delivered).lower(),"X-Camera-Playback":"not-supported"})

@app.websocket("/ws/bridge")
async def bridge_ws(ws:WebSocket):
    global bridge,bridge_connected_at,last_bridge_status
    await ws.accept(); token=ws.query_params.get("token","")
    if not BRIDGE_TOKEN or not secrets.compare_digest(token,BRIDGE_TOKEN):
        await ws.close(code=1008,reason="Invalid bridge token");return
    async with bridge_lock:
        old=bridge;bridge=ws
    if old and old is not ws:
        try:await old.close()
        except Exception:pass
    bridge_connected_at=time.strftime("%Y-%m-%d %H:%M:%S UTC",time.gmtime())
    last_bridge_status="Authenticated laptop bridge connected."
    try:
        await ws.send_text(json.dumps({"type":"hello","message":"Bridge authenticated"}))
        while True:
            d=json.loads(await ws.receive_text())
            if d.get("type")=="result":
                f=pending.get(str(d.get("id","")))
                if f and not f.done():f.set_result(d)
            elif d.get("type")=="status":last_bridge_status=str(d.get("message",""))[:500]
    except (WebSocketDisconnect,json.JSONDecodeError):pass
    finally:
        async with bridge_lock:
            if bridge is ws:bridge=None
        last_bridge_status="Laptop bridge disconnected"
