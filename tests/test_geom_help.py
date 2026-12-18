import numpy as np

from cjio import geom_help


class TestGeomHelp:
    def test_get_normal_newell(self):
        square = np.array(
            [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [1.0, 1.0, 0.0],
                [0.0, 1.0, 0.0],
            ]
        )
        normal, valid = geom_help.get_normal_newell(square)
        assert valid
        assert np.allclose(normal, [0.0, 0.0, 1.0])

    def test_get_normal_newell_rejects_collapsed_face(self):
        face = [[0, 1, 2, 3], [0, 1]]
        normal, valid = geom_help.get_normal_newell(face)
        assert not valid
        assert np.allclose(normal, [0.0, 0.0, 0.0])