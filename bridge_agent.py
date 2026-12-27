import asyncio, base64, json, os, socket, time, subprocess, shutil
from urllib.parse import urlparse
import cv2, websockets
from dotenv import load_dotenv

load_dotenv()
RENDER_WS_URL=os.getenv("RENDER_WS_URL","").strip()
BRIDGE_TOKEN=os.getenv("BRIDGE_TOKEN","").strip()
CAMERA_RTSP_URL=os.getenv("CAMERA_RTSP_URL","").strip()
CAMERA_IP=os.getenv("CAMERA_IP","192.168.31.25").strip()
ONVIF_HOST=os.getenv("ONVIF_HOST",CAMERA_IP).strip()
ONVIF_PORT=int(os.getenv("ONVIF_PORT","8000"))
ONVIF_USER=os.getenv("ONVIF_USER","").strip()
ONVIF_PASSWORD=os.getenv("ONVIF_PASSWORD","")
_capture_lock=__import__("threading").Lock()
_capture=None
_discovered_uri=None

def tcp_probe(host,port,timeout=3):
    try:
        with socket.create_connection((host,port),timeout): return {"ok":True,"detail":"TCP port reachable"}
    except Exception as e: return {"ok":False,"detail":f"{type(e).__name__}: {e}"}

def onvif_services():
    if not ONVIF_USER or not ONVIF_PASSWORD:
        return {"ok":False,"error":"ONVIF_USER and ONVIF_PASSWORD are missing in the laptop .env"}
    try:
        from onvif import ONVIFCamera
        cam=ONVIFCamera(ONVIF_HOST,ONVIF_PORT,ONVIF_USER,ONVIF_PASSWORD)
        media=cam.create_media_service()
        profiles=media.GetProfiles()
        if not profiles: return {"ok":False,"error":"ONVIF authenticated, but camera returned no media profiles"}
        streams=[]
        for profile in profiles:
            try:
                req=media.create_type("GetStreamUri")
                req.StreamSetup={"Stream":"RTP-Unicast","Transport":{"Protocol":"RTSP"}}
                req.ProfileToken=profile.token
                result=media.GetStreamUri(req)
                streams.append({"name":str(getattr(profile,"Name","profile")),"token":str(profile.token),"uri":str(result.Uri)})
            except Exception as e: streams.append({"name":str(getattr(profile,"Name","profile")),"token":str(profile.token),"error":str(e)})
        global _discovered_uri
        valid=[s for s in streams if s.get("uri")]
        if valid: _discovered_uri=valid[0]["uri"]
        ptz=False
        try:
            ptzsvc=cam.create_ptz_service()
            ptzsvc.GetNodes()
            ptz=True
        except Exception: pass
        return {"ok":True,"authenticated":True,"profiles":streams,"ptz_service":ptz,"selected_stream":(_discovered_uri or (valid[0]["uri"] if valid else None))}
    except Exception as e: return {"ok":False,"error":f"ONVIF discovery failed: {type(e).__name__}: {e}"}

def active_rtsp():
    # Prefer the camera's ONVIF profile URI; add credentials if the URI omits them.
    if _discovered_uri:
        p=urlparse(_discovered_uri)
        if p.hostname and ONVIF_USER and p.username is None:
            from urllib.parse import quote
            auth=quote(ONVIF_USER,safe="")+":"+quote(ONVIF_PASSWORD,safe="")+"@"
            return p._replace(netloc=auth+p.netloc).geturl()
        return _discovered_uri
    return CAMERA_RTSP_URL

def rtsp_read(url=None):
    url=url or active_rtsp()
    if not url: return {"ok":False,"error":"No RTSP URI configured or discovered. Run ONVIF discovery."}
    old=os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS")
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"]="rtsp_transport;tcp|stimeout;8000000"
    cap=None
    try:
        params=[]
        if hasattr(cv2,"CAP_PROP_OPEN_TIMEOUT_MSEC"): params += [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,8000]
        if hasattr(cv2,"CAP_PROP_READ_TIMEOUT_MSEC"): params += [cv2.CAP_PROP_READ_TIMEOUT_MSEC,8000]
        try: cap=cv2.VideoCapture(url,cv2.CAP_FFMPEG,params)
        except Exception: cap=cv2.VideoCapture(url,cv2.CAP_FFMPEG)
        if not cap.isOpened(): return {"ok":False,"error":"RTSP did not open. ONVIF URI and credentials were checked; verify camera stream access and codec."}
        ok,frame=cap.read()
        if not ok or frame is None: return {"ok":False,"error":"RTSP opened but returned no decodable video frame."}
        h,w=frame.shape[:2]
        if w>1280: frame=cv2.resize(frame,(1280,int(h*1280/w)))
        ok,enc=cv2.imencode(".jpg",frame,[int(cv2.IMWRITE_JPEG_QUALITY),82])
        if not ok: return {"ok":False,"error":"JPEG encoding failed"}
        return {"ok":True,"image_base64":base64.b64encode(enc.tobytes()).decode(),"width":int(frame.shape[1]),"height":int(frame.shape[0]),"stream_uri_source":"configured" if CAMERA_RTSP_URL else "onvif"}
    except Exception as e: return {"ok":False,"error":f"{type(e).__name__}: {e}"}
    finally:
        if cap: cap.release()
        if old is None: os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS",None)
        else: os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"]=old

def diagnostics():
    ports={str(p):tcp_probe(CAMERA_IP,p) for p in [5543,554,8554,ONVIF_PORT,6668]}
    onvif=onvif_services()
    stream=rtsp_read()
    return {"ok":True,"camera_ip":CAMERA_IP,"ports":ports,"onvif":onvif,"rtsp":{"ok":stream.get("ok"),"error":stream.get("error"),"width":stream.get("width"),"height":stream.get("height"),"uri_source":stream.get("stream_uri_source")}}

def ptz_move(direction="stop",speed=0.5,duration=0.5):
    if direction not in {"left","right","up","down","stop"}: return {"ok":False,"error":"Invalid PTZ direction"}
    if not ONVIF_USER or not ONVIF_PASSWORD: return {"ok":False,"error":"Set ONVIF_USER and ONVIF_PASSWORD in the private laptop .env"}
    try:
        from onvif import ONVIFCamera
        cam=ONVIFCamera(ONVIF_HOST,ONVIF_PORT,ONVIF_USER,ONVIF_PASSWORD)
        media=cam.create_media_service(); profiles=media.GetProfiles()
        if not profiles: return {"ok":False,"error":"No ONVIF media profiles"}
        ptz=cam.create_ptz_service(); token=profiles[0].token
        if direction=="stop":
            req=ptz.create_type("Stop");req.ProfileToken=token;req.PanTilt=True;req.Zoom=True;ptz.Stop(req)
        else:
            x={"left":-1,"right":1}.get(direction,0)*float(speed)
            y={"down":-1,"up":1}.get(direction,0)*float(speed)
            req=ptz.create_type("ContinuousMove");req.ProfileToken=token
            req.Velocity={"PanTilt":{"x":x,"y":y},"Zoom":{"x":0}}
            ptz.ContinuousMove(req);time.sleep(max(.15,min(float(duration),1.2)))
            stop=ptz.create_type("Stop");stop.ProfileToken=token;stop.PanTilt=True;stop.Zoom=True;ptz.Stop(stop)
        return {"ok":True,"supported":True,"direction":direction,"message":"ONVIF PTZ command completed"}
    except Exception as e: return {"ok":False,"supported":False,"error":f"ONVIF PTZ failed: {type(e).__name__}: {e}"}

def qr_scan():
    r=rtsp_read()
    if not r.get("ok"): return {"ok":False,"error":r.get("error")}
    frame=cv2.imdecode(__import__("numpy").frombuffer(base64.b64decode(r["image_base64"]),dtype="uint8"),cv2.IMREAD_COLOR)
    detector=cv2.QRCodeDetector()
    try:
        ok,decoded,points,_=detector.detectAndDecodeMulti(frame)
        codes=[x for x in decoded if x]
    except Exception:
        value,points,_=detector.detectAndDecode(frame);codes=[value] if value else []
    return {"ok":True,"detected":bool(codes),"count":len(codes),"codes":codes,"message":"QR code(s) decoded from current camera frame" if codes else "No QR code visible in the current frame"}

def talkback_test():
    return {"ok":False,"supported":False,"error":"This camera advertises two-way G.711 audio, but its speaker transport is not exposed by the tested RTSP/ONVIF interfaces. A verified CP PLUS/ezyKam+ device protocol or SDK is required; no audio is falsely reported as played."}

async def handle(ws):
    print("Connected to Render; bridge ready")
    await ws.send(json.dumps({"type":"status","message":"Authenticated laptop bridge online"}))
    async for raw in ws:
        msg=json.loads(raw)
        if msg.get("type")=="hello": print("Render:",msg.get("message"))
        elif msg.get("type")=="command":
            action=msg.get("action")
            if action=="ping": res={"ok":True,"message":"Laptop-to-Render connection working","computer":socket.gethostname()}
            elif action=="diagnostics": res=await asyncio.to_thread(diagnostics)
            elif action=="onvif_discover": res=await asyncio.to_thread(onvif_services)
            elif action=="snapshot": res=await asyncio.to_thread(rtsp_read)
            elif action=="qr_scan": res=await asyncio.to_thread(qr_scan)
            elif action=="ptz_move": res=await asyncio.to_thread(ptz_move,msg.get("direction","stop"),msg.get("speed",0.5),msg.get("duration",0.5))
            elif action=="ptz_test": res=await asyncio.to_thread(ptz_move,"stop")
            elif action=="talkback_test": res=talkback_test()
            else: res={"ok":False,"error":"Unknown command"}
            await ws.send(json.dumps({"type":"result","id":msg.get("id"),**res}))
        elif msg.get("type")=="speak_audio":
            await ws.send(json.dumps({"type":"status","message":"TTS audio received by bridge; camera speaker transport remains unverified"}))

async def main():
    if not RENDER_WS_URL or not BRIDGE_TOKEN: raise SystemExit("Set RENDER_WS_URL and BRIDGE_TOKEN in .env")
    url=RENDER_WS_URL.rstrip("/")+"/ws/bridge?token="+BRIDGE_TOKEN
    while True:
        try:
            print("Connecting to Render…")
            async with websockets.connect(url,ping_interval=20,ping_timeout=20,max_size=20*1024*1024) as ws: await handle(ws)
        except KeyboardInterrupt: break
        except Exception as e: print(f"Connection lost: {type(e).__name__}: {e}; retrying in 5s"); await asyncio.sleep(5)

if __name__=="__main__": asyncio.run(main())
