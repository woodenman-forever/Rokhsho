"""Install and verify the official Linux build during Render builds."""
import hashlib
import shutil
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

import chess
import chess.engine

NAME = "stockfish-linux-x86-64-universal"
URL = f"https://github.com/official-stockfish/Stockfish/releases/download/sf_19/{NAME}.tar.gz"
SHA256 = "9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f"


def install():
    target = Path(__file__).resolve().parent / "stockfish" / "stockfish"
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryFile() as archive:
        with urlopen(URL, timeout=120) as response:
            shutil.copyfileobj(response, archive)
        archive.seek(0)
        if hashlib.file_digest(archive, "sha256").hexdigest() != SHA256:
            raise RuntimeError("Stockfish checksum mismatch")
        archive.seek(0)
        with tarfile.open(fileobj=archive) as package:
            with package.extractfile("stockfish/" + NAME) as binary, target.open("wb") as out:
                shutil.copyfileobj(binary, out)
    target.chmod(0o755)
    with chess.engine.SimpleEngine.popen_uci(str(target), timeout=20) as engine:
        engine.configure({"Threads": 1, "Hash": 16})
        board = chess.Board()
        result = engine.analyse(board, chess.engine.Limit(depth=6))
        if result["pv"][0] not in board.legal_moves:
            raise RuntimeError("Invalid engine response")
        print(engine.id["name"], "ready")


if __name__ == "__main__":
    install()
