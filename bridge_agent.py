import asyncio, base64, json, os, socket, time
import cv2
import websockets
from dotenv import load_dotenv

load_dotenv()
RENDER_WS_URL = os.getenv("RENDER_WS_URL", "").strip()
BRIDGE_TOKEN = os.getenv("BRIDGE_TOKEN", "").strip()
CAMERA_RTSP_URL = os.getenv("CAMERA_RTSP_URL", "").strip()

def snapshot():
    if not CAMERA_RTSP_URL:
        return {"ok": False, "error": "CAMERA_RTSP_URL is missing in .env"}
    old = os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS")
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp|stimeout;7000000"
    cap = None
    try:
        cap = cv2.VideoCapture(CAMERA_RTSP_URL, cv2.CAP_FFMPEG)
        if not cap.isOpened():
            return {"ok": False, "error": "Could not open RTSP stream. Check camera IP, port, credentials and RTSP URL."}
        ok, frame = cap.read()
        if not ok or frame is None:
            return {"ok": False, "error": "RTSP opened but no video frame arrived."}
        h, w = frame.shape[:2]
        if w > 1280:
            frame = cv2.resize(frame, (1280, int(h * 1280 / w)))
        ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok: return {"ok": False, "error": "JPEG encoding failed."}
        return {"ok": True, "image_base64": base64.b64encode(encoded.tobytes()).decode("ascii"), "width": int(frame.shape[1]), "height": int(frame.shape[0])}
    except Exception as exc:
        return {"ok": False, "error": f"Camera read failed: {type(exc).__name__}: {exc}"}
    finally:
        if cap is not None: cap.release()
        if old is None: os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS", None)
        else: os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = old

async def handle(ws):
    print("Connected to Render. Waiting for website tests…")
    await ws.send(json.dumps({"type": "status", "message": f"Laptop bridge online on {socket.gethostname()}"}))
    async for raw in ws:
        msg = json.loads(raw)
        if msg.get("type") == "hello":
            print("Render:", msg.get("message", "Bridge accepted"))
        elif msg.get("type") == "command":
            action = msg.get("action")
            if action == "ping":
                result = {"ok": True, "message": "Laptop is connected to Render and responding.", "computer": socket.gethostname(), "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            elif action == "snapshot":
                result = await asyncio.to_thread(snapshot)
            else:
                result = {"ok": False, "error": "Unsupported bridge command."}
            await ws.send(json.dumps({"type": "result", "id": msg.get("id"), **result}))
        elif msg.get("type") == "speak_audio":
            # This confirms delivery to the laptop only; it does NOT play through the camera speaker.
            print(f"Received generated speech audio ({msg.get('audio_format')}); camera playback is not implemented.")
            await ws.send(json.dumps({"type": "status", "message": "Speech audio reached laptop bridge; camera speaker playback is not implemented."}))

async def main():
    if not RENDER_WS_URL or not BRIDGE_TOKEN:
        raise SystemExit("Set RENDER_WS_URL and BRIDGE_TOKEN in .env before starting.")
    url = RENDER_WS_URL.rstrip("/") + "/ws/bridge?token=" + BRIDGE_TOKEN
    while True:
        try:
            print("Connecting to Render…")
            async with websockets.connect(url, ping_interval=20, ping_timeout=20, max_size=20*1024*1024) as ws:
                await handle(ws)
        except KeyboardInterrupt:
            break
        except Exception as exc:
            print(f"Connection lost: {type(exc).__name__}: {exc}. Retrying in 5 seconds.")
            await asyncio.sleep(5)

if __name__ == "__main__":
    asyncio.run(main())
