"""Exercise production stage selection and public legacy queries with Papyrus stand-ins."""
import unittest

from full_review_papyrus_1111 import Array, NS, call, engine


class StageTimer(unittest.TestCase):
    def test_rewind_keeps_all_prior_stages(self):
        for target in (2, 3):
            history = Array(["first", "second", "third", "fourth"])
            result = []
            env = dict(ToStage=target, Stage=4, _StageHistory=history, _Positions=Array(),
                       Utility=NS(ResizeStringArray=lambda values, size: Array(values[:size])),
                       GetActiveStage=lambda: history[history.Length - 1],
                       StartStage=lambda prior, stage: result.extend([*prior, stage]))
            call("sslThreadModel", "GoToStage", env)
            self.assertEqual(result, history[:target])

    def test_rewind_to_repeated_stage_keeps_target_in_history(self):
        observed = []
        env = dict(ToStage=2, Stage=4, _StageHistory=Array(["A","B","C","B"]), _Positions=Array(),
                   GetActiveStage=lambda: "B", Utility=NS(ResizeStringArray=lambda values, size: Array(values[:size])),
                   StartStage=lambda history, stage: observed.append((history, stage)))
        call("sslThreadModel", "GoToStage", env)
        self.assertEqual(observed, [(["A", "B"], "B")])

    def test_self_loop_rearms_timer_only_for_current_playback(self):
        for cancelled, stage_id in ((False, "loop"), (False, ""), (True, "loop")):
            effects = []
            env = dict(PlaybackRevision=1, asNextStageId=stage_id, asHistory=Array(["loop"]),
                       GetActiveScene=lambda: "scene", SexLabRegistry=NS(GetStartAnimation=lambda _: "loop"),
                       GetActiveStage=lambda: "loop", _animationSyncPending=False,
                       Config=NS(HOOKID_STAGESTART=1), SendThreadEvent=lambda _: None,
                       RunHook=lambda _: None, ReStartTimer=lambda: effects.append("timer"))
            def advance(history, stage):
                if cancelled:
                    env["PlaybackRevision"] += 1
                return history
            env.update(IsCurrentPlayback=lambda revision: revision == env["PlaybackRevision"],
                       AdvanceScene=advance)
            call("sslThreadModel", "StartStage", env)
            self.assertEqual(effects, [] if cancelled else ["timer"])

    def test_stale_scene_selection_and_hook_cannot_touch_replacement(self):
        for accepted in (False, True):
            env = dict(asNewScene="new", asStage="target", aiRevision=1, PlaybackRevision=1,
                       SexLabRegistry=NS(StageExists=lambda *_: True), CanSelectScene=lambda _: True,
                       _animationSyncPending=False, _sceneResetSyncPending=False,
                       _Positions=Array(), _StageHistory=Array(), GetActiveScene=lambda: "before",
                       UnregisterForUpdate=lambda: None, AddExperience=lambda *_: None,
                       RegisterForSingleUpdate=lambda _: self.fail("registered for replacement"),
                       SortAliasesToPositions=lambda: self.fail("sorted replacement aliases"))
            env["IsCurrentPlayback"] = lambda revision: revision == env["PlaybackRevision"]
            def select(_):
                env.update(PlaybackRevision=2, _animationSyncPending=True, _sceneResetSyncPending=True)
                return accepted
            env["SetActiveScene"] = select
            self.assertFalse(call("sslThreadModel", "ResetSceneAtStage", env)[0])
            self.assertTrue(env["_animationSyncPending"] and env["_sceneResetSyncPending"])

        for boundary in ("hook", "advance"):
            env = dict(PlaybackRevision=1, asNextStageId="target", asHistory=Array(), GetActiveStage=lambda: "old",
                       Config=NS(HOOKID_STAGESTART=1), SendThreadEvent=lambda _: None)
            env["IsCurrentPlayback"] = lambda revision: revision == env["PlaybackRevision"]
            def change():
                env.update(PlaybackRevision=2, _StageHistory=Array(["replacement"]))
            def hook(_):
                if boundary == "hook":
                    change()
            def advance(*_):
                self.assertEqual(boundary, "advance")
                change()
                return Array(["stale"])
            env.update(RunHook=hook, AdvanceScene=advance)
            call("sslThreadModel", "StartStage", env)
            self.assertEqual(env["_StageHistory"], ["replacement"])

    def test_similar_scene_returns_native_pair_or_empty_pair(self):
        for pair in (["new", "match"], ["", ""]):
            env = dict(UseNativeSceneSearch=lambda: True, FindSimilarSceneStageImpl=lambda: Array(pair))
            result, _ = call("sslThreadModel", "FindSimilarSceneStage", env)
            self.assertEqual(result, pair)

    def test_search_starts_at_third_stage_and_compares_tag_values(self):
        read = []

        def tags(scene, stage):
            read.append((scene, stage))
            return Array([stage in ("active", "match")])

        env = dict(UseNativeSceneSearch=lambda: False, GetActiveScene=lambda: "old", GetActiveStage=lambda: "active",
                   CheckSpecificStageTags=tags, GetPlayingScenes=lambda: Array(["old", "new"]),
                   SexLabRegistry=NS(GetAllStages=lambda _: Array(["s1", "s2", "match"])),
                   Utility=NS(CreateStringArray=lambda n, v: Array([v] * n)))
        result, _ = call("sslThreadModel", "FindSimilarSceneStage", env)
        self.assertEqual(result, ["new", "match"])
        self.assertEqual(read, [("old", "active"), ("new", "match")])

    def test_exhausted_timer(self):
        for name, candidate, accepted, stale, expected in (
            ("found", ["new", "branch"], True, False, [("new", "branch", 7)]),
            ("empty", ["", ""], False, False, ["restart"]),
            ("reset refused", ["new", "branch"], False, False, [("new", "branch", 7), "restart"]),
            ("slot reused", ["new", "branch"], True, True, []),
            ("scene changed", ["new", "branch"], True, False, []),
        ):
            with self.subTest(name=name):
                effects = []
                active = ["old"]
                env = dict(PlaybackRevision=7, ThreadWaitsForOrgasm=lambda: True, _animationSyncPending=False,
                           GetActiveScene=lambda: active[0], GetActiveStage=lambda: "stage",
                           IsCurrentPlayback=lambda rev: rev == env["PlaybackRevision"],
                           ReStartTimer=lambda: effects.append("restart"))

                def find():
                    if stale:
                        env["PlaybackRevision"] += 1
                    if name == "scene changed":
                        active[0] = "other"
                    return Array(candidate)

                def reset(*args):
                    effects.append(args)
                    return accepted

                env.update(FindSimilarSceneStage=find, ResetSceneAtStage=reset)
                call("sslThreadModel", "AdvanceFromTimer", env)
                self.assertEqual(effects, expected)

    def test_direct_stage_reset_uses_exact_stage_and_its_strips(self):
        for stale in (False, True):
            observed = []
            current = ["old"]
            def change(scene):
                current[0] = scene
                return True
            def experience(*args):
                if stale:
                    env["PlaybackRevision"] += 1
            env = dict(asNewScene="new", asStage="branch-B", aiRevision=3, PlaybackRevision=3,
                       IsCurrentPlayback=lambda rev: rev == env["PlaybackRevision"], _animationSyncPending=False,
                       _Positions=Array([1]), _StageHistory=Array(["previous"]),
                       AddExperience=experience, GetActiveScene=lambda: current[0], CanSelectScene=lambda _: True, SetActiveScene=change,
                       UnregisterForUpdate=lambda: None, SortAliasesToPositions=lambda: None,
                       ActorAlias=Array([NS(TryLockAndUnpause=lambda: None,
                                            ResetPositionForSceneChange=lambda *args: observed.append(args))]),
                       SexLabRegistry=NS(StageExists=lambda *_: True, GetStripDataA=lambda scene, stage: Array([stage]), GetPositionSexA=lambda _: Array([1])),
                       Utility=NS(CreateStringArray=lambda *_: Array()), StartStage=lambda history, stage: observed.append(stage))
            ok, _ = call("sslThreadModel", "ResetSceneAtStage", env)
            self.assertEqual(ok, not stale)
            self.assertEqual(observed, [] if stale else [("branch-B", 1, 3), "branch-B"])

    def test_invalid_exact_stage_preserves_pending_state_and_existing_timer(self):
        env = dict(asNewScene="known", asStage="missing", aiRevision=3, _animationSyncPending=False,
                   _sceneResetSyncPending=False, SexLabRegistry=NS(StageExists=lambda *_: False),
                   UnregisterForUpdate=lambda: self.fail("invalid stage cancelled timer"))
        ok, _ = call("sslThreadModel", "ResetSceneAtStage", env)
        self.assertFalse(ok)
        self.assertFalse(env["_animationSyncPending"] or env["_sceneResetSyncPending"])


class LegacyQueries(unittest.TestCase):
    def test_race_key_lookup_checks_the_index(self):
        for keys, expected in ((["first"], 1), (["missing"], 0), (["", "second", "missing"], 1)):
            env = dict(RaceKeys=Array(keys), GetRaceTypes=lambda: Array(["first", "second"]))
            self.assertEqual(call("sslBaseAnimation", "CountValidRaceKey", env)[0], expected)

    def test_proxy_list_trims_before_reading_and_skips_holes(self):
        class Flags(Array):
            def RFind(self, value, end):
                return next(i for i in range(end, -1, -1) if self[i] == value)

        for size in (4, 126, 127):
            synced = []
            env = dict(Valid=Flags([True] * (size + 1)), Slotted=size,
                       SyncBackEnd=lambda: synced.append(1),
                       GetAliases=lambda: Array(None if i == 2 else str(i) for i in range(size)),
                       Utility=NS(RandomInt=lambda lo, hi: lo),
                       sslUtility=NS(AnimationArray=lambda n: Array([None] * n)))
            result, _ = call("sslAnimationSlots", "GetList", env)
            expected = [str(i) for i in reversed(range(size)) if i != 2][:125]
            self.assertEqual(result, expected)
            self.assertEqual(synced, [1])

    def test_empty_proxy_pool_returns_none(self):
        env = dict(SyncBackEnd=lambda: None, _proxyid=Array(), asScene="missing")
        self.assertIsNone(call("sslAnimationSlots", "GetSetAnimation", env)[0])

    def test_random_scene_excludes_all_current_duplicates(self):
        for ids in (["old", "old"], ["old", "old", "new"]):
            effects = []
            env = dict(asNewScene="", UseNativeSceneSearch=lambda: False,
                       PickOtherScene=lambda: self.fail("custom pool bypassed"),
                       GetPlayingScenes=lambda: Array(ids), GetActiveScene=lambda: "old",
                       PapyrusUtil=NS(RemoveString=lambda a, value: Array(i for i in a if i != value)),
                       Utility=NS(RandomInt=lambda lo, hi: lo), SendThreadEvent=effects.append,
                       ResetScene=effects.append)
            call("sslThreadController", "PickRandomScene", env)
            self.assertEqual(effects, ["AnimationChange", "new"] if "new" in ids else [])

    def test_native_random_does_not_export_the_pool(self):
        for selected in ("", "new"):
            effects = []
            env = dict(asNewScene="", UseNativeSceneSearch=lambda: True, PickOtherScene=lambda: selected,
                       GetPlayingScenes=lambda: self.fail("unexpected pool copy"), GetActiveScene=lambda: "old",
                       SendThreadEvent=effects.append, ResetScene=effects.append)
            call("sslThreadController", "PickRandomScene", env)
            self.assertEqual(effects, ["AnimationChange", "new"] if selected else [])

    def test_unavailable_actor_thread_ids(self):
        for idx in (-1, 0, 1):
            result, _ = call("sslThreadSlots", "GetThread", dict(aiThreadID=idx, Threads=Array(["a"])))
            self.assertEqual(result, "a" if idx == 0 else None)

    def test_thread_scan_stops_at_active_slot(self):
        class Unexpected:
            @property
            def IsLocked(self):
                raise AssertionError("queried a slot after an active slot")
        for slots, expected in (([NS(IsLocked=False), NS(IsLocked=True), Unexpected()], True), ([], False)):
            value, _ = call("sslThreadSlots", "IsRunning", dict(Threads=Array(slots)))
            self.assertIs(value, expected)

    def test_race_key_and_editor_id(self):
        keys = Array(["first", "meta"])
        for race, key, expected in (("known", "first", True), ("known", "meta", True),
                                    ("known", "other", False), ("missing", "first", False)):
            env = dict(RaceID=race, RaceKey=key, GetRaceByEditorID=lambda name: "known" if name == "known" else None,
                       GetAllRaceKeys=lambda target=None: keys)
            # Papyrus treats a missing form as false for a bool return.
            body = engine["body"]("sslCreatureAnimationSlots", "HasRaceID").replace("Race target =", "target =")
            result, _ = engine["execute"](body, env)
            self.assertEqual(bool(result), expected)
            present, _ = call("sslCreatureAnimationSlots", "HasRaceKey", env)
            self.assertEqual(present, key in keys)

    def test_pick_uses_limit_and_proxy_order(self):
        ids = Array(["unknown", "B", "A", "B"])
        for limit, expected in ((0, []), (1, ["B"]), (2, ["B", "A"]), (4, ["B", "A", "B"])):
            proxies = Array(["A", "B"])
            env = dict(Limit=limit, Aggressive=False, Positions=Array(["actor"]),
                       sslUtility=NS(AnimationArray=lambda n: Array([None] * n)),
                       PickByActorsImpl=lambda *_: ids)
            def convert(candidates, bound):
                local = dict(asSceneIDs=candidates, aiLimit=bound, _proxyid=proxies,
                             SyncBackEnd=lambda: None, GetNthAlias=lambda i: proxies[i],
                             sslUtility=env["sslUtility"], PapyrusUtil=NS(ClampInt=lambda x, a, b: max(a, min(x, b))),
                             FindProxyIndices=lambda slots, keys, maximum: Array([slots.index(k) for k in keys if k in slots][:maximum]))
                return call("sslAnimationSlots", "AsLimitedBaseAnimation", local)[0]
            env["AsLimitedBaseAnimation"] = convert
            result, _ = call("sslAnimationSlots", "PickByActors", env)
            self.assertEqual(result, expected)


if __name__ == "__main__":
    unittest.main()
