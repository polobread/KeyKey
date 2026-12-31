#!/bin/sh
set -eu

script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
case "${CI_PRODUCT_PLATFORM:-}" in
    iOS) exit 0 ;; # The existing iOS workflow has no post-xcodebuild hook.
    macOS) exec "$script_dir/macos-post-xcodebuild.sh" ;;
    *)
        echo "Set CI_PRODUCT_PLATFORM to iOS or macOS for the shared Cloud hook." >&2
        exit 1
        ;;
esac
