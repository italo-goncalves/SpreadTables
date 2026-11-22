import os
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.dirname(HERE))
SAMPLES = os.path.join(os.path.dirname(os.path.dirname(HERE)), "samples")

from spreadtables_kernel import fileio  # noqa: E402
from spreadtables_kernel.board import Board  # noqa: E402


def import_file(board: Board, name: str) -> str:
    path = os.path.join(SAMPLES, name)
    df, changes, code = fileio.read(path)
    board.begin("import_file")
    c = board.add_table(df, os.path.splitext(name)[0], origin={"type": "source", "file": path, "read_code": code},
                        changes=changes)
    board.commit()
    board.recompute()
    return c.id


@pytest.fixture
def board():
    return Board()


@pytest.fixture
def mpg(board):
    return import_file(board, "mpg.csv")


@pytest.fixture
def iris(board):
    return import_file(board, "iris.csv")


def col(board, card, name):
    return board.cards[card].cols.id(name)
