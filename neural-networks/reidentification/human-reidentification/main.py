import logging
from pathlib import Path

import depthai as dai
from depthai_nodes.node import ParsingNeuralNetwork, GatherData, FrameCropper

from utils.arguments import initialize_argparser
from utils.identification import IdentificationNode

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

REQ_WIDTH, REQ_HEIGHT = (
    768,
    768,
)  # we are requesting larger input size than required because we want to keep some resolution for the second stage model

_, args = initialize_argparser()

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
platform = device.getPlatform().name
logger.info(f"Platform: {platform}")

frame_type = (
    dai.ImgFrame.Type.BGR888i if platform == "RVC4" else dai.ImgFrame.Type.BGR888p
)

if not args.fps_limit:
    args.fps_limit = 2 if platform == "RVC2" else 10
    logger.info(
        f"\nFPS limit set to {args.fps_limit} for {platform} platform. If you want to set a custom FPS limit, use the --fps_limit flag.\n"
    )


with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    if args.identify == "pose":
        det_model_description = dai.NNModelDescription.fromYamlFile(
            f"scrfd_person_detection_25g.{platform}.yaml"
        )
        rec_model_description = dai.NNModelDescription.fromYamlFile(
            f"osnet_imagenet.{platform}.yaml"
        )
        CSIM = 0.8
    elif args.identify == "face":
        det_model_description = dai.NNModelDescription.fromYamlFile(
            f"scrfd_face_detection_10g.{platform}.yaml"
        )
        rec_model_description = dai.NNModelDescription.fromYamlFile(
            f"arcface_lfw.{platform}.yaml"
        )
        CSIM = 0.1
    else:
        raise ValueError("Unknown identify option provided.")

    if args.cos_similarity_threshold:
        CSIM = args.cos_similarity_threshold  # override default

    # detection model
    det_model_nn_archive = dai.NNArchive(dai.getModelFromZoo(det_model_description))

    # recognition model
    rec_nn_archive = dai.NNArchive(dai.getModelFromZoo(rec_model_description))

    # media/camera input
    if args.media_path:
        replay = pipeline.create(dai.node.ReplayVideo)
        replay.setReplayVideoFile(Path(args.media_path))
        replay.setOutFrameType(frame_type)
        replay.setLoop(True)
        if args.fps_limit:
            replay.setFps(args.fps_limit)
        replay.setSize(REQ_WIDTH, REQ_HEIGHT)
    else:
        cam = pipeline.create(dai.node.Camera).build()
        cam_out = cam.requestOutput(
            size=(REQ_WIDTH, REQ_HEIGHT), type=frame_type, fps=args.fps_limit
        )
    input_node_out = replay.out if args.media_path else cam_out

    # resize to det model input size
    resize_node = pipeline.create(dai.node.ImageManip)
    resize_node.setMaxOutputFrameSize(REQ_WIDTH * REQ_HEIGHT * 3)
    resize_node.initialConfig.setOutputSize(
        det_model_nn_archive.getInputWidth(), det_model_nn_archive.getInputHeight()
    )
    resize_node.initialConfig.setReusePreviousImage(False)
    resize_node.inputImage.setBlocking(True)
    input_node_out.link(resize_node.inputImage)

    det_nn: ParsingNeuralNetwork = pipeline.create(ParsingNeuralNetwork).build(
        resize_node.out, det_model_nn_archive
    )

    crop_node = (
        pipeline.create(FrameCropper)
        .fromImgDetections(
            inputImgDetections=det_nn.out,
            outputSize=(
                rec_nn_archive.getInputWidth(),
                rec_nn_archive.getInputHeight(),
            ),
        )
        .build(
            inputImage=input_node_out,
        )
    )

    rec_nn: ParsingNeuralNetwork = pipeline.create(ParsingNeuralNetwork).build(
        crop_node.out, rec_nn_archive
    )

    if platform == "RVC2" and args.identify == "face":
        # SCRFD and ArcFace crash when sharing one NCE per inference on RVC2.
        for nn in (det_nn, rec_nn):
            nn.setNumInferenceThreads(1)
            nn.setNumNCEPerInferenceThread(2)

    # detections and recognitions sync
    gather_data_node = pipeline.create(GatherData).build(
        cameraFps=args.fps_limit,
        inputData=rec_nn.out,
        inputReference=det_nn.out,
    )

    # idenfication
    id_node = pipeline.create(IdentificationNode).build(gather_data_node.out, csim=CSIM)

    # Visualizer
    visualizer.addTopic("Video", det_nn.passthrough, "images")
    visualizer.addTopic("Objects", id_node.out, "images")

    # Start Pipeline
    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key. Exiting...")
            break
