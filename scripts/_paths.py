from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


def repo_path(*parts):
    return str(REPO_ROOT.joinpath(*parts))
