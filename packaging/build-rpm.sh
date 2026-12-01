#!/usr/bin/env bash
# Builds the RPM inside a clean Fedora container (no build tools on the host).
# Output: dist/miixkey-<version>-<release>.noarch.rpm
set -euo pipefail
cd "$(dirname "$0")/.."
FEDORA=${FEDORA:-$(rpm -E %fedora 2>/dev/null || echo 44)}
VERSION=$(sed -n 's/^Version: *//p' packaging/miixkey.spec)
mkdir -p dist
# the tarball is made from HEAD – refuse to build if the working tree differs (would ship old code)
if [ -n "$(git status --porcelain --untracked-files=normal -- . ':!dist')" ]; then
  echo "Fehler: uncommittete Änderungen – erst committen, dann bauen:" >&2
  git status --short -- . ':!dist' >&2
  exit 1
fi
if [ "$(git show HEAD:pyproject.toml | sed -n 's/^version = \"\(.*\)\"/\1/p')" != "$VERSION" ]; then
  echo "Fehler: Version in pyproject.toml (HEAD) passt nicht zu $VERSION in der Spec" >&2
  exit 1
fi
git archive --format=tar.gz --prefix="miixkey-$VERSION/" -o "dist/miixkey-$VERSION.tar.gz" HEAD
podman run --rm -v "$PWD:/src:Z" -w /src "registry.fedoraproject.org/fedora:$FEDORA" bash -euc "
  dnf -y -q install rpm-build 'dnf-command(builddep)' >/dev/null
  mkdir -p ~/rpmbuild/SOURCES && cp dist/miixkey-$VERSION.tar.gz ~/rpmbuild/SOURCES/
  dnf -y -q builddep packaging/miixkey.spec >/dev/null
  rpmbuild -bb packaging/miixkey.spec
  cp ~/rpmbuild/RPMS/noarch/*.rpm dist/
"
ls -1 dist/*.rpm
