#!/bin/bash
set -euo pipefail

package=${1:?Pass the unsigned test-package bundle}

if [[ -z "${KEYKEY_MACOS_UPLOAD_URL:-}" ]]; then
    echo "No test-package upload URL configured; macOS checks and packaging are complete."
    exit 0
fi

if
    # Pass the URL through stdin so the authorization stays out of curl's command line.
    python3 -B -c '
import os
from urllib.parse import urlsplit

url = os.environ["KEYKEY_MACOS_UPLOAD_URL"]
parsed = urlsplit(url)
if (parsed.scheme != "https" or not parsed.hostname
        or not parsed.hostname.endswith(".amazonaws.com")
        or parsed.username or parsed.password or parsed.fragment
        or "X-Amz-Signature=" not in parsed.query
        or any(char.isspace() or char in (chr(34), chr(92)) for char in url)):
    raise SystemExit("Expected an HTTPS presigned S3 PUT URL.")
print(f"url = {chr(34)}{url}{chr(34)}")
' | curl --config - --proto '=https' --tlsv1.2 --fail --silent --show-error \
        --upload-file "$package" --output /dev/null; then
    echo "Uploaded the unsigned macOS package and checksums to private staging."
else
    echo "Optional unsigned test-package upload failed; macOS checks and packaging remain successful. Refresh the URL to download a later test build." >&2
fi
