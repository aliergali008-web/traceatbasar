import json
import shutil
import sys
from pathlib import Path

import httpx
import pyarrow.parquet as pq
import pytest

from trace_atbasar import catalog_cli
from trace_atbasar.catalog import SCHEMA, CatalogError, Query, collect
from trace_atbasar.common import read_model

REPO = Path(__file__).resolve().parents[1]


def spec(filename="E2024_stac"):
    return read_model(REPO / "configs/catalogs" / f"{filename}.yaml", Query)


def page(count=0, links=None, features=None):
    return {
        "type": "FeatureCollection",
        "numberMatched": count,
        "features": features or [],
        "links": links or [],
    }


def test_exact_point():
    params = spec("E2017_asf").parameters()
    assert params["intersectsWith"] == "POINT(68.36 51.81)"
    assert "bbox" not in params


@pytest.mark.parametrize(
    "payload,expected",
    [
        (page(), 0),
        (page(1), None),
        ({"error": "backend unavailable"}, None),
    ],
)
def test_cli_manifest(tmp_path, monkeypatch, payload, expected):
    from trace_atbasar.cli import main

    shutil.copytree(REPO / "configs", tmp_path / "configs")
    original = httpx.Client
    monkeypatch.setattr(
        catalog_cli.httpx,
        "Client",
        lambda **kw: original(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
        ),
    )
    output = Path("data/raw/catalog/test")
    args = [
        "catalog",
        "query",
        "--event",
        "E2024",
        "--metadata-only",
        "--output",
        str(output),
        "--project-root",
        str(tmp_path),
    ]
    monkeypatch.setattr(sys, "argv", ["trace", *args])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == (0 if expected is not None else 3)
    dest = tmp_path / output
    manifest = json.loads((dest / "manifest.json").read_bytes())
    assert manifest["returned_count"] == expected
    assert manifest["pixels_fetched"] is False
    assert manifest["status"] == ("FAILED" if expected is None else "COMPLETE_METADATA_ONLY")
    assert (dest / "raw/0001.bin").exists()
    assert (dest / "scenes.parquet").exists() == (expected is not None)
    if expected is not None:
        assert pq.read_schema(dest / "scenes.parquet") == SCHEMA
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 2
    args[args.index(str(output))] += "/new/nested"
    monkeypatch.setattr(sys, "argv", ["trace", *args])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 2
    assert not (dest / "new").exists()


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example/v1/search",
        "https://earth-search.aws.element84.com/assets/scene.tif",
        "http://earth-search.aws.element84.com/v1/search",
    ],
)
def test_reject_unsafe_next(tmp_path, url):
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(200, json=page(links=[{"rel": "next", "href": url}]))

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(CatalogError, match="leaves"),
    ):
        collect(spec(), tmp_path, client)
    assert len(requests) == 1


def test_post_continuation(tmp_path):
    def handler(req):
        if req.method == "GET":
            return httpx.Response(
                200,
                json=page(
                    links=[
                        {
                            "rel": "next",
                            "href": "/v1/search",
                            "method": "POST",
                            "body": {"token": "abc"},
                        }
                    ]
                ),
            )
        assert json.loads(req.content)["token"] == "abc"
        return httpx.Response(200, json=page())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert collect(spec(), tmp_path, client) == 0


def test_redirect_to_asset(tmp_path):
    def handler(req):
        return httpx.Response(302, headers={"Location": "/data/asset.tif"})

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(CatalogError, match="leaves"),
    ):
        collect(spec(), tmp_path, client)


def test_post_merge_preserves_original_search(tmp_path):
    def handler(req):
        if req.method == "GET":
            return httpx.Response(
                200,
                json=page(
                    links=[
                        {
                            "rel": "next",
                            "method": "POST",
                            "href": "/v1/search",
                            "merge": True,
                            "body": {"token": "cursor"},
                        }
                    ]
                ),
            )
        request = json.loads(req.content)
        assert request["collections"] == ["sentinel-2-l2a"]
        assert request["intersects"]["type"] == "Polygon"
        assert request["token"] == "cursor"
        return httpx.Response(200, json=page())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert collect(spec(), tmp_path, client) == 0


def test_disagreeing_page_count_is_failure(tmp_path):
    def handler(req):
        return httpx.Response(200, json={**page(), "numberReturned": 1})

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(CatalogError, match="returned count"),
    ):
        collect(spec(), tmp_path, client)


def feature(collection="sentinel-2-l2a", time="2024-04-08T00:00:00Z", x=68.2):
    return {
        "id": "item-1",
        "type": "Feature",
        "collection": collection,
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[x, 51.7], [x + 0.1, 51.7], [x + 0.1, 51.9], [x, 51.9], [x, 51.7]]],
        },
        "properties": {"datetime": time},
    }


@pytest.mark.parametrize(
    "row",
    [feature(collection="landsat-c2-l2"), feature(x=10), feature(time="2023-04-08T00:00:00Z")],
)
def test_outside_query_is_failed_evidence(tmp_path, row):
    with (
        httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json=page(1, features=[row]))
            )
        ) as client,
        pytest.raises(CatalogError) as exc,
    ):
        collect(spec(), tmp_path, client)
    assert exc.value.code == "SCENE_SCOPE"
    assert not (tmp_path / "scenes.parquet").exists()


def test_half_open_local_count(tmp_path):
    row = feature(time="2024-05-01T00:00:00Z")
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=page(1, features=[row])))
    ) as client:
        assert collect(spec(), tmp_path, client) == 0
    counts = json.loads((tmp_path / "counts.json").read_bytes())
    assert counts == {
        "provider_matched_count": 1,
        "traversed_count": 1,
        "returned_count": 0,
        "excluded_by_start_window": 1,
    }


def test_unrestricted_asf_level_and_page_cap():
    control = spec("E2017_asf")
    assert control.parameters()["processingLevel"] == "GRD_HD"
    assert (
        "processingLevel"
        not in Query.model_validate(
            {**control.model_dump(), "processing_level": None, "max_pages": 1000}
        ).parameters()
    )


def test_changed_continuation_is_rejected_before_request(tmp_path):
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(
            200, json=page(links=[{"rel": "next", "href": "/v1/search?collections=landsat-c2-l2"}])
        )

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(CatalogError) as exc,
    ):
        collect(spec(), tmp_path, client)
    assert exc.value.code == "INVALID_CONTINUATION"
    assert len(requests) == 1


def test_asf_point_inside_bbox_outside_polygon_is_excluded(tmp_path):
    control = spec("E2017_asf")
    props = {
        "startTime": "2017-04-01T00:00:00Z",
        "fileID": "test",
        "sceneName": "test",
        "processingLevel": "GRD_HD",
        "platform": "Sentinel-1A",
    }
    item = {
        "type": "Feature",
        "properties": props,
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [[68, 51], [69, 51], [69, 52], [68, 52], [68, 51]],
                [[68.3, 51.7], [68.4, 51.7], [68.4, 51.9], [68.3, 51.9], [68.3, 51.7]],
            ],
        },
    }

    def handler(req):
        if req.url.params.get("output") == "count":
            return httpx.Response(200, text="1")
        return httpx.Response(200, json=page(1, features=[item]))

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(CatalogError) as exc,
    ):
        collect(control, tmp_path, client)
    assert exc.value.code == "SCENE_SCOPE"
