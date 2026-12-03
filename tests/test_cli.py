from pg_spot_operator.cli import (
    ArgumentParser,
    display_selected_skus_for_region,
    str_boolean_false_to_empty_string,
    str_to_bool,
)
from pg_spot_operator.cloud_impl.cloud_structs import InstanceTypeInfo
from pg_spot_operator.manifests import InstanceManifest

# from pg_spot_operator.cli import (
#     ArgumentParser,
#     compile_manifest_from_cmdline_params,
# )
#
#
# def test_compile_manifest():
#     args: ArgumentParser = ArgumentParser()
#     args.instance_name = "x"
#     args.region = "y"
#
#     args.aws_security_group_ids = "x,y"
#     m = compile_manifest_from_cmdline_params(args)
#     assert len(m.aws.security_group_ids) == 2
#
#     args.aws_security_group_ids = ""
#     m = compile_manifest_from_cmdline_params(args)
#     assert len(m.aws.security_group_ids) == 0


def test_str_to_bool():
    assert str_to_bool("True")
    assert str_to_bool("true")
    assert str_to_bool("on")
    assert str_to_bool("yes")

    assert not str_to_bool("False")
    assert not str_to_bool("")
    assert not str_to_bool("no")


def test_str_boolean_false_to_empty_string():
    assert str_boolean_false_to_empty_string("no") == ""
    assert str_boolean_false_to_empty_string("True") == "True"


def test_min_savings_pct_argument():
    args = ArgumentParser(underscores_to_dashes=True).parse_args(
        ["--min-savings-pct", "65"]
    )

    assert args.min_savings_pct == 65


def test_min_sps_argument():
    args = ArgumentParser(underscores_to_dashes=True).parse_args([])
    assert args.min_sps == 0

    args = ArgumentParser(underscores_to_dashes=True).parse_args(
        ["--min-sps", "6"]
    )
    assert args.min_sps == 6


def test_display_selected_skus_shows_spot_placement_score(capsys):
    manifest = InstanceManifest(
        api_version="v1",
        kind="pg_spot_operator_instance",
        cloud="aws",
        region="eu-north-1",
        instance_name="test",
    )
    selected_sku = InstanceTypeInfo(
        instance_type="m6idn.large",
        arch="x86",
        region="eu-north-1",
        cpu=2,
        ram_mb=8192,
        monthly_spot_price=20,
        hourly_spot_price=0.03,
        monthly_ondemand_price=100,
        hourly_ondemand_price=0.14,
        spot_placement_score=7,
    )

    display_selected_skus_for_region([selected_sku], manifest)

    output = capsys.readouterr().out
    assert "SPS" in output
    assert "7" in output
