# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# SPDX-License-Identifier: Apache-2.0
"""MySQL 8.4 of the binary one-click installer on openEuler.

Oracle builds the MySQL 8.4 LTS community packages for the EL family only. The
openEuler 22.03 repositories carry MySQL 8.0 and no mysql:8.4 module stream, so
the installer must add Oracle's EL-8 repository instead of enabling a module
stream, and must remove that configuration again by a rollback and by
uninstall.sh --purge.
"""
import os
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


def test_mysql84_on_openeuler_uses_the_oracle_el8_repository():
    text = INSTALL.read_text(encoding="utf-8")
    helper = _function_source(text, "install_mysql84_from_community_repo")
    # Oracle publishes the 8.4 LTS packages for EL-8 only; the repository is
    # recorded so a rollback and uninstall.sh --purge remove it again.
    assert "mysql-8.4-community/el/8" in helper
    assert 'DB_REPOSITORIES_CREATED="${DB_REPOSITORIES_CREATED} mysql84"' in helper
    assert "module_hotfixes=1" in helper
    assert "gpgcheck=1" in helper
    assert 'run_sudo "$pm" install -y mysql-community-server' in helper

    branches = text.split("if is_openeuler; then", 1)[1]
    mysql_branch = branches[branches.index("install_mysql84_from_community_repo"):]
    mysql_branch = mysql_branch[:mysql_branch.index("else")]
    assert "module enable" not in mysql_branch


def test_install_mysql84_routes_openeuler_to_the_community_repository():
    text = INSTALL.read_text(encoding="utf-8")
    script = _function_source(text, "install_mysql84") + r"""
        set -u
        DB_DATA_EXISTED=false
        dnf() { :; }
        mysqld() { echo "mysqld  Ver 8.4.13 for Linux on aarch64 (MySQL Community Server - GPL)"; }
        run_sudo() { printf 'run_sudo %s\n' "$*"; return 0; }
        install_mysql84_from_community_repo() { echo "community-repo pm=$1"; }
        is_openeuler() { return "${OPENEULER_STATUS}"; }
        install_mysql84 centos
    """
    openeuler = _bash_probe(f"OPENEULER_STATUS=0\n{script}")
    assert "community-repo pm=dnf" in openeuler
    assert "module enable" not in openeuler

    other = _bash_probe(f"OPENEULER_STATUS=1\n{script}")
    assert "community-repo" not in other
    assert "run_sudo dnf module enable -y mysql:8.4" in other


def test_failed_install_and_uninstall_remove_only_the_created_mysql_repository():
    text = INSTALL.read_text(encoding="utf-8")
    rollback = _function_source(text, "rollback_failed_install")
    assert 'mysql84) run_sudo rm -f "${MYSQL_COMMUNITY_REPO_FILE}" "${MYSQL_COMMUNITY_KEY_FILE}"' in rollback
    assert "mysql-community-libs" in _function_source(text, "database_package_candidates")

    uninstall = UNINSTALL.read_text(encoding="utf-8")
    assert "/etc/yum.repos.d/mysql84-community.repo|/etc/pki/rpm-gpg/RPM-GPG-KEY-mysql-2025) return 0 ;;" in uninstall
    repos = _function_source(uninstall, "database_repository_files")
    assert "mysql84)" in repos
    assert "/etc/yum.repos.d/mysql84-community.repo" in repos
    assert "mysql-community-libs" in _function_source(uninstall, "database_packages")


def _bash_probe(script):
    if not BASH:
        pytest.skip("Set BASH_BIN")
    probe = subprocess.run([BASH, "-c", "echo ok"], capture_output=True, text=True)
    if probe.returncode != 0 or "ok" not in probe.stdout:
        pytest.skip("Bash stub without a working shell")
    result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout
