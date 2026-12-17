import logging
from pathlib import Path

import depthai as dai
from utils.arguments import initialize_argparser
from utils.decode_video_cv2 import DecodeVideoCV2
from utils.encoder_profiles import ENCODER_PROFILES

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()

if args.encode != "mjpeg":
    logger.info("OpenCV decoding only supports MJPEG. Using MJPEG encoding.")
    args.encode = "mjpeg"

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()


with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    platform = device.getPlatformAsString()

    if args.media_path:
        replay = pipeline.create(dai.node.ReplayVideo)
        replay.setReplayVideoFile(Path(args.media_path))
        replay.setOutFrameType(dai.ImgFrame.Type.NV12)
        replay.setLoop(True)
        cam_out = replay.out
    else:
        cam = pipeline.create(dai.node.Camera).build()
        cam_out = cam.requestOutput((1920, 1440), type=dai.ImgFrame.Type.NV12)

    encoder = pipeline.create(dai.node.VideoEncoder).build(
        input=cam_out,
        frameRate=args.fps_limit,
        profile=ENCODER_PROFILES[args.encode],
    )

    decoder = pipeline.create(DecodeVideoCV2).build(enc_out=encoder.bitstream)

    visualizer.addTopic("Video", decoder.out)
    logger.info("Pipeline created.")

    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key from the remote connection!")
            break
