"""`dms saml …` (P105-S10, ADR 0284)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/auth-service/saml-idps"
IDP = {
    "alias": "adfs",
    "display_name": "ADFS",
    "enabled": True,
    "idp_entity_id": "http://adfs/services/trust",
    "groups": ["Extern"],
    "link_existing": True,
}


def test_list_set_with_a_metadata_file_and_delete(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.method == "GET":
            return httpx.Response(200, json=[IDP])
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json={"status": "applied", "idp": IDP})

    mock_transport_factory(handler)
    listed = runner.invoke(app, ["saml", "list"])
    assert listed.exit_code == 0, listed.output
    assert "adfs" in listed.output and "Extern" in listed.output

    settings = tmp_path / "adfs.json"
    settings.write_text(
        json.dumps({"display_name": "ADFS", "metadata_url": "https://x", "groups": ["Extern"]}),
        encoding="utf-8",
    )
    metadata = tmp_path / "metadata.xml"
    metadata.write_text("<EntityDescriptor/>", encoding="utf-8")
    result = runner.invoke(
        app, ["saml", "set", "adfs", str(settings), "--metadata-file", str(metadata)]
    )
    assert result.exit_code == 0, result.output
    put = next(c for c in calls if c[0] == "PUT")
    assert put[1] == f"{BASE}/adfs"
    assert put[2]["metadata_xml"] == "<EntityDescriptor/>" and put[2]["metadata_url"] is None

    deleted = runner.invoke(app, ["saml", "delete", "adfs"])
    assert deleted.exit_code == 0 and "entfernt" in deleted.output
