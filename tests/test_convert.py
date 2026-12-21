import pytest
import os

from cjio import convert, cityjson


@pytest.fixture(
    scope="function", params=[("rotterdam", "rotterdam_subset.json"), ("delft.json",)]
)
def several_cms(data_dir, request):
    p = os.path.join(data_dir, *request.param)
    with open(p, "r") as f:
        yield cityjson.CityJSON(file=f)


class TestGltf:
    @pytest.mark.slow
    def test_convert_to_glb(self, several_cms):
        _ = several_cms.export2glb()

    def test_debug_den_haag_glb(self, data_dir):
        p = os.path.join(data_dir, "DH_01_subs.city.json")
        with open(p, "r") as f:
            cm = cityjson.CityJSON(file=f)
        _ = cm.export2glb()

    def test_debug_delft_glb(self, data_dir, data_output_dir):
        # CityJSON v1.1
        p = os.path.join(data_dir, "DH_01_subs.city.json")
        with open(p, "r") as f:
            cm = cityjson.CityJSON(file=f)
        glb = cm.export2glb(do_triangulate=False)
        glb.seek(0)
        with open(f"{data_output_dir}/DH_01_subs.glb", mode="wb") as bo:
            bo.write(glb.getvalue())


class TestB3dm:
    @pytest.mark.slow
    def test_convert_to_b3dm(self, delft):
        glb = delft.export2glb()
        _ = convert.to_b3dm(delft, glb)


def _read_glb_json_and_bin(glb):
    import json
    import struct

    glb.seek(0)
    data = glb.getvalue()
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF" and version == 2 and length == len(data)
    json_len, json_type = struct.unpack_from("<I4s", data, 12)
    assert json_type == b"JSON"
    gltf = json.loads(data[20 : 20 + json_len].decode("utf-8"))
    bin_start = 20 + json_len
    bin_len, bin_type = struct.unpack_from("<I4s", data, bin_start)
    assert bin_type == b"BIN\x00"
    return gltf, data[bin_start + 8 : bin_start + 8 + bin_len]


def test_glb_keeps_large_translation_on_root_node():
    import numpy as np

    # Large projected coordinates (e.g. EPSG:28992) would lose centimetre
    # details when stored as float32 positions.
    world_vertices = np.array(
        [
            [500000.000, 400000.000, 10.125],
            [500000.123, 400000.000, 10.125],
            [500000.000, 400000.123, 10.125],
            [500000.000, 400000.000, 10.625],
        ]
    )
    cm = cityjson.CityJSON(
        j={
            "type": "CityJSON",
            "version": "2.0",
            "CityObjects": {
                "b": {
                    "type": "Building",
                    "geometry": [
                        {
                            "type": "MultiSurface",
                            "lod": "1",
                            "boundaries": [[[0, 1, 2]], [[0, 1, 3]], [[0, 2, 3]]],
                        }
                    ],
                }
            },
            "vertices": world_vertices.tolist(),
        }
    )
    glb = cm.export2glb()
    gltf, binary = _read_glb_json_and_bin(glb)

    root_matrix = gltf["nodes"][0]["matrix"]
    origin_y_up = np.array(root_matrix[12:15], dtype=np.float64)
    # Convert the stored translation from glTF y-up coordinates back to z-up.
    model_origin = np.array(
        [origin_y_up[0], -origin_y_up[2], origin_y_up[1]], dtype=np.float64
    )

    pos_accessor_id = gltf["meshes"][0]["primitives"][0]["attributes"]["POSITION"]
    accessor = gltf["accessors"][pos_accessor_id]
    buffer_view = gltf["bufferViews"][accessor["bufferView"]]
    pos = np.frombuffer(
        binary,
        dtype="<f4",
        count=accessor["count"] * 3,
        offset=buffer_view.get("byteOffset", 0),
    ).reshape(-1, 3).astype(np.float64)

    # Local coordinates stay small and preserve the millimetre offsets.
    assert np.ptp(pos, axis=0).max() < 1.0
    reconstructed = pos + model_origin
    for expected in world_vertices:
        assert np.min(np.linalg.norm(reconstructed - expected, axis=1)) < 1e-5
