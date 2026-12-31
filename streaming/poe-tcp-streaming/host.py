import logging
import socket

import cv2
import numpy as np
from utils.host_arguments import initialize_argparser

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_, args = initialize_argparser()


def receive_jpegs(connection):
    marker = b"ABCDE "
    max_size = 1920 * 1440 * 3
    data = bytearray()
    while chunk := connection.recv(65536):
        data.extend(chunk)
        while len(data) >= 32:
            try:
                if not data.startswith(marker):
                    raise ValueError
                float(data[6:24])  # Validate the timestamp.
                size = int(data[24:32])
                if not 0 < size <= max_size:
                    raise ValueError
            except ValueError:
                logger.warning("Skipping invalid frame header")
                start = data.find(marker, 1)
                # The marker can span two reads.
                del data[: start if start >= 0 else 1 - len(marker)]
                continue
            if len(data) < 32 + size:
                break
            yield data[32 : 32 + size]
            del data[: 32 + size]


def send_lens_pos(socket, value):
    # Leave 28 bytes for other data user might want to send to the device, eg. exposure/iso setting
    header = f"{str(value).ljust(3)},{''.ljust(28)}"  # 32 bytes in total.
    logger.info("Setting manual focus to %s", value)
    socket.sendall(bytes(header, encoding="ascii"))


def send_autofocus(socket):
    header = f"AUT,{''.ljust(28)}"  # 32 bytes in total.
    logger.info("Setting autofocus")
    socket.sendall(bytes(header, encoding="ascii"))


if args.mode == "client":
    sock = socket.socket()
    sock.connect((args.address, 9876))
    connection = sock
else:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("0.0.0.0", 9876))
    sock.listen()
    logger.info("Waiting for connection")
    connection, client = sock.accept()

lens_pos = 100

try:
    for img in receive_jpegs(connection):
        try:
            frame = cv2.imdecode(np.frombuffer(img, dtype=np.uint8), cv2.IMREAD_COLOR)
        except cv2.error as e:
            logger.warning("Skipping invalid JPEG: %s", e)
            continue
        if frame is None:
            logger.warning("Skipping invalid JPEG")
            continue
        cv2.imshow("Color", frame)

        key = cv2.waitKey(1)
        if key == ord("q"):
            break
        elif key == ord(".") and lens_pos < 255:
            lens_pos += 1
            send_lens_pos(connection, lens_pos)
        elif key == ord(",") and 0 < lens_pos:
            lens_pos -= 1
            send_lens_pos(connection, lens_pos)
        elif key == ord("a"):
            send_autofocus(connection)
except OSError as e:
    logger.error("Connection closed: %s", e)
finally:
    if connection is not sock:
        connection.close()
    sock.close()
