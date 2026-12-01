import logging
from pathlib import Path

import depthai as dai
from depthai_nodes.node import ParsingNeuralNetwork, GatherData, FrameCropper

from utils.annotation_node import OCRAnnotationNode
from utils.arguments import initialize_argparser
from utils.host_process_detections import CropConfigsCreator

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

REQ_WIDTH, REQ_HEIGHT = (
    1152,
    640,
)  # we are requesting larger input size than required because we want to keep some resolution for the second stage model

_, args = initialize_argparser()

visualizer = dai.RemoteConnection(httpPort=8082)
device = dai.Device(dai.DeviceInfo(args.device)) if args.device else dai.Device()
platform = device.getPlatform().name
logger.info(f"Platform: {platform}")

frame_type = (
    dai.ImgFrame.Type.BGR888i if platform == "RVC4" else dai.ImgFrame.Type.BGR888p
)

if args.fps_limit is None:
    args.fps_limit = 5 if platform == "RVC2" else 30
    logger.info(
        f"\nFPS limit set to {args.fps_limit} for {platform} platform. If you want to set a custom FPS limit, use the --fps_limit flag.\n"
    )

with dai.Pipeline(device) as pipeline:
    logger.info("Creating pipeline...")

    # text detection model
    det_model_description = dai.NNModelDescription.fromYamlFile(
        f"paddle_text_detection.{platform}.yaml"
    )
    det_model_nn_archive = dai.NNArchive(dai.getModelFromZoo(det_model_description))
    det_model_w, det_model_h = det_model_nn_archive.getInputSize()

    # text recognition model
    rec_model_description = dai.NNModelDescription.fromYamlFile(
        f"paddle_text_recognition.{platform}.yaml"
    )
    rec_model_nn_archive = dai.NNArchive(dai.getModelFromZoo(rec_model_description))
    rec_model_w, rec_model_h = rec_model_nn_archive.getInputSize()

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
    resize_node.initialConfig.setOutputSize(det_model_w, det_model_h)
    resize_node.initialConfig.setReusePreviousImage(False)
    input_node_out.link(resize_node.inputImage)

    det_nn: ParsingNeuralNetwork = pipeline.create(ParsingNeuralNetwork).build(
        resize_node.out, det_model_nn_archive
    )
    det_nn.setNumPoolFrames(30)

    source_metadata = pipeline.create(dai.node.Script)
    source_metadata.setScript("""
while True:
    source = node.inputs["source"].get()
    metadata = ImgFrame(0)
    metadata.setWidth(source.getWidth())
    metadata.setHeight(source.getHeight())
    metadata.setTransformation(source.getTransformation())
    metadata.setTimestamp(source.getTimestamp())
    metadata.setTimestampDevice(source.getTimestampDevice())
    metadata.setSequenceNum(source.getSequenceNum())
    node.outputs["metadata"].send(metadata)
""")
    input_node_out.link(source_metadata.inputs["source"])
    source_metadata.outputs["metadata"].setPossibleDatatypes(
        [(dai.DatatypeEnum.ImgFrame, True)]
    )

    # detection processing and crops config creation
    crop_configs_creator = pipeline.create(CropConfigsCreator)
    crop_configs_creator.build(
        det_nn.out,
        source_metadata.outputs["metadata"],
        (rec_model_w, rec_model_h),
        resize_mode=dai.ImageManipConfig.ResizeMode.LETTERBOX,
        confidence_threshold=args.detection_confidence,
        min_crop_width=args.min_crop_width,
        min_crop_height=args.min_crop_height,
    )

    crop_node = (
        pipeline.create(FrameCropper)
        .fromManipConfigs(
            inputManipConfigs=crop_configs_creator.config_output,
            maxOutputFrameSize=rec_model_w * rec_model_h * 3,
            waitForConfig=True,
        )
        .build(input_node_out)
    )

    ocr_nn: ParsingNeuralNetwork = pipeline.create(ParsingNeuralNetwork).build(
        crop_node.out, rec_model_nn_archive
    )
    ocr_nn.setNumPoolFrames(30)
    ocr_nn.input.setMaxSize(30)

    # detections and recognitions sync
    gather_data_node = pipeline.create(GatherData).build(
        cameraFps=args.fps_limit,
        inputData=ocr_nn.out,
        inputReference=crop_configs_creator.detections_output,
    )

    # video encoding
    video_encode_manip = pipeline.create(dai.node.ImageManip)
    video_encode_manip.setMaxOutputFrameSize(REQ_WIDTH * REQ_HEIGHT * 3)
    video_encode_manip.initialConfig.setOutputSize(REQ_WIDTH, REQ_HEIGHT)
    video_encode_manip.initialConfig.setFrameType(dai.ImgFrame.Type.NV12)
    input_node_out.link(video_encode_manip.inputImage)

    # Match annotation coordinates to the final displayed frame.
    annotation_node = pipeline.create(OCRAnnotationNode).build(
        video_encode_manip.out,
        gather_data_node.out,
        min_confidence=args.recognition_confidence,
        min_text_length=args.min_text_length,
    )

    video_encoder = pipeline.create(dai.node.VideoEncoder)
    video_encoder.setMaxOutputFrameSize(REQ_WIDTH * REQ_HEIGHT * 3)
    video_encoder.setDefaultProfilePreset(
        args.fps_limit, dai.VideoEncoderProperties.Profile.H264_MAIN
    )
    annotation_node.frame_output.link(video_encoder.input)

    # visualization
    visualizer.addTopic("Video", video_encoder.out)
    visualizer.addTopic("Text", annotation_node.text_annotations_output)

    logger.info("Pipeline created.")
    pipeline.start()
    logger.info("Pipeline started.")
    visualizer.registerPipeline(pipeline)

    while pipeline.isRunning():
        key = visualizer.waitKey(1)
        if key == ord("q"):
            logger.info("Got q key. Exiting...")
            break
