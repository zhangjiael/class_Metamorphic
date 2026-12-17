"""Download a pinned, MIT-licensed ClassEval-Pro snapshot without replacing other data."""

import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

COMMIT = "6ec785c7068e0e7d36374e2890ebf473f88dd306"


def main():
    root = Path(__file__).resolve().parents[1] / "data/classeval_pro/raw"
    root.mkdir(parents=True, exist_ok=True)
    base = f"https://raw.githubusercontent.com/ian-Kappa/ClassEval-Pro/{COMMIT}/"
    for name in ("data.json", "LICENSE"):
        with urlopen(base + name, timeout=60) as response:
            content = response.read()
        path = root / name
        if path.exists() and path.read_bytes() != content:
            raise RuntimeError(f"Refusing to overwrite different content: {path}")
        path.write_bytes(content)
    content = (root / "data.json").read_bytes()
    metadata = {
        "repository": "https://github.com/ian-Kappa/ClassEval-Pro",
        "commit": COMMIT,
        "url": base + "data.json",
        "sha256": hashlib.sha256(content).hexdigest(),
        "tasks": len(json.loads(content)),
    }
    (root / "source.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(root)


if __name__ == "__main__":
    main()
