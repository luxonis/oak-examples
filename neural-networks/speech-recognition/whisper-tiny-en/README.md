# (OAK 4 Only) Speech Recognition

On an OAK 4, [Whisper Tiny EN Network](https://models.luxonis.com/luxonis/whisper-tiny-en/0aaf1b77-761b-44d6-893c-c473ca463186) transcribes a spoken command. The first color name in the transcript sets the camera LED and tints the video. If the command contains no recognized color, the LED stays as it was.

## Demo

![demo](assets/demo.gif)

## Pipeline description

The audio encoder converts a recording into a spectrogram. The Whisper encoder processes it on the device. The host initializes the decoder with the start token, empty caches and an index of zero. Each step feeds the predicted token and updated caches back into the decoder until it returns the end token. The annotation node displays the recognized color and sends it to the LED control script.

The example recognizes red, green, blue, yellow, cyan, magenta, white, black, orange, pink, purple and brown.

## Usage

Use `--audio_file` to transcribe a recording once at startup. In peripheral mode, press `r` in the viewer to record five seconds from the host microphone. You can also record a new command after playing a file.

| Option               | Effect                                                                                           |
| -------------------- | ------------------------------------------------------------------------------------------------ |
| `-d`, `--device`     | Select a camera by name, device ID or IP address.                                                |
| `-a`, `--audio_file` | Read an audio file. The [sample commands](assets/audio_files/) include a request for a blue LED. |
| `--file_only`        | Disable microphone recording. This option requires `--audio_file`.                               |

### Ubuntu prerequisites

Whisper uses FFmpeg to decode files. To check for missing libraries, run `ffmpeg -version` in the shell you use for the example. If a custom library path causes a conflict, run FFmpeg with its system libraries. Only microphone input needs PortAudio.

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

To test file input without a microphone, run the bundled blue LED command.

```bash
python3 main.py --device <device_ip> --audio_file assets/audio_files/command_LED_blue.mp3 --file_only
```

## Standalone Mode

The standalone app runs on the OAK 4 and transcribes the yellow LED command by default. The viewer still shows the recording prompt. Pressing `r` has no effect because the app sets `--file_only`.

Install [oakctl](https://docs.luxonis.com/software-v3/oak-apps/oakctl) before running the app.

```bash
oakctl connect <DEVICE_IP>
oakctl app run .
```

To use a different recording, change the `--audio_file` path in [oakapp.toml](oakapp.toml). See the [app configuration guide](https://docs.luxonis.com/software-v3/oak-apps/configuration/) for details.
