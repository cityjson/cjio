from cjio import cityjson


def make_hierarchical_cityjson():
    """Building has only LoD 0 geometry; LoD 2.2 geometry lives in its parts."""
    j = {
        "type": "CityJSON",
        "version": "2.0",
        "transform": {
            "scale": [1.0, 1.0, 1.0],
            "translate": [0.0, 0.0, 0.0],
        },
        "CityObjects": {
            "building-1": {
                "type": "Building",
                "children": ["part-1", "part-2"],
                "geometry": [
                    {
                        "type": "Solid",
                        "lod": "0",
                        "boundaries": [[[[4, 5, 6, 7]]]],
                    }
                ],
            },
            "part-1": {
                "type": "BuildingPart",
                "parents": ["building-1"],
                "geometry": [
                    {
                        "type": "Solid",
                        "lod": "2.2",
                        "boundaries": [[[[0, 1, 2, 3]]]],
                    }
                ],
            },
            "part-2": {
                "type": "BuildingPart",
                "parents": ["building-1"],
                "geometry": [
                    {
                        "type": "Solid",
                        "lod": "2.2",
                        "boundaries": [[[[8, 9, 10, 11]]]],
                    }
                ],
            },
        },
        "vertices": [
            [9, 9, 0],
            [11, 9, 0],
            [11, 11, 0],
            [9, 11, 0],
            [99, 99, 0],
            [101, 99, 0],
            [101, 101, 0],
            [99, 101, 0],
            [49, 49, 0],
            [51, 49, 0],
            [51, 51, 0],
            [49, 51, 0],
        ],
    }
    cm = cityjson.CityJSON(j=j)
    cm.filter_lod("2.2")
    return cm


def assert_hierarchy_is_consistent(cm):
    city_objects = cm.j["CityObjects"]
    assert set(city_objects) == {"building-1", "part-1"}
    assert city_objects["building-1"]["children"] == ["part-1"]
    assert city_objects["part-1"]["parents"] == ["building-1"]
    assert cm.get_centroid("building-1") is None
    assert cm.get_centroid("part-1") == [10.0, 10.0, 0.0]


def test_spatial_subset_radius_keeps_parent_hierarchy():
    cm = make_hierarchical_cityjson()
    subset = cm.get_subset_radius(10, 10, 1)
    assert_hierarchy_is_consistent(subset)


def test_spatial_subset_bbox_keeps_parent_hierarchy():
    cm = make_hierarchical_cityjson()
    subset = cm.get_subset_bbox([9, 9, 11, 11])
    assert_hierarchy_is_consistent(subset)