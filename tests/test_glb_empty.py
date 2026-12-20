import json
import struct

from cjio import cityjson


def test_export_empty_cityjson_to_valid_glb():
    cm = cityjson.CityJSON(
        j={
            "type": "CityJSON",
            "version": "2.0",
            "transform": {
                "scale": [1.0, 1.0, 1.0],
                "translate": [0.0, 0.0, 0.0],
            },
            "CityObjects": {},
            "vertices": [],
        }
    )
    glb = cm.export2glb().getvalue()

    assert len(glb) >= 20
    magic, version, length = struct.unpack_from("<4sII", glb, 0)
    assert magic == b"glTF"
    assert version == 2
    assert length == len(glb)

    chunk_length, chunk_type = struct.unpack_from("<I4s", glb, 12)
    assert chunk_type == b"JSON"
    assert chunk_length % 4 == 0
    assert 20 + chunk_length == len(glb)

    gltf = json.loads(glb[20 : 20 + chunk_length].decode("utf-8"))
    assert gltf["asset"]["version"] == "2.0"
    assert len(gltf["scenes"]) == 1