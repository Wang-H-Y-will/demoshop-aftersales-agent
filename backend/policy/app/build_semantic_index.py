"""Explicit online model preparation; queries never download or rebuild."""
import argparse
import json
from app.config import DATA_DIR
from app.env_paths import ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--download-model", action="store_true")
    args = parser.parse_args()
    from app.embeddings import MODEL, MODEL_FILE
    if args.download_model:
        from huggingface_hub import HfApi, snapshot_download
        revision = HfApi().model_info(MODEL).sha
        snapshot_download(MODEL, revision=revision, cache_dir=str(ROOT / ".cache/huggingface/hub"),
                          allow_patterns=["*.json", "*.txt", "*.model", "*.safetensors", "1_Pooling/*", "modules.json"],
                          ignore_patterns=["onnx/*", "openvino/*"])
        MODEL_FILE.write_text(json.dumps({"model": MODEL, "revision": revision}, indent=2), encoding="utf-8")
    if not MODEL_FILE.exists():
        raise RuntimeError("Prepare model once with --download-model")
    from app.semantic_store import build
    print(json.dumps(build(), indent=2))


if __name__ == "__main__":
    main()
