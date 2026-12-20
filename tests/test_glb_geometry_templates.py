import json
import struct

import numpy as np

from cjio import cityjson


def _parse_glb(glb):
    data = glb.getvalue()
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF"
    assert version == 2
    assert length == len(data)

    chunks = []
    offset = 12
    while offset < len(data):
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        chunks.append((chunk_type, data[offset : offset + chunk_length]))
        offset += chunk_length

    json_chunk = next(content for ctype, content in chunks if ctype == 0x4E4F534A)
    bin_chunk = next(content for ctype, content in chunks if ctype == 0x004E4942)
    return json.loads(json_chunk), bin_chunk


def _read_accessor(gltf, binary, accessor_index, dtype, components):
    accessor = gltf["accessors"][accessor_index]
    buffer_view = gltf["bufferViews"][accessor["bufferView"]]
    offset = buffer_view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    byte_length = accessor["count"] * components * np.dtype(dtype).itemsize
    values = np.frombuffer(binary[offset : offset + byte_length], dtype=dtype)
    return values.reshape(accessor["count"], components)


def _make_instance_cityjson(triangulated_template=False):
    if triangulated_template:
        boundaries = [[[0, 1, 2]], [[0, 2, 3]]]
    else:
        boundaries = [[[0, 1, 2, 3]]]
    return {
        "type": "CityJSON",
        "version": "2.0",
        "transform": {
            "scale": [0.1, 0.1, 0.1],
            "translate": [100.0, 200.0, 300.0],
        },
        "CityObjects": {
            "tree-1": {
                "type": "SolitaryVegetationObject",
                "geometry": [
                    {
                        "type": "GeometryInstance",
                        "template": 0,
                        "boundaries": [0],
                        "transformationMatrix": [
                            2, 0, 0, 1,
                            0, 2, 0, 2,
                            0, 0, 2, 3,
                            0, 0, 0, 1,
                        ],
                    }
                ],
            },
            "tree-2": {
                "type": "SolitaryVegetationObject",
                "geometry": [
                    {
                        "type": "GeometryInstance",
                        "template": 0,
                        "boundaries": [1],
                        "transformationMatrix": [
                            1, 0, 0, 0,
                            0, 1, 0, 0,
                            0, 0, 1, 0,
                            0, 0, 0, 1,
                        ],
                    }
                ],
            },
        },
        "vertices": [[0, 0, 0], [100, 0, 0]],
        "geometry-templates": {
            "templates": [
                {
                    "type": "MultiSurface",
                    "lod": "1",
                    "boundaries": boundaries,
                }
            ],
            "vertices-templates": [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [1.0, 1.0, 0.0],
                [0.0, 1.0, 0.0],
            ],
        },
    }


def _assert_instance_meshes(gltf, binary):
    assert len(gltf["meshes"]) == 2
    positions_per_mesh = []
    for mesh in gltf["meshes"]:
        primitive = mesh["primitives"][0]
        positions = _read_accessor(
            gltf, binary, primitive["attributes"]["POSITION"], "<f4", 3
        )
        normals = _read_accessor(gltf, binary, primitive["attributes"]["NORMAL"], "<f4", 3)
        positions_per_mesh.append(positions)
        assert np.allclose(np.linalg.norm(normals, axis=1), 1.0)

    positions_by_mesh = [
        {tuple(p) for p in np.round(positions, 5).tolist()}
        for positions in positions_per_mesh
    ]
    assert positions_by_mesh[0] == {
        (101.0, 202.0, 303.0),
        (103.0, 202.0, 303.0),
        (103.0, 204.0, 303.0),
        (101.0, 204.0, 303.0),
    }
    assert positions_by_mesh[1] == {
        (110.0, 200.0, 300.0),
        (111.0, 200.0, 300.0),
        (111.0, 201.0, 300.0),
        (110.0, 201.0, 300.0),
    }


def test_geometry_instance_exported_with_transform():
    cm = cityjson.CityJSON(j=_make_instance_cityjson())
    gltf, binary = _parse_glb(cm.export2glb())
    _assert_instance_meshes(gltf, binary)


def test_geometry_instance_exported_without_retriangulation():
    cm = cityjson.CityJSON(j=_make_instance_cityjson(triangulated_template=True))
    gltf, binary = _parse_glb(cm.export2glb(do_triangulate=False))
    _assert_instance_meshes(gltf, binary)


def test_geometry_instance_with_unsupported_template_is_skipped():
    data = _make_instance_cityjson()
    data["geometry-templates"]["templates"][0]["type"] = "CompositeSolid"
    cm = cityjson.CityJSON(j=data)
    glb = cm.export2glb()
    gltf, _ = _parse_glb(glb)
    assert "meshes" not in gltf or len(gltf["meshes"]) == 0