import math

from crashcat.model import Signature
from crashcat.parser import parse_text
from crashcat.signature import extract_signature
from crashcat.similarity import FrameWeights, Params, score
from crashcat.templates import TemplateMiner


def S(root="E", tpl="msg", frames=("a.A.x", "a.B.y"), is_app=True, h=None):
    return Signature(root, tpl, tuple(frames), is_app, h or f"{root}|{tpl}|{'|'.join(frames)}")


FLAT = FrameWeights.from_signatures([])  # every key unseen -> equal idf


def test_identical_scores_one():
    s = S()
    b = score(s, s, FLAT, Params())
    assert b.gate and math.isclose(b.total, 1.0)


def test_gate_requires_same_root_type():
    b = score(S(root="E1"), S(root="E2"), FLAT, Params())
    assert b.gate is False and b.total == 0.0


def test_app_and_framework_signatures_are_compared_not_gated():
    b = score(S(is_app=True), S(is_app=False), FLAT, Params())
    assert b.gate is True and b.total > 0.9


def test_partial_class_credit():
    p = Params(decay=1.0)
    a = S(frames=("d.EntryDao_Impl.insert",))
    b = S(frames=("d.EntryDao_Impl.update",))
    r = score(a, b, FLAT, p)
    assert math.isclose(r.frame_sim, p.partial_class)
    assert r.contributions[0][1] == "d.EntryDao_Impl.update"


def test_helper_frame_downweighted(labelled_text):
    miner = TemplateMiner()
    sigs = [extract_signature(r, "com.driftwood.journal", miner) for r in parse_text(labelled_text)]
    w = FrameWeights.from_signatures(sigs)
    assert w.idf("com.driftwood.journal.ui.BaseFragment.getBinding") < \
        w.idf("com.driftwood.journal.profile.ProfileFragment.onDestroyView")


def test_http_status_mismatch_penalised():
    p = Params()
    a = S(tpl="HTTP 401 for GET https://h/v2/me")
    b = S(tpl="HTTP 500 for GET https://h/v2/me")
    same = score(a, a, FLAT, p)
    diff = score(a, b, FLAT, p)
    assert diff.msg_sim <= p.http_mismatch_penalty * 0.8 + 1e-9
    assert diff.total < same.total


def test_score_symmetric():
    a = S(frames=("a.A.x", "a.B.y", "a.C.z"), tpl="one two three")
    b = S(frames=("a.A.x", "a.D.q"), tpl="one two four")
    w = FrameWeights.from_signatures([a, b])
    assert math.isclose(score(a, b, w, Params()).total, score(b, a, w, Params()).total)


def test_message_jaccard():
    r = score(S(tpl="a b c d"), S(tpl="a b c e"), FLAT, Params())
    assert math.isclose(r.msg_sim, 3 / 5)


def test_empty_frames_do_not_divide_by_zero():
    r = score(S(frames=()), S(frames=()), FLAT, Params())
    assert r.gate


def test_idf_power_sharpens_helper_penalty():
    helper = "a.Base.getBinding"
    sigs = [S(frames=(helper, f"a.Caller{i}.go")) for i in range(6)]
    w = FrameWeights.from_signatures(sigs)
    soft = score(sigs[0], sigs[1], w, Params(idf_power=1.0, decay=1.0)).frame_sim
    sharp = score(sigs[0], sigs[1], w, Params(idf_power=2.0, decay=1.0)).frame_sim
    assert sharp < soft


def test_renamed_frame_with_same_caller_gets_credit():
    p = Params(decay=1.0, idf_power=1.0)
    old = S(frames=("a.DraftStore.autosave", "a.EditorVM.onTextChanged"))
    new = S(frames=("a.DraftRepository.persistDraft", "a.EditorVM.onTextChanged"))
    r = score(old, new, FLAT, p)
    assert math.isclose(r.frame_sim, (p.rename_credit + 1) / 2)


def test_different_callers_of_same_helper_get_no_rename_credit():
    p = Params(decay=1.0, idf_power=1.0)
    a = S(frames=("a.Base.getBinding", "a.ProfileFragment.onDestroyView"))
    b = S(frames=("a.Base.getBinding", "a.SearchFragment.onResume"))
    assert math.isclose(score(a, b, FLAT, p).frame_sim, 0.5)


def test_contributions_carry_match_and_weight():
    p = Params(decay=1.0, idf_power=1.0)
    r = score(S(frames=("d.Dao.insert", "d.Repo.save")), S(frames=("d.Dao.update", "d.Repo.save")), FLAT, p)
    (fa, fb, match, weight), second = r.contributions
    assert (fa, fb, match) == ("d.Dao.insert", "d.Dao.update", p.partial_class)
    assert weight > 0 and second[2] == 1.0
