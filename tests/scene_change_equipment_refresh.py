"""Exercise extracted Papyrus and verify the native equipment event wiring."""
from pathlib import Path
import re
import runpy
import sys
from types import SimpleNamespace as NS
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "dist/Source/Scripts"
ALIAS = (SCRIPTS / "sslActorAlias.psc").read_text(encoding="utf-8")
THREAD = (SCRIPTS / "sslThreadModel.psc").read_text(encoding="utf-8")
NATIVE = (ROOT / "src/Papyrus/sslThreadModel.cpp").read_text(encoding="utf-8")
HEADER = (ROOT / "src/Papyrus/sslThreadModel.h").read_text(encoding="utf-8")
ANIMATING = THREAD.split("\nState Animating\n", 1)[1].split("\nEndState", 1)[0]

original_argv = sys.argv
try:
    sys.argv = ["scene_select_hotkey.py", "--papyrus-only"]
    harness = runpy.run_path(str(ROOT / "tests/scene_select_hotkey.py"))
finally:
    sys.argv = original_argv


def run_body(source, name, env):
    env["Returned"] = harness["Returned"]
    source = re.sub(r"(?im)^([ \t]*)(?:Actor|Form)(?:\[\])? (\w+)(?=\s*=)", r"\1\2", source)
    code = harness["translated_body"](source, name)
    try:
        exec(code, env)
    except harness["Returned"] as result:
        return result.value


class EquipmentEvents:
    """A stand-in for the native event source and VM queue."""

    def __init__(self):
        self.playbacks = {}
        self.serial = 0

    def begin(self, actor, revision, setup):
        current = self.playbacks.get(actor)
        if current is None or current.identity != (revision, setup):
            self.playbacks[actor] = NS(identity=(revision, setup), pending=set(), ticket=0)

    def track(self, actor, item, equipped):
        self.playbacks[actor].pending.add((item, equipped))

    def emit(self, actor, item, equipped):
        watch = self.playbacks.get(actor)
        if not watch or (item, equipped) not in watch.pending:
            return None
        watch.pending.remove((item, equipped))
        if watch.ticket:
            return None
        self.serial += 1
        watch.ticket = self.serial
        return actor, watch.identity[0], watch.ticket

    def complete(self, actor, revision, ticket, setup):
        watch = self.playbacks.get(actor)
        if not watch or watch.identity != (revision, setup) or watch.ticket != ticket:
            return False
        watch.ticket = 0
        return True

    def discard(self, revision):
        self.playbacks = {a: watch for a, watch in self.playbacks.items() if watch.identity[0] != revision}


class SceneChangeRefresh(unittest.TestCase):
    def deliver(self, events, callback, current_revision, setup, complete=None):
        actor, revision, ticket = callback
        run_body(THREAD, "OnSceneEquipmentRefresh", dict(
            akActor=actor, aiRevision=revision, aiTicket=ticket,
            IsCurrentPlayback=lambda r: r == current_revision,
            CompleteSceneEquipmentRefresh=complete or (lambda a, r, t: events.complete(a, r, t, setup)),
        ))

    def test_consecutive_swaps_refresh_in_each_separate_completion_batch(self):
        for order in (("A", "B"), ("B", "A")):
            events = EquipmentEvents()
            refreshes = []
            actor = type("Actor", (), {"QueueNiNodeUpdate": lambda self: refreshes.append("refresh")})()
            events.begin(actor, 4, 20)
            events.track(actor, "A", False)
            events.begin(actor, 4, 20)
            events.track(actor, "B", False)
            for item in order:
                self.deliver(events, events.emit(actor, item, False), 4, 20)
            self.assertEqual(refreshes, ["refresh", "refresh"])
            self.assertIsNone(events.emit(actor, order[0], False))

    def test_overlapping_completions_coalesce_and_wrong_actor_does_not_match(self):
        events = EquipmentEvents()
        refreshes = []
        actor = type("Actor", (), {"QueueNiNodeUpdate": lambda self: refreshes.append("refresh")})()
        previous_actor = object()
        events.begin(actor, 4, 20)
        events.track(actor, "armor", False)
        events.track(actor, "prop", True)
        self.assertIsNone(events.emit(previous_actor, "armor", False))
        self.assertIsNone(events.emit(actor, "prop", False))
        callback = events.emit(actor, "prop", True)
        self.assertIsNone(events.emit(actor, "armor", False))
        self.deliver(events, callback, 4, 20)
        self.assertEqual(refreshes, ["refresh"])

    def test_stop_before_alias_clear_and_reuse_reject_old_callback(self):
        events = EquipmentEvents()
        calls = []
        actor = type("Actor", (), {"QueueNiNodeUpdate": lambda self: calls.append("refresh")})()
        events.begin(actor, 6, 30)
        events.track(actor, "armor", False)
        old = events.emit(actor, "armor", False)

        def discard(retired):
            self.assertEqual(retired, 6)
            self.deliver(events, old, env["PlaybackRevision"], 30,
                         lambda *args: self.fail("old callback reached native refresh during exit"))
            events.discard(retired)

        env = dict(PlaybackRevision=6, UnregisterForUpdate=lambda: None,
                   DiscardSceneEquipmentRefresh=discard, sslSystemConfig=NS(GetSettingInt=lambda _: -1),
                   Config=NS(CLIMAXTYPE_LEGACY=1), _QuickResetScenes=False, STATE_END="Ending",
                   GoToState=lambda state: calls.append(state))
        run_body(ANIMATING, "EndAnimation", env)
        self.assertEqual(calls, ["Ending"])
        events.begin(actor, 8, 31)
        events.track(actor, "armor", False)
        new = events.emit(actor, "armor", False)
        events.discard(6)
        self.deliver(events, old, 8, 31)
        self.deliver(events, new, 8, 31)
        self.assertEqual(calls, ["Ending", "refresh"])

    def test_callback_cannot_update_nodes_when_stop_interleaves_during_native_call(self):
        env = dict(akActor=NS(QueueNiNodeUpdate=lambda: self.fail("late node update")),
                   aiRevision=4, aiTicket=8, active=4)
        def complete(*_):
            env["active"] = 5
            return True
        env.update(CompleteSceneEquipmentRefresh=complete, IsCurrentPlayback=lambda rev: rev == env["active"])
        run_body(THREAD, "OnSceneEquipmentRefresh", env)

    def test_alias_stops_before_touching_accessory_if_strip_returns_after_exit(self):
        lifecycle = NS(revision=9)
        original = [None, None, None]
        actor = NS(IsEquipped=lambda form: self.fail("stale alias examined the accessory"))
        def strip(policy, defaults, overrides, history, target, revision):
            self.assertEqual((target, revision), (actor, 9))
            lifecycle.revision = 10
            return ["stale result"]
        env = dict(_ActorRef=actor, _Thread=NS(IsCurrentPlayback=lambda revision: revision == lifecycle.revision),
                   aiRevision=9, aiStripData=12, aiPositionGenders=0, _equipment=original,
                   _stripCstm=[], GetStripSettings=list, StripByDataForSceneChange=strip)
        run_body(ALIAS, "ResetPositionForSceneChange", env)
        self.assertIs(env["_equipment"], original)

    def test_alias_registers_accessory_before_equipping_and_skips_unchanged(self):
        for wanted, worn in ((True, True), (False, False), (True, False), (False, True)):
            calls = []
            actor = NS(IsEquipped=lambda _: worn,
                       EquipItem=lambda *args: calls.append("equip"),
                       UnequipItem=lambda *args: calls.append("unequip"))
            def track(target, prop, direction, revision):
                self.assertEqual((target, prop, direction, revision), (actor, "prop", wanted, 9))
                calls.append("track")
                return True
            env = dict(_ActorRef=actor, _Thread=NS(IsCurrentPlayback=lambda revision: revision == 9),
                       aiRevision=9, aiStripData=12, aiPositionGenders=0 if wanted else 2,
                       _equipment=[], _stripCstm=[], _sex=1, _Strapon="prop",
                       Math=NS(LogicalAnd=lambda a, b: a & b), GetStripSettings=list,
                       StripByDataForSceneChange=lambda *args: [],
                       TrackSceneChangeAccessory=track)
            run_body(ALIAS, "ResetPositionForSceneChange", env)
            self.assertEqual(calls, [] if wanted == worn else ["track", "equip" if wanted else "unequip"])

    def test_only_different_scene_uses_conditional_refresh(self):
        for new_scene, accepted, expected in (
            ("old", True, ["legacy", "start"]),
            ("new", True, ["sort", ("switch", 1), "start"]),
            ("new", False, []),
        ):
            calls = []
            env = dict(asNewScene=new_scene, asStage="stage", aiRevision=1,
                       _animationSyncPending=False, _Positions=["actor"], _StageHistory=[],
                       IsCurrentPlayback=lambda revision: True, UnregisterForUpdate=lambda: None,
                       GetActiveScene=lambda: "old", AddExperience=lambda *args: None,
                       CanSelectScene=lambda scene: True, SetActiveScene=lambda scene: accepted, SortAliasesToPositions=lambda: calls.append("sort"),
                       SexLabRegistry=NS(StageExists=lambda *args: True, GetStripDataA=lambda *args: [12],
                                         GetPositionSexA=lambda *args: [1]),
                       ActorAlias=[NS(TryLockAndUnpause=lambda: None, ResetPosition=lambda *args: calls.append("legacy"),
                                      ResetPositionForSceneChange=lambda a, b, rev: calls.append(("switch", rev)))],
                       Utility=NS(CreateStringArray=lambda n: []), StartStage=lambda *args: calls.append("start"),
                       RegisterForSingleUpdate=lambda _: None, ANIMATING_UPDATE_INTERVAL=0.5, Log=lambda *args: None)
            self.assertEqual(run_body(THREAD, "ResetSceneAtStage", env), accepted)
            self.assertEqual(calls, expected)

    def test_setup_only_skips_refresh_for_empty_equipment_and_unchanged_prop(self):
        for equipment, prop, worn, wanted, expected in (
            ([None, None, None], None, False, False, []),
            ([None, None, None], "prop", True, True, []),
            ([None, None, None], "prop", False, True, ["equip", "refresh"]),
            ([None, None, None], "prop", True, False, ["unequip", "refresh"]),
            ([None, "right", None], None, False, False, ["refresh"]),
            ([None, None, "left"], None, False, False, ["refresh"]),
            ([None, None, None, "armor"], "prop", False, True, ["equip", "refresh"]),
        ):
            actions = []
            actor = NS(IsEquipped=lambda _: worn, EquipItem=lambda *args: actions.append("equip"),
                       UnequipItem=lambda *args: actions.append("unequip"),
                       QueueNiNodeUpdate=lambda: actions.append("refresh"))
            env = dict(_sex=1, _ActorRef=actor, _Strapon=prop, _stripCstm=[],
                       aiStripData=128, aiPositionGenders=0 if wanted else 2,
                       Math=NS(LogicalAnd=lambda a,b: a & b), StripForSetup=lambda *args: equipment,
                       GetStripSettings=list, Debug=NS(SendAnimationEvent=lambda *args: None),
                       _Thread=NS(tid="0"), RegisterForModEvent=lambda *args: None)
            env["ApplyStraponEquipState"] = lambda: run_body(ALIAS,"ApplyStraponEquipState",env.copy())
            run_body(ALIAS, "ReadyActor", env)
            self.assertEqual(actions, expected)
            self.assertIs(env["_equipment"], equipment)

    def test_native_authorizes_by_event_source_and_current_playback(self):
        event = NATIVE.split("class SceneEquipmentEvents", 1)[1].split("void RegisterSceneEquipmentEvents()", 1)[0]
        for fragment in ("a_event->actor->As<RE::Actor>()", "it->second.actor != actor->GetHandle()",
                         "refresh.pending.find(a_event->baseObject)", "!(item->second & mask)",
                         "refresh.callbackTicket != 0", "OnSceneEquipmentRefresh"):
            self.assertIn(fragment, event)
        wrapper = NATIVE.split(" StripByDataForSceneChange(", 1)[1].split(" TrackSceneChangeAccessory(", 1)[0]
        self.assertNotIn("callbackTicket =", wrapper)
        self.assertIn("refresh.setupTicket != instance->GetSetupTicket()", wrapper)
        apply = NATIVE.split(" ApplyStripPolicy(", 1)[1].split(" StripByDataEx(ALIASARGS", 1)[0]
        self.assertLess(apply.index("actor != a_expectedActor"), apply.index("manager->UnequipObject("))
        self.assertLess(apply.index("TrackSceneEquipment("), apply.index("manager->UnequipObject("))
        self.assertIn("if (!a_sceneRevision && (!a_initialStrip ||", apply)
        self.assertIn("actor->Update3DModel();", apply)
        consume = NATIVE.split("bool ConsumeSceneEquipmentRefresh(", 1)[1].split("void DiscardSceneEquipmentRefreshes(", 1)[0]
        for fragment in ("IsEquipmentPlayback(a_quest, a_revision)", "refresh.callbackTicket != a_ticket",
                         "refresh.playbackRevision != a_revision", "refresh.setupTicket != instance->GetSetupTicket()",
                         "refresh.actor != a_actor->GetHandle()", "refresh.alias->GetActorReference() != a_actor"):
            self.assertIn(fragment, consume)
        self.assertIn("refresh.callbackTicket = 0;", consume)
        self.assertIn("a_entry.second.playbackRevision != a_revision", NATIVE)
        self.assertIn("ClearAllSceneEquipmentRefreshes();", (ROOT / "src/Serialization.h").read_text(encoding="utf-8"))
        self.assertIn('REGISTERFUNC(CompleteSceneEquipmentRefresh, "sslThreadModel", false);', HEADER)


if __name__ == "__main__":
    unittest.main()
