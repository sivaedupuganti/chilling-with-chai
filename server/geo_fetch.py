"""Download the location database when the image is built: a fixed version, checked before use.

Run `python3 server/geo_fetch.py`. To update, take a newer version of the npm package below (DB-IP
publishes monthly) and copy its `dist.integrity` from https://registry.npmjs.org.
"""

from __future__ import annotations

import base64
import hashlib
import io
import tarfile
import urllib.request

from geo import DATA_DIR, FILES

VERSION = "2.3.2026060513"
URL = f"https://registry.npmjs.org/@ip-location-db/dbip-city-mmdb/-/dbip-city-mmdb-{VERSION}.tgz"
SHA512 = "zrTJXW4+5MpTCbdy0gFXDJxAvqBNsJB8alih0Kcy09BC7EP2SfPA2lZpuJZZjhO4UCcs/xg9qAkO8x5sAw84Ng=="


def main() -> None:
    with urllib.request.urlopen(URL, timeout=300) as response:
        archive = response.read()
    if base64.b64encode(hashlib.sha512(archive).digest()).decode() != SHA512:
        raise SystemExit("The location database does not match its checksum.")
    DATA_DIR.mkdir(exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for name in (*FILES.values(), "DBIP-LICENSE"):
            (DATA_DIR / name).write_bytes(tar.extractfile(f"package/{name}").read())


if __name__ == "__main__":
    main()
