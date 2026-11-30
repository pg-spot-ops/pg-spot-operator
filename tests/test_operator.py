import logging
from types import SimpleNamespace

import pytest
import yaml

from pg_spot_operator import constants, manifests, operator
from pg_spot_operator.cloud_impl.cloud_structs import InstanceTypeInfo
from pg_spot_operator.operator import (
    apply_short_life_time_instances_reordering,
    does_instance_type_fit_manifest_hw_reqs,
)
from pg_spot_operator.pgtuner import TuningInput
from tests.test_manifests import TEST_MANIFEST


@pytest.fixture(autouse=True)
def change_test_dir(request, monkeypatch):
    monkeypatch.chdir(request.fspath.dirname)


def test_exclude_prev_short_life_time_instances_leaving_at_least_one():

    resolved_instance_types: list[InstanceTypeInfo] = [
        InstanceTypeInfo(
            instance_type="i1",
            region="r1",
            arch="x86",
            availability_zone="az1",
            hourly_spot_price=1,
            max_eviction_rate=15,
        ),
        InstanceTypeInfo(
            instance_type="i1",
            region="r1",
            arch="x86",
            availability_zone="az2",
            hourly_spot_price=2,
            max_eviction_rate=10,
        ),
        InstanceTypeInfo(
            instance_type="i2",
            region="r1",
            arch="x86",
            availability_zone="az2",
            hourly_spot_price=3,
            max_eviction_rate=5,
        ),
    ]

    assert (
        len(
            apply_short_life_time_instances_reordering(
                resolved_instance_types, [("i1", "az1")]
            )
        )
        == 3
    )
    assert (
        apply_short_life_time_instances_reordering(
            resolved_instance_types, [("i1", "az1")]
        )[-1].instance_type
        == "i1"
    )
    # Ev. rate applied if whole shortlist had short lifetime
    assert (
        apply_short_life_time_instances_reordering(
            resolved_instance_types,
            [
                (x.instance_type, x.availability_zone)
                for x in resolved_instance_types
            ],
        )[0].instance_type
        == "i2"
    )
    # Order left in place if not short lifetime
    reordered = apply_short_life_time_instances_reordering(
        resolved_instance_types, [("i2", "az2")]
    )

    assert (reordered[0].instance_type, reordered[0].availability_zone) == (
        "i1",
        "az1",
    )
    assert (reordered[1].instance_type, reordered[1].availability_zone) == (
        "i1",
        "az2",
    )


def test_does_instance_type_info_fits_manifest_hw_reqs():
    iti1 = InstanceTypeInfo(
        instance_type="i1",
        region="r1",
        arch="x86",
        cpu=1,
    )
    iti2 = InstanceTypeInfo(
        instance_type="i2",
        region="r1",
        arch="x86",
        cpu=4,
        ram_mb=9000,
        instance_storage=1000,
    )
    m: manifests.InstanceManifest = manifests.load_manifest_from_string(
        TEST_MANIFEST
    )
    # vm:
    #  cpu_min: 2
    #  ram_min: 8
    # storage_min: 100
    # storage_type: local
    assert not does_instance_type_fit_manifest_hw_reqs(m, iti1)
    assert does_instance_type_fit_manifest_hw_reqs(m, iti2)


def test_action_install_os_pg_prereqs_constant():
    assert constants.ACTION_INSTALL_OS_PG_PREREQS == "install_os_pg_prereqs"


def test_tuned_config_params_are_logged_at_info(monkeypatch, caplog):
    manifest = manifests.load_manifest_from_string(TEST_MANIFEST)
    tuning_input = TuningInput(16, 8192, 2, "local", "ssd")
    monkeypatch.setattr(
        operator,
        "get_tuning_inputs_from_manifest_hw_reqs",
        lambda m: tuning_input,
    )
    monkeypatch.setattr(
        operator,
        "get_tuning_inputs_from_real_instance_info_if_present",
        lambda m: None,
    )
    tuned_config = {
        "shared_buffers": "2048MB",
        "max_connections": 100,
    }
    monkeypatch.setattr(
        operator,
        "apply_postgres_tuning",
        lambda tuning, profile: tuned_config,
    )
    caplog.set_level(logging.INFO, logger=operator.__name__)

    operator.apply_postgres_config_tuning_to_manifest(
        constants.ACTION_INSTANCE_SETUP, manifest
    )

    assert f"Tuned config params: {tuned_config}" in caplog.messages


def test_action_install_os_extra_packages_constant():
    assert (
        constants.ACTION_INSTALL_OS_EXTRA_PACKAGES
        == "install_os_extra_packages"
    )


def test_install_os_pg_prereqs_playbook_contains_expected_roles():
    import os

    playbook_path = os.path.join(
        os.path.dirname(__file__),
        "..",
        "ansible",
        "v1",
        "install_os_pg_prereqs.yml",
    )
    with open(playbook_path) as f:
        data = yaml.safe_load(f)
    roles = [
        r.get("role") if isinstance(r, dict) else r
        for r in data[0].get("roles", [])
    ]
    assert "install_os_pg_prereqs" in roles


def test_install_os_extra_packages_playbook_contains_expected_role():
    import os

    playbook_path = os.path.join(
        os.path.dirname(__file__),
        "..",
        "ansible",
        "v1",
        "install_os_extra_packages.yml",
    )
    with open(playbook_path) as f:
        data = yaml.safe_load(f)
    roles = [
        r.get("role") if isinstance(r, dict) else r
        for r in data[0].get("roles", [])
    ]
    assert roles == ["install_os_extra_packages"]


def test_vm_only_runs_install_os_extra_packages_if_set(monkeypatch):
    m: manifests.InstanceManifest = manifests.load_manifest_from_string(
        TEST_MANIFEST
    )
    m.vm_only = True
    m.no_mount_disks = False
    m.os.extra_packages = ["some-package"]
    m.expiration_date = ""

    actions_called: list[str] = []

    def mock_register(destroy_base_path, manifest):
        manifest.uuid = "mock-uuid"
        manifest.manifest_snapshot_id = 1
        return None

    monkeypatch.setattr(
        operator, "register_or_update_manifest_in_cmdb", mock_register
    )
    monkeypatch.setattr(
        operator, "decrypt_and_set_aws_secrets_if_any", lambda manifest: None
    )
    monkeypatch.setattr(
        operator.cmdb,
        "get_last_successful_manifest_if_any",
        lambda uuid: None,
    )
    monkeypatch.setattr(
        operator.cmdb,
        "is_instance_ignore_listed",
        lambda name: False,
    )
    monkeypatch.setattr(
        operator,
        "ensure_vm",
        lambda manifest: (True, "mock-provider-id", "127.0.0.1"),
    )
    monkeypatch.setattr(
        operator, "check_ssh_ping_ok", lambda *args, **kwargs: True
    )
    monkeypatch.setattr(
        operator,
        "run_action",
        lambda action, manifest: (actions_called.append(action), (True, {}))[
            1
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        operator.do_main_loop(cli_dry_run=True, cli_env_manifest=m)
    assert exc_info.value.code == 0
    assert actions_called == [
        constants.ACTION_MOUNT_DISKS,
        constants.ACTION_INSTALL_OS_EXTRA_PACKAGES,
    ]

    # When no_mount_disks is True, only install_os_extra_packages should run
    actions_called.clear()
    m.no_mount_disks = True
    with pytest.raises(SystemExit) as exc_info:
        operator.do_main_loop(cli_dry_run=True, cli_env_manifest=m)
    assert exc_info.value.code == 0
    assert actions_called == [constants.ACTION_INSTALL_OS_EXTRA_PACKAGES]


@pytest.mark.parametrize(
    ("storage_type", "expected_calls"),
    [
        (constants.MF_SEC_VM_STORAGE_TYPE_LOCAL, 0),
        (constants.MF_SEC_VM_STORAGE_TYPE_NETWORK, 1),
    ],
)
def test_main_hw_change_check_only_runs_with_persistent_volumes(
    monkeypatch, storage_type, expected_calls
):
    m = manifests.load_manifest_from_string(TEST_MANIFEST)
    m.vm.storage_type = storage_type
    m.vm_only = True
    m.no_mount_disks = True
    m.expiration_date = ""
    previous_manifest = manifests.load_manifest_from_string(TEST_MANIFEST)

    def mock_register(destroy_base_path, manifest):
        manifest.uuid = "mock-uuid"
        manifest.manifest_snapshot_id = 1
        return None

    drop_calls = 0

    def mock_drop(manifest, dry_run):
        nonlocal drop_calls
        drop_calls += 1
        return False

    monkeypatch.setattr(
        operator, "register_or_update_manifest_in_cmdb", mock_register
    )
    monkeypatch.setattr(
        operator, "decrypt_and_set_aws_secrets_if_any", lambda manifest: None
    )
    monkeypatch.setattr(
        operator.cmdb,
        "get_last_successful_manifest_if_any",
        lambda uuid: previous_manifest,
    )
    monkeypatch.setattr(
        operator.cmdb,
        "is_instance_ignore_listed",
        lambda name: False,
    )
    monkeypatch.setattr(
        operator,
        "check_for_explicit_tag_signalled_expiration_date",
        lambda manifest: "",
    )
    monkeypatch.setattr(
        operator, "drop_old_instance_if_main_hw_reqs_changed", mock_drop
    )
    monkeypatch.setattr(
        operator,
        "ensure_vm",
        lambda manifest: (False, "mock-provider-id", "127.0.0.1"),
    )
    monkeypatch.setattr(
        operator,
        "check_setup_completed_marker_file_exists",
        lambda *args: True,
    )
    monkeypatch.setattr(
        operator, "check_ssh_ping_ok", lambda *args, **kwargs: True
    )
    monkeypatch.setattr(operator, "get_ssh_connstr", lambda manifest: "")

    with pytest.raises(SystemExit) as exc_info:
        operator.do_main_loop(cli_dry_run=True, cli_env_manifest=m)

    assert exc_info.value.code == 0
    assert drop_calls == expected_calls


def test_main_hw_change_drops_vm_in_vm_only_mode(monkeypatch):
    m = manifests.load_manifest_from_string(TEST_MANIFEST)
    m.vm.storage_type = constants.MF_SEC_VM_STORAGE_TYPE_NETWORK
    m.vm_only = True
    backing_instance = {
        "InstanceId": "old-provider-id",
        "InstanceType": "m7g.large",
    }
    terminated: list[tuple[str, list[str]]] = []

    monkeypatch.setattr(
        operator,
        "get_backing_vms_for_instances_if_any",
        lambda region, name: [backing_instance],
    )
    monkeypatch.setattr(
        operator,
        "resolve_instance_type_info",
        lambda instance_type, region: InstanceTypeInfo(
            instance_type=instance_type,
            region=region,
            arch="arm",
            cpu=1,
        ),
    )
    monkeypatch.setattr(
        operator,
        "terminate_instances_in_region",
        lambda region, instance_ids: terminated.append((region, instance_ids)),
    )
    monkeypatch.setattr(operator.time, "sleep", lambda seconds: None)

    assert operator.drop_old_instance_if_main_hw_reqs_changed(m)
    assert terminated == [(m.region, ["old-provider-id"])]


def test_ensure_vm_exits_before_recreating_at_limit(monkeypatch):
    m: manifests.InstanceManifest = manifests.load_manifest_from_string(
        TEST_MANIFEST
    )
    m.uuid = "mock-uuid"
    previous_vm = SimpleNamespace(
        deleted_on=None,
        provider_id="old-provider-id",
        login_user="ubuntu",
        ip_public="192.0.2.1",
        ip_private="10.0.0.1",
        sku="m7g.large",
    )

    monkeypatch.setattr(
        operator.cmdb,
        "get_latest_vm_by_uuid",
        lambda *args, **kwargs: previous_vm,
    )
    monkeypatch.setattr(
        operator, "check_ssh_ping_ok", lambda *args, **kwargs: False
    )
    monkeypatch.setattr(
        operator, "get_backing_vms_for_instances_if_any", lambda *args: []
    )
    monkeypatch.setattr(
        operator.cmdb, "mark_any_active_vms_as_deleted", lambda *args: None
    )
    monkeypatch.setattr(
        operator,
        "preprocess_ensure_vm_action",
        lambda *args: pytest.fail("VM recreation should not start"),
    )

    with pytest.raises(SystemExit) as exc_info:
        operator.ensure_vm(m, max_recreates=1, successful_recreates=1)

    assert exc_info.value.code == 1


def test_display_connect_strings_uses_grafana_public_ip(monkeypatch, caplog):
    m: manifests.InstanceManifest = manifests.load_manifest_from_string(
        TEST_MANIFEST
    )
    m.uuid = "mock-uuid"
    m.monitoring.grafana.enabled = True
    m.monitoring.grafana.externally_accessible = False
    monkeypatch.setattr(
        operator.cmdb,
        "get_instance_connect_strings",
        lambda manifest: ("", ""),
    )
    monkeypatch.setattr(operator, "get_ssh_connstr", lambda manifest: "")
    monkeypatch.setattr(
        operator.cmdb,
        "get_latest_vm_by_uuid",
        lambda instance_uuid: SimpleNamespace(
            ip_public="192.0.2.1", ip_private="10.0.0.1"
        ),
    )

    caplog.set_level(logging.INFO, logger=operator.__name__)
    operator.display_connect_strings(m)

    assert "*** GRAFANA URL *** - 'https://192.0.2.1:3000/'" in caplog.messages


def test_recreate_is_counted_only_after_provisioning_succeeds(monkeypatch):
    m: manifests.InstanceManifest = manifests.load_manifest_from_string(
        TEST_MANIFEST
    )
    m.expiration_date = ""

    def mock_register(destroy_base_path, manifest):
        manifest.uuid = "mock-uuid"
        manifest.manifest_snapshot_id = 1
        return None

    ensure_counts: list[int] = []
    action_calls = 0

    def mock_ensure_vm(
        manifest,
        max_recreates=0,
        successful_recreates=0,
    ):
        ensure_counts.append(successful_recreates)
        if len(ensure_counts) == 1:
            return True, "new-provider-id", "192.0.2.2"
        if len(ensure_counts) == 2:
            return False, "new-provider-id", "192.0.2.2"
        raise SystemExit(1)

    def mock_run_action(action, manifest):
        nonlocal action_calls
        action_calls += 1
        if action_calls == 1:
            raise Exception("provisioning failed")
        return True, {}

    monkeypatch.setattr(
        operator, "register_or_update_manifest_in_cmdb", mock_register
    )
    monkeypatch.setattr(
        operator, "decrypt_and_set_aws_secrets_if_any", lambda manifest: None
    )
    monkeypatch.setattr(
        operator.cmdb,
        "get_last_successful_manifest_if_any",
        lambda uuid: None,
    )
    monkeypatch.setattr(
        operator.cmdb,
        "get_latest_vm_by_uuid",
        lambda *args, **kwargs: object(),
    )
    monkeypatch.setattr(
        operator.cmdb,
        "is_instance_ignore_listed",
        lambda name: False,
    )
    monkeypatch.setattr(operator, "ensure_vm", mock_ensure_vm)
    monkeypatch.setattr(
        operator,
        "check_setup_completed_marker_file_exists",
        lambda *args: False,
    )
    monkeypatch.setattr(
        operator, "check_ssh_ping_ok", lambda *args, **kwargs: True
    )
    monkeypatch.setattr(operator, "run_action", mock_run_action)
    monkeypatch.setattr(
        operator, "write_connstr_to_s3_if_bucket_set", lambda manifest: None
    )
    monkeypatch.setattr(operator.time, "sleep", lambda seconds: None)

    with pytest.raises(SystemExit) as exc_info:
        operator.do_main_loop(
            cli_env_manifest=m,
            cli_max_recreates=1,
        )

    assert exc_info.value.code == 1
    assert ensure_counts == [0, 0, 1]
    assert action_calls == 2
