from cjio import cityjson


def make_cityjson(scale, city_objects, vertices):
    return cityjson.CityJSON(
        j={
            "type": "CityJSON",
            "version": "2.0",
            "transform": {
                "scale": [scale, scale, scale],
                "translate": [0.0, 0.0, 0.0],
            },
            "CityObjects": city_objects,
            "vertices": vertices,
        }
    )


def make_building():
    return {
        "building-1": {
            "type": "Building",
            "geometry": [
                {
                    "type": "Solid",
                    "lod": "1.2",
                    "boundaries": [[[[0, 1, 2, 3]]]],
                }
            ],
        }
    }


def test_merge_with_empty_model_with_zero_scale():
    cm = make_cityjson(
        0.001,
        make_building(),
        [[0, 0, 0], [1000, 0, 0], [1000, 1000, 0], [0, 1000, 0]],
    )
    empty = make_cityjson(0.0, {}, [])
    assert cm.merge([empty]) is True
    assert set(cm.j["CityObjects"]) == {"building-1"}
    assert len(cm.j["vertices"]) == 4


def test_merge_into_zero_scale_base_model():
    base = make_cityjson(0.0, {}, [])
    other = make_cityjson(
        0.001,
        make_building(),
        [[0, 0, 0], [1000, 0, 0], [1000, 1000, 0], [0, 1000, 0]],
    )
    assert base.merge([other]) is True
    assert set(base.j["CityObjects"]) == {"building-1"}
    assert len(base.j["vertices"]) == 4