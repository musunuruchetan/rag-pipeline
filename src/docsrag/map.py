"""Places every chunk in 3D so that the search can be seen.

The embedding of a chunk has hundreds of dimensions. Principal component analysis keeps the
three directions in which the chunks differ most. Much detail is lost, so chunks that look
close are only roughly similar. The search itself always uses the full vectors.
"""

from dataclasses import dataclass

import numpy as np

Point = tuple[float, float, float]


@dataclass(frozen=True)
class Projection:
    mean: np.ndarray
    axes: np.ndarray  # 3 rows, one per direction
    scale: float
    kept: float  # share of the variation that three dimensions still show

    @classmethod
    def fit(cls, vectors: list[list[float]]) -> "Projection":
        data = np.asarray(vectors, dtype=np.float64)
        mean = data.mean(axis=0)
        _, strengths, axes = np.linalg.svd(data - mean, full_matrices=False)
        axes = axes[:3]
        # The sign of each direction is arbitrary. Fixing it keeps the map the same every time.
        largest = np.abs(axes).argmax(axis=1)
        axes = axes * np.sign(axes[np.arange(len(axes)), largest])[:, None]
        # Most chunks end up between -1 and 1.
        spread = np.quantile(np.linalg.norm((data - mean) @ axes.T, axis=1), 0.95)
        variation = float((strengths**2).sum())
        kept = float((strengths[:3] ** 2).sum()) / variation if variation else 1.0
        return cls(mean, axes, float(spread) or 1.0, kept)

    def place(self, vector: list[float]) -> Point:
        point = (np.asarray(vector) - self.mean) @ self.axes.T / self.scale
        x, y, z = (*(round(float(value), 4) for value in point), 0.0, 0.0, 0.0)[:3]
        return x, y, z
