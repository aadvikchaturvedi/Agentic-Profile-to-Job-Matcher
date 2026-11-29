#!/bin/sh
# The volume mounts as root, so fix its owner, then drop root for good.
set -e
chown -R app:app /data
export HOME=/home/app
exec setpriv --reuid=app --regid=app --init-groups --no-new-privs "$@"
