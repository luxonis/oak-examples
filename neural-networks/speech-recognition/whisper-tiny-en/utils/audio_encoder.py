import logging

import depthai as dai
import numpy as np
from whisper.audio import log_mel_spectrogram, pad_or_trim

logger = logging.getLogger(__name__)


class AudioEncoder(dai.node.ThreadedHostNode):
    def __init__(self, audio: np.ndarray | None = None) -> None:
        super().__init__()
        self.output = self.createOutput()
        self.audio = audio

    def run(self) -> None:
        if self.audio is not None:
            mel_spectrogram = self._process_audio_array(self.audio)

            nn_data = dai.NNData()
            nn_data.addTensor(
                "audio", mel_spectrogram, dataType=dai.TensorInfo.DataType.FP16
            )
            self.output.send(nn_data)

    def _process_audio_array(self, audio_array: np.ndarray) -> np.ndarray:
        audio_array = pad_or_trim(audio_array)
        mel_spectrogram = log_mel_spectrogram(audio_array)
        mel_spectrogram = mel_spectrogram.unsqueeze(0).numpy().astype(np.float16)
        assert mel_spectrogram.shape == (
            1,
            80,
            3000,
        ), f"Expected shape (1, 80, 3000), got {mel_spectrogram.shape}"

        return mel_spectrogram

    def _record_audio_array(self, duration=5, samplerate=16000, channels=1):
        import sounddevice as sd

        try:
            audio = sd.rec(
                int(duration * samplerate),
                samplerate=samplerate,
                channels=channels,
                dtype="float32",
            )
            sd.wait()
        except sd.PortAudioError as exc:
            raise OSError(str(exc)) from exc
        logger.info("Audio recording complete.")
        return np.squeeze(audio)

    def handle_key_press(self, key: str) -> None:
        if key == -1:
            return

        key = chr(key)

        if key == "r":
            logger.info("Recording audio...")
            try:
                audio = self._record_audio_array()
            except (ImportError, OSError) as exc:
                logger.error(
                    "Cannot record from the microphone with PortAudio: %s", exc
                )
                return

            mel_spectrogram = self._process_audio_array(audio)

            nn_data = dai.NNData()
            nn_data.addTensor(
                "audio", mel_spectrogram, dataType=dai.TensorInfo.DataType.FP16
            )
            self.output.send(nn_data)
