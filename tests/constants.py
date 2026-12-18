KNOWN_FAILING = {
    "apps/measure-anything": {
        "reason": (
            "Requires an OAK4 with RGB, stereo depth, and an accelerometer; "
            "pinned SciPy 1.15.3 and NumPy 2.2.6 lack Python 3.14 wheels"
        ),
        "rules": {
            "or": [
                {"platform": ["rvc2"]},
                {"python_version": ["3.14"]},
            ]
        },
    },
    "apps/focused-vision": {
        "reason": "RVC4 models required.",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "apps/object-volume-measurement-3d": {
        "reason": "RVC4 models required.",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "apps/people-demographics-and-sentiment-analysis": {
        "reason": "RVC4 models required.",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "apps/machine-pov-proximity-alert": {
        "reason": "RVC4 models required.",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "apps/dino-tracking": {
        "reason": "RVC4 models required.",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "apps/qr-tiling": {
        "reason": "RVC4 model required. Peripheral test environments on Windows and macOS cannot load the zbar shared library",
        "rules": {
            "or": [
                {"platform": ["rvc2"]},
                {"and": [{"mode": ["peripheral"]}, {"os": ["win", "mac"]}]},
            ],
        },
    },
    "apps/llamacpp-vlm": {
        "reason": "Not supported for peripheral; RVC4 only app",
        "rules": {
            "or": [
                {"mode": ["peripheral"]},
                {"platform": ["rvc2"]},
            ],
        },
    },
    "apps/visual-decision-model": {
        "reason": "RVC4 standalone only; peripheral mode and RVC2 are unsupported",
        "rules": {
            "or": [
                {"mode": ["peripheral"]},
                {"platform": ["rvc2"]},
            ],
        },
    },
    "apps/okvis2-voxel-map": {
        "reason": "RVC4 standalone only (builds the OKVIS2-X SLAM runner on the device); peripheral mode and RVC2 are unsupported",
        "rules": {
            "or": [
                {"mode": ["peripheral"]},
                {"platform": ["rvc2"]},
            ],
        },
    },
    "apps/onnxruntime-track-anything": {
        "reason": "Not supported for peripheral; RVC4 only app",
        "rules": {"or": [{"platform": ["rvc2"]}, {"mode": ["peripheral"]}]},
    },
    "apps/ros/ros-driver-basic": {
        "reason": "Needs ros base image",
        "rules": {"and": [{"mode": ["peripheral"]}]},
    },
    "apps/ros/ros-driver-custom-workspace": {
        "reason": "Needs ros base image",
        "rules": {"and": [{"mode": ["peripheral"]}]},
    },
    "apps/ros/ros-driver-rgb-pcl": {
        "reason": "Needs ros base image",
        "rules": {"and": [{"mode": ["peripheral"]}]},
    },
    "apps/ros/ros-driver-spatial-bb": {
        "reason": "Needs ros base image",
        "rules": {"and": [{"mode": ["peripheral"]}]},
    },
    "tutorials/multiple-devices/multi-device-birds-eye-view": {
        "reason": "Test suite doesn't support multi-device testing",
        "rules": {"and": [{"platform": "all"}]},
    },
    "tutorials/multiple-devices/multi-device-point-cloud": {
        "reason": "Test suite doesn't support multi-device testing",
        "rules": {"and": [{"platform": "all"}]},
    },
    "tutorials/multiple-devices/multi-device-calibration": {
        "reason": "Test suite doesn't support multi-device testing",
        "rules": {"and": [{"platform": "all"}]},
    },
    "tutorials/multiple-devices/multi-device-preview": {
        "reason": "Discovery skips IP-only devices by default; RVC4 needs --include-ip or --devices.",
        "rules": {"and": [{"platform": ["rvc4"]}]},
    },
    "tutorials/multiple-devices/spatial-detection-fusion": {
        "reason": "Test suite doesn't support multi-device testing",
        "rules": {"and": [{"platform": "all"}]},
    },
    "tutorials/multiple-devices/multi-device-stitch-nn": {
        "reason": "Test suite doesn't support multi-device testing",
        "rules": {"and": [{"platform": "all"}]},
    },
    "custom-frontend/open-vocabulary-object-detection": {
        "reason": "RVC4 models required.",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "integrations/rerun": {
        "reason": "rerun-sdk 0.44 requires Python 3.11 or newer",
        "rules": {"and": [{"python_version": ["3.10"]}]},
    },
    "apps/data-collection": {
        "reason": "RVC4 models required.",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "apps/box-measurement": {
        "reason": "RVC4 models required.",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "integrations/roboflow-dataset": {
        "reason": "Can't run without arguments (e.g. roboflow api-key)",
        "rules": {"and": [{"platform": "all"}]},
    },
    "integrations/roboflow-workflow": {
        "reason": "Requires Roboflow credentials and workflow configuration; pinned Inference dependencies do not support Python 3.14",
        "rules": {
            "or": [
                {"platform": "all"},
                {"python_version": ["3.14"]},
            ],
        },
    },
    "neural-networks/speech-recognition/whisper-tiny-en": {
        "reason": "Complex example, works only on RVC4",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "neural-networks/object-detection/yolo-world": {
        "reason": "Complex example, works only on RVC4",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "neural-networks/ocr/license-plate-recognition": {
        "reason": "Complex example, works only on RVC4",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "neural-networks/object-detection/thermal-detection": {
        "reason": "Needs thermal camera",
        "rules": {"and": [{"platform": "all"}]},
    },
    "neural-networks/depth-estimation/foundation-stereo": {
        "reason": "Requires a lot of host compute to run. No matching distribution found for onnxruntime-gpu>=1.19.0 for MacOS",
        "rules": {"or": [{"mode": ["standalone"]}, {"os": ["mac"]}]},
    },
    "neural-networks/depth-estimation/neural-depth": {
        "reason": "Model only available for RVC4",
        "rules": {"and": [{"platform": ["rvc2"]}]},
    },
    "neural-networks/depth-estimation/neural-depth/host_eval": {
        "reason": "Validation script, not an actual example",
        "rules": {"and": [{"platform": "all"}]},
    },
    "integrations/hub-snaps-events": {
        "reason": "Missing token, please set DEPTHAI_HUB_API_KEY environment variable or use setToken method",
        "rules": {"and": [{"platform": "all"}]},
    },
    "depth-measurement/measurement-3d/tof-pointcloud": {
        "reason": "ToF cameras are only of the RVC2 variant",
        "rules": {"and": [{"platform": ["rvc4"]}]},
    },
    "depth-measurement/triangulation": {
        "reason": "Can't sync outputs inside Triangulation node",
        "rules": {"and": [{"platform": ["rvc4"]}]},
    },
    "streaming/on-device-encoding": {
        "reason": "Cannot open include file: 'libavutil/mathematics.h'",
        "rules": {"and": [{"os": ["win"]}]},
    },
    "streaming/webrtc-streaming": {
        "reason": "Cannot open include file: 'libavutil/mathematics.h'",
        "rules": {"and": [{"os": ["win"]}]},
    },
    "streaming/rtsp-streaming": {
        "reason": "PyCairo installation issues",
        "rules": {"and": [{"platform": "all"}]},
    },
    "streaming/poe-mqtt": {
        "reason": "Needs backend connection sometimes, flaky to test.",
        "rules": {"and": [{"platform": "all"}]},
    },
    "tutorials/qr-with-tiling": {
        "reason": "The test environments on Windows and macOS lack the zbar shared library",
        "rules": {"and": [{"os": ["win", "mac"]}]},
    },
    "tutorials/play-encoded-stream": {
        "reason": "Missing bindings for RVC2 in Script node. Cannot open include file for Windows",
        "rules": {"or": [{"platform": ["rvc2"]}, {"os": ["win"]}]},
    },
    "tutorials/uvc-camera-input": {
        "reason": "Needs an external UVC camera visible to OpenCV at runtime",
        "rules": {"and": [{"platform": "all"}]},
    },
}

IGNORED_WARNINGS = [
    "The issued warnings are orientative, based on optimal settings for a single network, if multiple networks are running in parallel the optimal settings may vary",
    "Did not get the input image sizes from the imageIn input. Defaulting to 416 x 416",
    "Network compiled for 8 shaves, maximum available",
    "UserWarning: Specified provider 'TensorrtExecutionProvider' is not in available",
    "UserWarning: Specified provider 'CUDAExecutionProvider' is not in available",
    "Sync node has been trying to sync for",
]

STARTUP_TIMEOUT_SECONDS = {
    "neural-networks/speech-recognition/whisper-tiny-en": 900,
    # A cold build downloads the GGUF models and the frontend toolchain.
    "apps/llamacpp-vlm": 900,
    "apps/visual-decision-model": 900,
    # A cold build compiles OKVIS2-X on the device.
    "apps/okvis2-voxel-map": 3600,
}
