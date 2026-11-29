import pytest

from simulator.config.loader import load_profile
from simulator.config.models import EventDef
from simulator.config.validator import ConfigError, validate_profile
from tests.conftest import PROFILE


def test_generic_profile_is_valid():
    assert validate_profile(load_profile(PROFILE)) == []


def test_duplicate_vid_across_sv_dv_ec(profile):
    profile.variables.dv[0].id = 101            # collides with SVID 101
    assert any("duplicate VID" in e for e in validate_profile(profile))


def test_duplicate_ceid(profile):
    profile.events.append(EventDef(id=1001, name="Other"))
    assert any("duplicate CEID" in e for e in validate_profile(profile))


def test_predefined_link_references_must_exist(profile):
    from simulator.config.models import LinkDef
    profile.predefined_links.append(LinkDef(ceid=9999, rptids=[1]))
    errs = validate_profile(profile)
    assert any("unknown CEID 9999" in e for e in errs)


def test_unknown_yaml_key_is_rejected(tmp_path):
    bad = tmp_path / "p.yaml"
    bad.write_text(PROFILE.read_text().replace("mdln:", "mdlnn:"))
    with pytest.raises(ConfigError):
        load_profile(bad)
