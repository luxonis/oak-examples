import logging
from typing import Callable

import depthai as dai
import cv2

LOGGER = logging.getLogger(__name__)


def _load_pyzbar_decoder():
    try:
        from pyzbar.pyzbar import decode as pyzbar_decode

        return pyzbar_decode, None
    except Exception as exc:
        return None, exc


def _load_zxing_decoder():
    try:
        import zxingcpp

        return zxingcpp, None
    except Exception as exc:
        return None, exc


_PYZBAR_DECODE, _PYZBAR_LOAD_ERROR = _load_pyzbar_decoder()
_ZXINGCPP, _ZXINGCPP_LOAD_ERROR = _load_zxing_decoder()


class BarcodeDecoder(dai.node.HostNode):
    """
    Custom host node that receives ImgFrame messages,
    runs barcode decoding backends on the host and emits one MessageGroup per
    processed crop, including an empty group when decoding fails.
    """

    _logged_backend_status = False

    def __init__(self):
        super().__init__()

        if not BarcodeDecoder._logged_backend_status:
            if _PYZBAR_DECODE is None and _ZXINGCPP is None:
                LOGGER.warning(
                    "No barcode decoder backend is available. pyzbar failed to load (%s) "
                    "and zxing-cpp failed to load (%s). The example will run without host-side decoding.",
                    _PYZBAR_LOAD_ERROR,
                    _ZXINGCPP_LOAD_ERROR,
                )
            elif _PYZBAR_DECODE is None and _ZXINGCPP is not None:
                LOGGER.warning(
                    "pyzbar is unavailable (%s). Falling back to zxing-cpp for barcode decoding.",
                    _PYZBAR_LOAD_ERROR,
                )
            elif _ZXINGCPP is None and _PYZBAR_DECODE is not None:
                LOGGER.warning(
                    "zxing-cpp is unavailable (%s). Using pyzbar only for barcode decoding.",
                    _ZXINGCPP_LOAD_ERROR,
                )

            BarcodeDecoder._logged_backend_status = True

    def build(self, crops: dai.Node.Output) -> "BarcodeDecoder":
        self.link_args(crops)
        # Skip queued crops when decoding falls behind the live preview.
        self.inputs["crop"].setBlocking(False)
        return self

    def process(self, crop: dai.ImgFrame) -> None:
        result = dai.MessageGroup()
        for index, payload in enumerate(
            decode_frame_with_available_backends(crop.getCvFrame())
        ):
            buf = dai.Buffer()
            buf.setData(payload)
            buf.setTimestamp(crop.getTimestamp())
            buf.setTimestampDevice(crop.getTimestampDevice())
            buf.setSequenceNum(crop.getSequenceNum())
            result[f"{index:05d}"] = buf

        result.setTimestamp(crop.getTimestamp())
        result.setTimestampDevice(crop.getTimestampDevice())
        result.setSequenceNum(crop.getSequenceNum())
        self.out.send(result)


def decode_frame_with_available_backends(cv_frame) -> list[bytes]:
    decoders: list[tuple[str, Callable]] = []
    if _PYZBAR_DECODE is not None:
        decoders.append(("pyzbar", _decode_with_pyzbar))
    if _ZXINGCPP is not None:
        decoders.append(("zxing-cpp", _decode_with_zxing))

    for backend_name, decoder in decoders:
        try:
            decoded_payloads = decoder(cv_frame)
        except Exception as exc:
            LOGGER.warning("Barcode decoder backend '%s' failed: %s", backend_name, exc)
            continue

        if decoded_payloads:
            return decoded_payloads

    return []


def _decode_with_pyzbar(cv_frame) -> list[bytes]:
    if _PYZBAR_DECODE is None:
        return []

    gray = cv2.cvtColor(cv_frame, cv2.COLOR_BGR2GRAY)
    barcodes = _PYZBAR_DECODE(gray)

    if not barcodes:
        for rotation in (
            cv2.ROTATE_90_COUNTERCLOCKWISE,
            cv2.ROTATE_180,
            cv2.ROTATE_90_CLOCKWISE,
        ):
            rotated = cv2.rotate(gray, rotation)
            barcodes = _PYZBAR_DECODE(rotated)
            if barcodes:
                break

    if not barcodes:
        barcodes = _PYZBAR_DECODE(cv2.bitwise_not(gray))

    return [bytes(barcode.data) for barcode in barcodes if barcode.data]


def _decode_with_zxing(cv_frame) -> list[bytes]:
    if _ZXINGCPP is None:
        return []

    barcodes = _ZXINGCPP.read_barcodes(
        cv_frame,
        try_rotate=True,
        try_invert=True,
    )
    return [bytes(barcode.bytes) for barcode in barcodes if barcode.bytes]
