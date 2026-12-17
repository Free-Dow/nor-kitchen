#!/usr/bin/env python3
"""Create or verify a K1 recipe and its image over the stock HTTP API."""

import argparse
import base64
import hashlib
import http.cookiejar
import json
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

IMAGE = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR4nGOInRhPEmIY1TCqYfhqAAAG8k0QqVrkOQAAAABJRU5ErkJggg=='
)
NAME = "K1 restore check"
USER = "k1-tester"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["seed", "verify", "enroll"])
    parser.add_argument("url")
    parser.add_argument("password_file", type=Path)
    parser.add_argument("evidence", type=Path, nargs="?")
    args = parser.parse_args()
    if args.mode != "enroll" and args.evidence is None:
        parser.error("seed and verify require an evidence file")
    if urlsplit(args.url).hostname != "127.0.0.1":
        parser.error("use a loopback URL")
    password = args.password_file.read_text().strip()
    cookies = http.cookiejar.CookieJar()
    client = build_opener(HTTPCookieProcessor(cookies))

    def request(path, method="GET", data=None, content_type=None):
        headers = {"Referer": urljoin(args.url, path)}
        if data is not None:
            headers["X-CSRFToken"] = next(c.value for c in cookies if c.name == "csrftoken")
            headers["Content-Type"] = content_type
        with client.open(Request(urljoin(args.url, path), data, headers, method=method), timeout=30) as response:
            return response.read()

    def form(path, **fields):
        request(path)
        request(path, "POST", urlencode(fields).encode(), "application/x-www-form-urlencoded")

    if args.mode == "enroll":
        form("/setup/", name=USER, password=password, password_confirm=password)
    request("/accounts/login/")
    request(
        "/_allauth/browser/v1/auth/login", "POST",
        json.dumps({"username": USER, "password": password}).encode(), "application/json",
    )
    assert any(cookie.name == "sessionid" for cookie in cookies), "login failed"
    assert request("/api/recipe/"), "authenticated recipe list unavailable"

    if args.mode == "enroll":
        print("Test account enrolled and authenticated.")
        return

    if args.mode == "seed":
        recipe = json.loads(request(
            "/api/recipe/", "POST",
            json.dumps({"name": NAME, "servings": 2, "steps": []}).encode(),
            "application/json",
        ))
        recipe_id = recipe["id"]
        body = (
            b'--k1\r\nContent-Disposition: form-data; name="image"; filename="check.png"\r\n'
            b"Content-Type: image/png\r\n\r\n" + IMAGE + b"\r\n--k1--\r\n"
        )
        request(f"/api/recipe/{recipe_id}/image/", "PUT", body, "multipart/form-data; boundary=k1")
    else:
        evidence = json.loads(args.evidence.read_text())
        recipe_id = evidence["id"]

    recipe = json.loads(request(f"/api/recipe/{recipe_id}/"))
    assert recipe["name"] == NAME and float(recipe["servings"]) == 2, "recipe differs"
    image_path = urlsplit(recipe["image"]).path
    assert image_path.startswith("/media/"), "recipe media URL missing"
    image = request(image_path)
    assert image.startswith((b"\x89PNG", b"\xff\xd8", b"RIFF")), "image response invalid"
    actual = {"id": recipe_id, "sha256": hashlib.sha256(image).hexdigest()}
    if args.mode == "seed":
        args.evidence.write_text(json.dumps(actual) + "\n")
    else:
        assert actual == evidence, "restored image bytes differ"
    print(f"Login, recipe {recipe_id}, and image SHA-256 {actual['sha256']} verified.")


if __name__ == "__main__":
    main()
