# The recorded-style CMIS answers below are kept as one line per element.
# ruff: noqa: E501
"""The CMIS client (P105-S5) against recorded-style answers of the Browser
Binding and AtomPub: repository info, paged children, versions, content,
ACL, change log, and what degrades when a repository lacks something."""

import httpx
import pytest
from import_service.cmis_client import CmisError, iso_date, make_client
from support import sha

BROWSER = "http://cmis.example/browser"
ATOM = "http://cmis.example/atom"


def _repo_info(changes="objectidsonly"):
    return {
        "A1": {
            "repositoryId": "A1",
            "repositoryName": "Altes DMS",
            "rootFolderId": "100",
            "latestChangeLogToken": "token-7",
            "cmisVersionSupported": "1.1",
            "rootFolderUrl": f"{BROWSER}/A1/root",
            "repositoryUrl": f"{BROWSER}/A1",
            "capabilities": {"capabilityChanges": changes, "capabilityACL": "manage"},
        }
    }


def _props(object_id, base, name, **extra):
    return {
        "succinctProperties": {
            "cmis:objectId": object_id,
            "cmis:baseTypeId": base,
            "cmis:name": name,
            **extra,
        }
    }


def browser_handler(request: httpx.Request) -> httpx.Response:
    assert request.headers["authorization"].startswith("Basic ")
    params = dict(request.url.params)
    path = request.url.path
    selector = params.get("cmisselector")
    if path == "/browser":
        return httpx.Response(200, json=_repo_info())
    if path == "/browser/A1/root" and selector == "children":
        skip = int(params["skipCount"])
        page = [
            {"object": _props(f"d{n}", "cmis:document", f"Dok {n}")}
            for n in range(skip, min(skip + 100, 150))
        ]
        return httpx.Response(
            200, json={"objects": page, "hasMoreItems": skip + 100 < 150, "numItems": 150}
        )
    if path == "/browser/A1/root/Akten" and selector == "object":
        return httpx.Response(
            200, json=_props("200", "cmis:folder", "Akten", **{"cmis:path": "/Akten"})
        )
    if selector == "versions":
        if params["objectId"] == "d1":
            return httpx.Response(400, json={"exception": "notSupported", "message": "nein"})
        return httpx.Response(
            200,
            json=[
                _props("d0v2", "cmis:document", "Dok 0", **{"cmis:versionLabel": "2.0"}),
                _props("d0v1", "cmis:document", "Dok 0", **{"cmis:versionLabel": "1.0"}),
            ],
        )
    if selector == "content":
        return httpx.Response(200, content=b"Inhalt " + params["objectId"].encode())
    if selector == "acl":
        if params["objectId"] == "d1":
            return httpx.Response(501, json={"exception": "notSupported"})
        return httpx.Response(
            200,
            json={
                "aces": [
                    {
                        "principal": {"principalId": "mueller"},
                        "permissions": ["cmis:read"],
                        "isDirect": True,
                    }
                ]
            },
        )
    if path == "/browser/A1" and selector == "contentChanges":
        token = params["changeLogToken"]
        if token == "token-1":
            return httpx.Response(
                200,
                json={
                    "objects": [
                        {
                            **_props("d5", "cmis:document", "x"),
                            "changeEventInfo": {"changeType": "updated"},
                        }
                    ],
                    "hasMoreItems": True,
                    "changeLogToken": "token-2",
                },
            )
        return httpx.Response(
            200,
            json={
                "objects": [
                    {
                        **_props("d6", "cmis:document", "y"),
                        "changeEventInfo": {"changeType": "deleted"},
                    }
                ],
                "hasMoreItems": False,
                "changeLogToken": "token-3",
            },
        )
    return httpx.Response(404, json={"exception": "objectNotFound", "message": path})


def _browser(handler=browser_handler):
    return make_client(
        "browser",
        BROWSER,
        username="alice",
        password="geheim",
        transport=httpx.MockTransport(handler),
    )


async def test_browser_binding(tmp_path):
    client = _browser()
    info = await client.info()
    assert (info.id, info.root_folder_id, info.latest_change_log_token, info.changes, info.acl) == (
        "A1",
        "100",
        "token-7",
        "objectidsonly",
        "manage",
    )
    children = [c async for c in client.children("100")]
    assert len(children) == 150 and children[-1].id == "d149" and children[0].is_document
    folder = await client.object_by_path("/Akten")
    assert folder.is_folder and folder.get("cmis:path") == "/Akten"
    versions = await client.versions(children[0])
    assert [v.id for v in versions] == ["d0v2", "d0v1"]
    # Not supported: the document alone, no rights.
    assert [v.id for v in await client.versions(children[1])] == ["d1"]
    assert await client.acl(children[1]) == []
    assert await client.acl(children[0]) == [
        {"principal": "mueller", "permissions": ["cmis:read"], "direct": True}
    ]
    digest, size = await client.download(children[0], tmp_path / "x", 1000)
    assert (digest, size) == (sha(b"Inhalt d0"), 9)
    with pytest.raises(CmisError, match="größer"):
        await client.download(children[0], tmp_path / "y", 3)
    changes = await client.changes("token-1")
    assert [(c.object_id, c.change_type) for c in changes] == [("d5", "updated"), ("d6", "deleted")]
    await client.close()


async def test_browser_errors_and_a_repository_without_changes():
    def refused(request):
        return httpx.Response(401, text="nope")

    with pytest.raises(CmisError, match="401"):
        await _browser(refused).info()

    def no_changes(request):
        return httpx.Response(200, json=_repo_info(changes="none"))

    client = _browser(no_changes)
    assert await client.changes("token-1") is None
    unknown = make_client(
        "browser",
        BROWSER,
        username=None,
        password=None,
        repository_id="B9",
        transport=httpx.MockTransport(no_changes),
    )
    with pytest.raises(CmisError, match="B9"):
        await unknown.info()


def test_dates():
    assert iso_date(1_550_000_000_000).startswith("2019-02-12T19:33:20")
    assert iso_date("2019-03-04T09:15:00.000Z") == "2019-03-04T09:15:00+00:00"
    assert iso_date(None) is None and iso_date([]) is None


# --- AtomPub ------------------------------------------------------------------

_NS = (
    'xmlns:atom="http://www.w3.org/2005/Atom" xmlns:app="http://www.w3.org/2007/app" '
    'xmlns:cmis="http://docs.oasis-open.org/ns/cmis/core/200908/" '
    'xmlns:cmisra="http://docs.oasis-open.org/ns/cmis/restatom/200908/"'
)
SERVICE = f"""<?xml version="1.0"?>
<app:service {_NS}><app:workspace>
 <cmisra:repositoryInfo><cmis:repositoryId>A1</cmis:repositoryId>
  <cmis:repositoryName>Altes DMS</cmis:repositoryName><cmis:rootFolderId>100</cmis:rootFolderId>
  <cmis:latestChangeLogToken>t9</cmis:latestChangeLogToken>
  <cmis:capabilities><cmis:capabilityChanges>objectidsonly</cmis:capabilityChanges>
   <cmis:capabilityACL>discover</cmis:capabilityACL></cmis:capabilities>
  <cmis:cmisVersionSupported>1.0</cmis:cmisVersionSupported></cmisra:repositoryInfo>
 <cmisra:uritemplate><cmisra:template>{ATOM}/id?id={{id}}&amp;filter={{filter}}</cmisra:template>
  <cmisra:type>objectbyid</cmisra:type></cmisra:uritemplate>
 <cmisra:uritemplate><cmisra:template>{ATOM}/path?path={{path}}</cmisra:template>
  <cmisra:type>objectbypath</cmisra:type></cmisra:uritemplate>
 <atom:link rel="http://docs.oasis-open.org/ns/cmis/link/200908/changes" href="{ATOM}/changes"/>
</app:workspace></app:service>"""


def _entry(object_id, base, name, links="", props=""):
    return f"""<atom:entry {_NS}><cmisra:object><cmis:properties>
 <cmis:propertyId propertyDefinitionId="cmis:objectId"><cmis:value>{object_id}</cmis:value></cmis:propertyId>
 <cmis:propertyId propertyDefinitionId="cmis:baseTypeId"><cmis:value>{base}</cmis:value></cmis:propertyId>
 <cmis:propertyString propertyDefinitionId="cmis:name"><cmis:value>{name}</cmis:value></cmis:propertyString>
 {props}</cmis:properties></cmisra:object>{links}</atom:entry>"""


def atom_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    params = dict(request.url.params)
    xml = None
    if url == ATOM:
        xml = SERVICE
    elif url.startswith(f"{ATOM}/id?id=100"):
        xml = _entry(
            "100",
            "cmis:folder",
            "Root",
            f'<atom:link rel="down" type="application/atom+xml;type=feed" href="{ATOM}/children?id=100"/>'
            f'<atom:link rel="down" type="application/cmistree+xml" href="{ATOM}/tree"/>',
        )
    elif url.startswith(f"{ATOM}/id?id=d1"):
        xml = _entry(
            "d1",
            "cmis:document",
            "Bescheid",
            f'<atom:link rel="version-history" href="{ATOM}/versions?id=d1"/>'
            f'<atom:link rel="http://docs.oasis-open.org/ns/cmis/link/200908/acl" href="{ATOM}/acl?id=d1"/>'
            f'<atom:content src="{ATOM}/content?id=d1"/>',
        )
    elif url.startswith(f"{ATOM}/children") and "page" not in params:
        entry = _entry(
            "d1",
            "cmis:document",
            "Bescheid",
            f'<atom:content src="{ATOM}/content?id=d1"/>',
            '<cmis:propertyDateTime propertyDefinitionId="cmis:creationDate"><cmis:value>2019-03-04T09:15:00.000Z</cmis:value></cmis:propertyDateTime>'
            '<cmis:propertyInteger propertyDefinitionId="cmis:contentStreamLength"><cmis:value>12</cmis:value></cmis:propertyInteger>',
        )
        xml = f'<atom:feed {_NS}>{entry}<atom:link rel="next" href="{ATOM}/children?id=100&amp;page=2"/></atom:feed>'
    elif url.startswith(f"{ATOM}/children"):
        xml = f"<atom:feed {_NS}>{_entry('f2', 'cmis:folder', 'Akten')}</atom:feed>"
    elif url.startswith(f"{ATOM}/versions"):
        xml = f"<atom:feed {_NS}>{_entry('d1v2', 'cmis:document', 'Bescheid')}{_entry('d1v1', 'cmis:document', 'Bescheid')}</atom:feed>"
    elif url.startswith(f"{ATOM}/acl"):
        xml = (
            f"<cmis:acl {_NS}><cmis:permission><cmis:principal><cmis:principalId>bauamt</cmis:principalId>"
            "</cmis:principal><cmis:permission>cmis:write</cmis:permission><cmis:direct>true</cmis:direct>"
            "</cmis:permission></cmis:acl>"
        )
    elif url.startswith(f"{ATOM}/content"):
        return httpx.Response(200, content=b"Bescheid-Text")
    elif url.startswith(f"{ATOM}/changes"):
        assert params["changeLogToken"] == "t1"
        xml = (
            f"<atom:feed {_NS}><atom:entry><cmisra:object><cmis:properties>"
            '<cmis:propertyId propertyDefinitionId="cmis:objectId"><cmis:value>d1</cmis:value></cmis:propertyId>'
            "</cmis:properties><cmis:changeEventInfo><cmis:changeType>updated</cmis:changeType>"
            "</cmis:changeEventInfo></cmisra:object></atom:entry></atom:feed>"
        )
    if xml is None:
        return httpx.Response(404, text="nicht da")
    return httpx.Response(200, content=xml.encode())


async def test_atompub_binding(tmp_path):
    client = make_client(
        "atompub", ATOM, username="alice", password="x", transport=httpx.MockTransport(atom_handler)
    )
    info = await client.info()
    assert (info.id, info.latest_change_log_token, info.acl, info.cmis_version) == (
        "A1",
        "t9",
        "discover",
        "1.0",
    )
    children = [c async for c in client.children("100")]
    assert [(c.id, c.base_type) for c in children] == [
        ("d1", "cmis:document"),
        ("f2", "cmis:folder"),
    ]
    document = children[0]
    assert document.get("cmis:contentStreamLength") == 12
    assert document.date("cmis:creationDate") == "2019-03-04T09:15:00+00:00"
    # The feed's entry lacks the history and ACL links: the object's own entry has them.
    assert [v.id for v in await client.versions(document)] == ["d1v2", "d1v1"]
    assert await client.acl(document) == [
        {"principal": "bauamt", "permissions": ["cmis:write"], "direct": True}
    ]
    assert await client.download(document, tmp_path / "c", 100) == (sha(b"Bescheid-Text"), 13)
    assert [(c.object_id, c.change_type) for c in await client.changes("t1")] == [("d1", "updated")]
    await client.close()


def test_an_unknown_binding():
    with pytest.raises(CmisError):
        make_client("soap", ATOM, username=None, password=None)
