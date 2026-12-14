# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# SPDX-License-Identifier: Apache-2.0
"""openEuler PostgreSQL 15 of the binary one-click installer.

PGDG builds RPMs for the RHEL family only: it has no EL-22 directory for
openEuler, and the openEuler repositories carry PostgreSQL 13. The installer
must therefore never derive a PGDG URL from the openEuler VERSION_ID; it
builds PostgreSQL 15 from the pinned official source tarball instead.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "binary/one-click/install.sh"
UNINSTALL = ROOT / "binary/one-click/uninstall.sh"
BASH = os.environ.get("BASH_BIN") or shutil.which("bash")


def _function_source(text, name):
    """The source of one top-level shell function of a script."""
    start = text.index(f"{name}() {{")
    end = text.index("\n}\n", start) + len("\n}\n")
    return text[start:end]


def test_openeuler_never_builds_a_pgdg_url_from_version_id():
    text = INSTALL.read_text(encoding="utf-8")
    branch = text.split("if is_openeuler; then", 1)[1].split("elif ! run_sudo", 1)[0]
    assert "install_postgresql15_from_source" in branch
    # The PGDG reporpm URL is derived from the distribution's own major
    # version; on openEuler that is 22 and no such directory exists.
    assert "download.postgresql.org" not in branch
    assert "module enable" not in branch


def test_source_build_is_pinned_and_recorded():
    text = INSTALL.read_text(encoding="utf-8")
    version = re.search(r'^PG_SOURCE_VERSION="(15\.\d+)"$', text, re.M)
    assert version, "the source build must pin a PostgreSQL 15.x version"
    sha = re.search(r'^PG_SOURCE_SHA256="([0-9a-f]{64})"$', text, re.M)
    assert sha, "the source tarball must be verified against a pinned SHA256"
    assert f'v${{PG_SOURCE_VERSION}}/postgresql-${{PG_SOURCE_VERSION}}.tar.gz' in text
    # What a run builds is recorded for uninstall.sh and removed by a rollback.
    assert "echo \"DB_SOURCE_BUILD=${DB_SOURCE_BUILD}\"" in text
    assert "remove_postgresql_source_build" in text.split("rollback_failed_install() {", 1)[1]


def test_uninstall_purges_only_a_source_build_of_this_installation():
    text = UNINSTALL.read_text(encoding="utf-8")
    assert "/usr/pgsql-15|/etc/systemd/system/postgresql-15.service) return 0 ;;" in text
    assert 'DB_SOURCE_BUILD="$(state_get DB_SOURCE_BUILD)"' in text
    purge = text.split('if [ "${DB_OWNED}" = "true" ]; then', 1)[1]
    assert 'if [ "${DB_SOURCE_BUILD}" = "true" ]; then' in purge
    assert 'purge_add_path "/usr/pgsql-15"' in purge
    # The purge list is only the plan; the deletion step must remove both paths
    # as well, or the source build stays behind.
    step = text.split("Step 3.5: Removing SQL data and database packages (--purge)", 1)[1]
    assert 'purge_remove_path "/usr/pgsql-15"' in step
    assert 'purge_remove_path "${SYSTEMD_UNIT_DIR}/postgresql-15.service"' in step


def _bash_probe(script):
    if not BASH:
        pytest.skip("Set BASH_BIN")
    probe = subprocess.run([BASH, "-c", "echo ok"], capture_output=True, text=True)
    if probe.returncode != 0 or "ok" not in probe.stdout:
        pytest.skip("Bash stub without a working shell")
    result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_is_openeuler_reads_the_os_release():
    helper = _function_source(INSTALL.read_text(encoding="utf-8"), "is_openeuler") + r"""
        set -u
        tmp="$(mktemp -d)"
        printf 'ID=openEuler\nVERSION_ID="22.03"\n' > "${tmp}/openeuler"
        printf 'ID=centos\nVERSION_ID="7"\n' > "${tmp}/centos"
        printf 'ID=kylin\nID_LIKE="openEuler centos"\n' > "${tmp}/derivative"
        printf 'ID=debian\n' > "${tmp}/debian"
        for name in openeuler centos derivative debian missing; do
            if is_openeuler "${tmp}/${name}"; then echo "${name}=yes"; else echo "${name}=no"; fi
        done
    """
    lines = [line.strip() for line in _bash_probe(helper).splitlines() if line.strip()]
    assert lines == ["openeuler=yes", "centos=no", "derivative=yes", "debian=no", "missing=no"]


def test_install_postgresql15_routes_openeuler_to_the_source_build():
    text = INSTALL.read_text(encoding="utf-8")
    script = _function_source(text, "install_postgresql15") + r"""
        set -u
        DB_DATA_EXISTED=false
        dnf() { :; }
        psql() { echo "psql (PostgreSQL) 15.20"; }
        run_sudo() { printf 'run_sudo %s\n' "$*"; return 0; }
        install_postgresql15_from_source() { echo "source-build pm=$1"; }
        is_openeuler() { return "${OPENEULER_STATUS}"; }
        install_postgresql15 centos
    """
    openeuler = _bash_probe(f"OPENEULER_STATUS=0\n{script}")
    assert "source-build pm=dnf" in openeuler
    assert "module enable" not in openeuler
    assert "download.postgresql.org" not in openeuler

    other = _bash_probe(f"OPENEULER_STATUS=1\n{script}")
    assert "source-build" not in other
    assert "run_sudo dnf module enable -y postgresql:15" in other
