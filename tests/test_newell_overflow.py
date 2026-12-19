import warnings

import numpy as np

from cjio import geom_help


def test_get_normal_newell_with_large_int64_coordinates():
    """Newell products must not overflow int64 for compressed large coordinates."""
    poly = np.array(
        [
            [0, 0, 0],
            [10**10, 0, 0],
            [10**10, 10**10, 0],
            [0, 10**10, 0],
        ],
        dtype=np.int64,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        normal, valid = geom_help.get_normal_newell(poly)
    assert valid
    np.testing.assert_allclose(normal, [0.0, 0.0, 1.0])