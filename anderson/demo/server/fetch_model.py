"""Download the emotion2vec+ base ONNX export (~373 MB) into demo/models/."""
import hashlib
import urllib.request

from .scorers import MODELS

REPO = "https://huggingface.co/pankotaro/emotion2vec-plus-base-onnx/resolve/main/"
FILES = {
    "emotion2vec_plus_base.onnx": "a9ddcc2f4254c3da1dc2a51ea5e38df32e2a84724519e343499f05f0ea2b3506",
    "emotion2vec_head.json": None,
    "LICENSE": None,
}


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    MODELS.mkdir(exist_ok=True)
    for name, digest in FILES.items():
        dest = MODELS / name
        if not dest.exists():
            print(f"downloading {name} ...")
            urllib.request.urlretrieve(REPO + name, dest)
        if digest and sha256(dest) != digest:
            dest.unlink()
            raise SystemExit(f"{name}: checksum mismatch, deleted; try again")
    print(f"model ready in {MODELS}")


if __name__ == "__main__":
    main()
