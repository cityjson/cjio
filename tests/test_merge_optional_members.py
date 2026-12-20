import copy

import pytest

from cjio import cityjson


def _model(objects, attributes=None, transform=True, translate=(0.0, 0.0, 0.0)):
    j = {
        "type": "CityJSON",
        "version": "2.0",
        "CityObjects": objects,
        "vertices": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        "metadata": {"referenceSystem": "https://www.opengis.net/def/crs/EPSG/0/7415"},
    }
    if transform:
        j["vertices"] = [[0, 0, 0], [10, 0, 0], [0, 10, 0]]
        j["transform"] = {
            "scale": [0.001, 0.001, 0.001],
            "translate": list(translate),
        }
    return cityjson.CityJSON(j=j)


def _solid(lod="2.0"):
    return {
        "type": "Solid",
        "lod": lod,
        "boundaries": [[[[0, 1, 2]]]],
    }


def test_merge_initializes_missing_attributes_on_existing_cityobject():
    target = _model({"building": {"type": "Building", "geometry": [_solid()]}})
    source = _model(
        {
            "building": {
                "type": "Building",
                "attributes": {"height": 12.5, "nested": {"year": 2020}},
                "geometry": [_solid()],
            }
        }
    )

    assert target.merge([source])

    attrs = target.j["CityObjects"]["building"]["attributes"]
    assert attrs == {"height": 12.5, "nested": {"year": 2020}}
    # merged attribute values must not alias the source model
    attrs["nested"]["year"] = 2021
    assert source.j["CityObjects"]["building"]["attributes"]["nested"]["year"] == 2020


def test_merge_handles_missing_geometry_on_either_cityobject():
    # Existing object has geometry, incoming object has none.
    target = _model({"building": {"type": "Building", "geometry": [_solid()]}})
    source = _model(
        {"building": {"type": "Building", "attributes": {"name": "empty"}}}
    )
    assert target.merge([source])
    assert len(target.j["CityObjects"]["building"]["geometry"]) == 1
    assert target.j["CityObjects"]["building"]["attributes"] == {"name": "empty"}

    # Existing object has no geometry, incoming object contributes one.
    target = _model(
        {
            "building": {"type": "Building", "attributes": {"name": "existing"}},
            "other": {"type": "Building", "geometry": [_solid()]},
        }
    )
    source = _model(
        {"building": {"type": "Building", "geometry": [_solid()]}},
        translate=(10.0, 0.0, 0.0),
    )
    assert target.merge([source])
    geometries = target.j["CityObjects"]["building"]["geometry"]
    assert len(geometries) == 1
    # The appended geometry must resolve to the incoming object's coordinates.
    tr = target.j["transform"]
    ring = geometries[0]["boundaries"][0][0][0]
    coords = [
        (
            round(target.j["vertices"][i][0] * tr["scale"][0] + tr["translate"][0], 3),
            round(target.j["vertices"][i][1] * tr["scale"][1] + tr["translate"][1], 3),
            round(target.j["vertices"][i][2] * tr["scale"][2] + tr["translate"][2], 3),
        )
        for i in ring
    ]
    assert coords == [(10.0, 0.0, 0.0), (10.01, 0.0, 0.0), (10.0, 0.01, 0.0)]


def test_merge_deduplicates_lods_and_copies_new_cityobjects():
    target = _model({"a": {"type": "Building", "geometry": [_solid("1.2")]}})
    source = _model(
        {"a": {"type": "Building", "geometry": [_solid("1.2"), _solid("2.2")]},
         "b": {"type": "Building", "geometry": [_solid("2.2")]}},
        translate=(10.0, 0.0, 0.0),
    )
    source_before = copy.deepcopy(source.j["CityObjects"]["b"])

    assert target.merge([source])
    assert [g["lod"] for g in target.j["CityObjects"]["a"]["geometry"]] == ["1.2", "2.2"]
    # New CityObject is copied and its geometry uses the offset vertices.
    new_b = target.j["CityObjects"]["b"]
    assert new_b["geometry"][0]["boundaries"] == [[[[3, 4, 5]]]]
    # ...without modifying the source model.
    assert source.j["CityObjects"]["b"] == source_before


def test_merge_accepts_uncompressed_cityjson_without_transform():
    target = _model(
        {"building": {"type": "Building", "geometry": [_solid()]}},
        transform=False,
    )
    source = _model(
        {"building": {"type": "Building", "geometry": [_solid("2.2")]}},
        transform=False,
    )
    assert target.merge([source])
    assert len(target.j["CityObjects"]["building"]["geometry"]) == 2


@pytest.mark.parametrize("lod", ["1.2", "2.2"])
def test_merge_keeps_existing_lod_first(lod):
    target = _model({"building": {"type": "Building", "geometry": [_solid(lod)]}})
    source = _model(
        {"building": {"type": "Building", "geometry": [_solid(lod), _solid("3.2")]}}
    )
    assert target.merge([source])
    assert [g["lod"] for g in target.j["CityObjects"]["building"]["geometry"]] == [
        lod,
        "3.2",
    ]
