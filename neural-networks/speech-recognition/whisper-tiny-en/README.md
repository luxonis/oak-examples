# (OAK 4 Only) Speech Recognition

On an OAK 4, [Whisper Tiny EN Network](https://models.luxonis.com/luxonis/whisper-tiny-en/0aaf1b77-761b-44d6-893c-c473ca463186) transcribes a spoken command. The first color name in the transcript sets the camera LED and tints the video. If the command contains no recognized color, the LED stays as it was.

## Demo

![demo](assets/demo.gif)

## Pipeline description

The audio encoder converts a recording into a spectrogram. The Whisper encoder processes it on the device. The host initializes the decoder with the start token, empty caches and an index of zero. Each step feeds the predicted token and updated caches back into the decoder until it returns the end token. The annotation node displays the recognized color and sends it to the LED control script.

The example recognizes red, green, blue, yellow, cyan, magenta, white, black, orange, pink, purple and brown.

## Usage

In peripheral mode, press `r` in the viewer to record five seconds from the host microphone. With `--audio_file`, you can still record another command unless you pass `--file_only`.

```text
usage: main.py [-h] [-d DEVICE] [-a AUDIO_FILE] [--file_only]

options:
  -h, --help            show this help message and exit
  -d DEVICE, --device DEVICE
                        Camera name, device ID or IP address. (default: None)
  -a AUDIO_FILE, --audio_file AUDIO_FILE
                        Audio file to transcribe once at startup. (default:
                        None)
  --file_only           Disable microphone recording. Requires --audio_file.
                        (default: False)
```

### Ubuntu prerequisites

Install FFmpeg for audio files and PortAudio for microphone input.

```bash
sudo apt-get install ffmpeg libportaudio2
```

## Peripheral Mode

### Installation

You need to first prepare a **Python 3.12** environment (recommended) with the following packages installed:

- [DepthAI](https://pypi.org/project/depthai/),
- [DepthAI Nodes](https://pypi.org/project/depthai-nodes/).

You can simply install them by running:

```bash
pip install -r requirements.txt
```

### Examples

To record from the host microphone, start the example and press `r` in the viewer.

```bash
python3 main.py --device <device_ip>
```

To transcribe a [sample command](assets/audio_files/) without a microphone, run

```bash
python3 main.py --device <device_ip> --audio_file assets/audio_files/command_LED_blue.mp3 --file_only
```

## Standalone Mode

The standalone app transcribes the bundled yellow LED command on the OAK 4. It uses `--file_only`, so pressing `r` has no effect.

Install [oakctl](https://docs.luxonis.com/software-v3/oak-apps/oakctl) before running the app.

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

To use a different recording, change the `--audio_file` path in [oakapp.toml](oakapp.toml). See the [app configuration guide](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for details.
