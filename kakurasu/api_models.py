"""Request models for the HTTP API. Validation happens here, at the boundary,
so malformed input becomes a 422 rather than a crash inside a solver."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

MIN_N = 4
MAX_N = 15
Difficulty = Literal["easy", "medium", "hard"]


class Clues(BaseModel):
    rows: list[int] = Field(min_length=1, max_length=MAX_N)
    cols: list[int] = Field(min_length=1, max_length=MAX_N)

    @model_validator(mode="after")
    def _square_and_nonnegative(self):
        if len(self.rows) != len(self.cols):
            raise ValueError("rows and cols must have the same length")
        if any(v < 0 for v in self.rows) or any(v < 0 for v in self.cols):
            raise ValueError("clues must be non-negative")
        # A clue above max_clue(n) is deliberately accepted: it is a valid
        # request with no solution, answered with solution=null.
        return self

    @property
    def n(self) -> int:
        return len(self.rows)


class NewPuzzleRequest(BaseModel):
    n: int = Field(ge=MIN_N, le=MAX_N)
    difficulty: Optional[Difficulty] = None
    seed: Optional[int] = None


class Toggles(BaseModel):
    forward_check: bool = True
    propagate: bool = True
    white_first: bool = True
    fewest_first: bool = True


class _Timed(BaseModel):
    # Applies per solver pass (the untraced pass and the traced pass each get it).
    timeout_s: float = Field(default=20.0, gt=0, le=120)


class BacktrackingRequest(_Timed):
    clues: Clues
    options: Toggles = Field(default_factory=Toggles)
    trace: bool = False


class SatRequest(_Timed):
    clues: Clues
    trace: bool = False


class RevealRequest(_Timed):
    clues: Clues


class ValidateRequest(BaseModel):
    clues: Clues
    grid: list[list[Literal[0, 1]]]

    @model_validator(mode="after")
    def _grid_matches_clues(self):
        n = self.clues.n
        if len(self.grid) != n or any(len(r) != n for r in self.grid):
            raise ValueError(f"grid must be {n}x{n} to match the clues")
        return self
