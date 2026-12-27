import asyncio,base64,json,os,socket,time,subprocess,shutil
from urllib.parse import urlparse
import cv2,websockets
from dotenv import load_dotenv
load_dotenv()
RENDER_WS_URL=os.getenv("RENDER_WS_URL","").strip()
BRIDGE_TOKEN=os.getenv("BRIDGE_TOKEN","").strip()
CAMERA_RTSP_URL=os.getenv("CAMERA_RTSP_URL","").strip()
ONVIF_HOST=os.getenv("ONVIF_HOST","192.168.31.25")
ONVIF_PORT=int(os.getenv("ONVIF_PORT","8000"))
ONVIF_USER=os.getenv("ONVIF_USER","")
ONVIF_PASSWORD=os.getenv("ONVIF_PASSWORD","")

def tcp_probe(host,port,timeout=3):
    try:
        with socket.create_connection((host,port),timeout):return {"ok":True,"detail":"TCP port reachable"}
    except Exception as e:return {"ok":False,"detail":f"{type(e).__name__}: {e}"}

def rtsp_read(url):
    if not url:return {"ok":False,"error":"CAMERA_RTSP_URL missing in .env"}
    old=os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS")
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"]="rtsp_transport;tcp|stimeout;8000000"
    cap=None
    try:
        cap=cv2.VideoCapture(url,cv2.CAP_FFMPEG)
        if not cap.isOpened():return {"ok":False,"error":"OpenCV/FFmpeg could not open RTSP. Verify RTSP username/password and path; inspect Diagnostics for TCP reachability."}
        ok,frame=cap.read()
        if not ok or frame is None:return {"ok":False,"error":"RTSP session opened but no video frame arrived (codec/stream/auth issue)."}
        h,w=frame.shape[:2]
        if w>1280:frame=cv2.resize(frame,(1280,int(h*1280/w)))
        ok,enc=cv2.imencode(".jpg",frame,[int(cv2.IMWRITE_JPEG_QUALITY),82])
        if not ok:return {"ok":False,"error":"JPEG encoding failed"}
        return {"ok":True,"image_base64":base64.b64encode(enc.tobytes()).decode(),"width":int(frame.shape[1]),"height":int(frame.shape[0])}
    except Exception as e:return {"ok":False,"error":f"{type(e).__name__}: {e}"}
    finally:
        if cap:cap.release()
        if old is None:os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS",None)
        else:os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"]=old

def diagnostics():
    host="192.168.31.25"
    parsed=urlparse(CAMERA_RTSP_URL) if CAMERA_RTSP_URL else None
    rtsp_port=parsed.port if parsed and parsed.port else 5543
    ports={str(p):tcp_probe(host,p) for p in [rtsp_port,8000,6668]}
    paths=[]
    if parsed:
        base=f"{parsed.scheme}://{parsed.netloc}"
        for path in ["/live/channel0","/live/channel1"]:
            u=base+path
            r=rtsp_read(u)
            paths.append({"path":path,"ok":r.get("ok",False),"error":r.get("error")})
            if r.get("ok"):break
    return {"ok":True,"camera_ip":host,"ports":ports,"rtsp_configured":bool(CAMERA_RTSP_URL),"rtsp_path_tests":paths,"rtsp_note":"Configured credentials are retained while testing both known stream paths."}

def ptz_test():
    return {"ok":False,"supported":False,"error":"PTZ driver is not configured in this bridge build. The camera ONVIF port is reachable, but authenticated ONVIF PTZ commands need verified camera credentials and SOAP profile setup."}

def talkback_test():
    p=tcp_probe(ONVIF_HOST,ONVIF_PORT)
    return {"ok":False,"supported":False,"onvif_port":p,"error":"Camera speaker talkback is not implemented. The camera's local RTSP audio is camera-to-laptop only; this test does not send audio to the speaker. A compatible CP PLUS/ezyKam+ P2P/TUTK speaker protocol driver is still required."}

async def handle(ws):
    print("Connected to Render; waiting for tests")
    await ws.send(json.dumps({"type":"status","message":"Laptop bridge online: "+socket.gethostname()}))
    async for raw in ws:
        msg=json.loads(raw)
        if msg.get("type")=="hello":print("Render:",msg.get("message"))
        elif msg.get("type")=="command":
            action=msg.get("action")
            if action=="ping":res={"ok":True,"message":"Laptop-to-Render connection is working","computer":socket.gethostname()}
            elif action=="diagnostics":res=await asyncio.to_thread(diagnostics)
            elif action=="snapshot":res=await asyncio.to_thread(rtsp_read,CAMERA_RTSP_URL)
            elif action=="ptz_test":res=await asyncio.to_thread(ptz_test)
            elif action=="talkback_test":res=await asyncio.to_thread(talkback_test)
            else:res={"ok":False,"error":"Unknown command"}
            await ws.send(json.dumps({"type":"result","id":msg.get("id"),**res}))
        elif msg.get("type")=="speak_audio":
            print("TTS payload received by laptop only; no camera playback driver.")
            await ws.send(json.dumps({"type":"status","message":"Audio generated; delivered to laptop only. Camera playback unsupported."}))

async def main():
    if not RENDER_WS_URL or not BRIDGE_TOKEN:raise SystemExit("Set RENDER_WS_URL and BRIDGE_TOKEN in .env")
    url=RENDER_WS_URL.rstrip("/")+"/ws/bridge?token="+BRIDGE_TOKEN
    while True:
        try:
            print("Connecting to Render…")
            async with websockets.connect(url,ping_interval=20,ping_timeout=20,max_size=20*1024*1024) as ws:await handle(ws)
        except KeyboardInterrupt:break
        except Exception as e:print(f"Connection lost: {type(e).__name__}: {e}; retrying in 5s");await asyncio.sleep(5)
if __name__=="__main__":asyncio.run(main())
