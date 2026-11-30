"""Tests for the `sight` command and the instance files it deploys.

The commands themselves are instrumentctl's and tested there. These check that
SIGHT's side is wired up: the instrument config, the checkout it finds, and
that every instance in systemd/instances/ can actually be deployed.
"""
import os
import subprocess
from importlib import resources
from pathlib import Path

import pytest
import yaml
from instrumentctl import units
from instrumentctl.instances import Paths, read_env
from instrumentctl.product import Product

import sight.cli
from sight.cli import main

REPO = Path(__file__).resolve().parents[2]
INSTANCES = sorted((REPO / "systemd" / "instances").glob("*.env"))
# Inline credential keys a config must not use; it names variables instead
INLINE_SECRETS = {"username", "password", "token"}


@pytest.fixture(name="product")
def fixture_product():
    """SIGHT's instrument config, loaded the way the command loads it."""
    return Product.load(resources.files("sight.cli").joinpath("instrument.toml"))


@pytest.fixture(name="host")
def fixture_host(tmp_path, monkeypatch):
    """This checkout as the repo, an empty /etc/sight for hesperus, systemd stubbed."""
    etc = tmp_path / "etc"
    (etc / "instances").mkdir(parents=True)
    (etc / "host").write_text("hesperus\n", encoding="utf-8")
    monkeypatch.setenv("SIGHT_REPO_DIR", str(REPO))
    monkeypatch.setenv("SIGHT_ETC_DIR", str(etc))
    monkeypatch.setenv("SIGHT_VENV_DIR", str(tmp_path / "venv"))
    calls = []

    def fake_run(cmd, capture=False, prog=""):  # pylint: disable=unused-argument
        calls.append(list(cmd))
        return subprocess.CompletedProcess(list(cmd), 0, "", "")

    monkeypatch.setattr(units, "run", fake_run)
    return {"etc": etc, "calls": calls}


def test_instrument_config(product):
    """The command, unit, account and variable prefix are SIGHT's."""
    assert product.name == "sight"
    assert product.ops_group == "sight-ops"
    assert product.user == "hespy"
    assert product.unit("sgpower_nps1") == "sight@sgpower_nps1.service"
    assert product.env_key("DAEMON") == "SIGHT_DAEMON"


def test_help_runs(capsys):
    """`sight --help` gets as far as printing the SIGHT examples."""
    with pytest.raises(SystemExit) as stop:
        main(["--help"])
    assert stop.value.code == 0
    assert "sight deploy sgpower_nps1" in capsys.readouterr().out


def test_finds_this_checkout(product):
    """Under an editable install the command runs from this checkout, so a
    `git pull` reaches the CLI without reinstalling."""
    hint = Path(sight.cli.__file__).resolve().parents[3]
    assert Paths.from_env(product, repo_hint=hint, environ={}).repo == REPO


def test_there_are_instances():
    """Guards the parametrized test below against passing on an empty list."""
    assert INSTANCES


@pytest.mark.parametrize("env_file", INSTANCES, ids=lambda p: p.stem)
def test_instance_is_complete(env_file):
    """Each instance names a runnable daemon, a host, and a config that
    matches its name and keeps credentials out of the file."""
    name = env_file.stem
    env = read_env(env_file)
    daemon = REPO / "daemons" / env["SIGHT_DAEMON"]
    assert daemon.is_file() and os.access(daemon, os.X_OK), f"{daemon} is not executable"
    assert env.get("SIGHT_HOST"), "SIGHT_HOST is empty"

    group = name.split("_", maxsplit=1)[0]
    config = REPO / "config" / group / f"{name}.yaml"
    assert config.is_file(), f"no {config}"
    parsed = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert parsed["group_id"] == group
    assert not INLINE_SECRETS & set(parsed.get("hardware", {})), \
        "credentials go in *_env keys naming variables in /etc/sight/secrets.env"


def test_deploy_copies_both_files(host):
    """deploy puts the instance file and the config where the unit reads them."""
    assert main(["deploy", "sgpower_nps1", "--no-start", "--no-enable"]) == 0
    etc = host["etc"]
    assert (etc / "instances" / "sgpower_nps1.env").read_text() == \
        (REPO / "systemd" / "instances" / "sgpower_nps1.env").read_text()
    assert (etc / "sgpower_nps1.yaml").read_text() == \
        (REPO / "config" / "sgpower" / "sgpower_nps1.yaml").read_text()


def test_deploy_refuses_another_host(host, capsys):
    """An instance assigned to hesperus is not deployed on another host."""
    (host["etc"] / "host").write_text("benchpc\n", encoding="utf-8")
    assert main(["deploy", "sgpower_nps1", "--no-start", "--no-enable"]) == 1
    assert "hesperus" in capsys.readouterr().err
    assert not (host["etc"] / "sgpower_nps1.yaml").exists()
