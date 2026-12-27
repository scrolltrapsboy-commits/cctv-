# Local bridge status

Render cannot route to the camera's private LAN IP (192.168.31.25). A bridge on the home network is required. The server includes `/ws/bridge` and can dispatch generated MP3 audio to a connected bridge.

**Important:** this package does not yet contain a working CP-E35A TUTK/Tuya audio driver. Do not report camera talkback as working merely because the bridge connects. The real driver must implement the camera's authenticated speaker protocol (the supplied ezyKam+ APK indicates TUTK APIs: IOTC_Connect_ByUID_Parallel, avClientStart2, avServStart, avSendAudioData, SPEAKERSTART/STOP). The discovered TinyTuya v3.4 broadcast does not establish that Tuya LAN datapoints support audio.
