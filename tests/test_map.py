import math

from docsrag.map import Projection


def test_similar_vectors_stay_close():
    vectors = [[1, 0, 0, 0], [0.9, 0.1, 0, 0], [0, 0, 1, 0], [0, 0, 0.9, 0.1], [0, 1, 0, 1]]
    projection = Projection.fit(vectors)
    a, b, c = (projection.place(v) for v in vectors[:3])
    assert math.dist(a, b) < math.dist(a, c) / 3


def test_a_single_chunk_can_be_placed():
    projection = Projection.fit([[1.0, 2.0]])
    assert projection.place([1.0, 2.0]) == (0.0, 0.0, 0.0)
