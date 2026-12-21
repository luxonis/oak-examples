import logging
from tokenizers import Tokenizer
from tqdm import tqdm
import os
import requests
import numpy as np
from depthai_nodes.runtime import onnx_qnn_session

logger = logging.getLogger(__name__)

QUANT_ZERO_POINT = 90.0
QUANT_SCALE = 0.003925696481


def extract_text_embeddings(class_names, max_num_classes=80):
    tokenizer_json_path = download_tokenizer(
        url="https://huggingface.co/openai/clip-vit-base-patch32/resolve/main/tokenizer.json",
        save_path="tokenizer.json",
    )

    tokenizer = Tokenizer.from_file(tokenizer_json_path)
    tokenizer.enable_padding(
        pad_id=tokenizer.token_to_id("<|endoftext|>"), pad_token="<|endoftext|>"
    )
    encodings = tokenizer.encode_batch(class_names)

    text_onnx = np.array([e.ids for e in encodings], dtype=np.int64)
    attention_mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)

    textual_onnx_model_path = "clip_textual_hf.onnx"
    download_base_model(
        model_slug="luxonis/yolo-world-l:clip-textual-hf",
        local_filename=textual_onnx_model_path,
    )

    session_textual = _make_textual_session(textual_onnx_model_path, *text_onnx.shape)
    textual_output = session_textual.run(
        None,
        {
            session_textual.get_inputs()[0].name: text_onnx,
            "attention_mask": attention_mask,
        },
    )[0]

    quantized = (textual_output / QUANT_SCALE + QUANT_ZERO_POINT).astype(np.uint8)
    text_features = np.empty((1, 512, max_num_classes), dtype=np.uint8)
    text_features[:, :, : len(class_names)] = quantized.T
    # On INT8, zero padding can outscore real prompts. Ties favor the first class.
    text_features[:, :, len(class_names) :] = quantized[0, :, None]

    del session_textual

    return text_features


def _make_textual_session(model_path, batch_size, seq_len):
    """Create a QNN session using the standalone app's NPU runtime."""
    logger.info(
        "Preparing text encoder for QNN; the first run may take a few minutes while the model graph is optimized.",
    )
    session = onnx_qnn_session(
        _fix_input_shapes(model_path, batch_size, seq_len), fp16=True
    )
    logger.info(f"Text encoder session ready; providers={session.get_providers()}.")
    return session


def _fix_input_shapes(model_path, batch_size, seq_len):
    """The QNN EP needs static shapes; pin the dynamic dims (cached on disk)."""
    import onnx
    from onnxruntime.tools.onnx_model_utils import make_dim_param_fixed

    fixed_path = f"{os.path.splitext(model_path)[0]}_{batch_size}x{seq_len}.onnx"
    if not os.path.exists(fixed_path):
        model = onnx.load(model_path)
        make_dim_param_fixed(model.graph, "batch_size", batch_size)
        make_dim_param_fixed(model.graph, "sequence_length", seq_len)
        onnx.save(model, fixed_path)
    return fixed_path


def download_tokenizer(url, save_path):
    if not os.path.exists(save_path):
        logger.info(f"Downloading tokenizer config from {url}...")
        with open(save_path, "wb") as f:
            f.write(requests.get(url).content)
    return save_path


def download_base_model(model_slug: str, local_filename: str):
    model_name_slug = model_slug.split("/")[-1].split(":")[0]
    model_variant_slug = model_slug.split("/")[-1].split(":")[1]

    model_res = requests.get(
        "https://easyml.cloud.luxonis.com/models/api/v1/models",
        params={"slug": model_name_slug, "is_public": True},
    )
    model_id = model_res.json()[0]["id"]
    variant_res = requests.get(
        "https://easyml.cloud.luxonis.com/models/api/v1/modelVersions",
        params={
            "model_id": model_id,
            "variant_slug": model_variant_slug,
            "is_public": True,
        },
    )
    model_variant_id = variant_res.json()[0]["id"]
    download_res = requests.get(
        f"https://easyml.cloud.luxonis.com/models/api/v1/modelVersions/{model_variant_id}/download",
    )
    download_link = download_res.json()[0]["download_link"]
    download_file(download_link, local_filename)


def download_file(download_link: str, local_filename: str):
    with requests.get(download_link, stream=True) as r:
        r.raise_for_status()

        total_size = int(r.headers.get("content-length", 0))
        block_size = 8192  # 8KB chunks
        progress_bar = tqdm(
            total=total_size, unit="iB", unit_scale=True, desc=local_filename
        )

        # Write to a temporary file first, so an interrupted download does not leave a
        # truncated model behind that is then reused as "cached" on every later run.
        partial_filename = local_filename + ".part"
        with open(partial_filename, "wb") as f:
            for chunk in r.iter_content(chunk_size=block_size):
                if chunk:
                    f.write(chunk)
                    progress_bar.update(len(chunk))
        progress_bar.close()
        os.replace(partial_filename, local_filename)
