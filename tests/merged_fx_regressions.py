"""Execute the merged overlay and timer paths against Papyrus API stand-ins."""
import unittest
from full_review_papyrus_1111 import Array, NS, call, engine, event, without_diagnostics


class FxType(int):
    def __add__(self, other):
        return FxType(int(self) + int(other))

    def __sub__(self, other):
        return FxType(int(self) - int(other))

    def __radd__(self, other):
        if isinstance(other, str):
            return other + str(self)
        return int(other) + int(self)


class MergedFx(unittest.TestCase):
    def test_interval_starts_at_application_and_migrates_legacy_age(self):
        values = {}
        def set_value(actor, key, value):
            values[key] = value
            return value
        storage = NS(
            GetFloatValue=lambda actor, key, default=0.0: values.get(key, default),
            HasFloatValue=lambda actor, key: key in values,
            SetFloatValue=set_value,
            AdjustFloatValue=lambda actor, key, amount: set_value(actor, key, values.get(key, 0) + amount))
        lib = NS(APPLIED_SECONDS_PREFIX="s", APPLIED_GAME_TIME_PREFIX="t", LAST_APPLIED_TIME_PREFIX="legacy", LAST_COUNTED_GAME_TIME_PREFIX="checkpoint")
        def update(now, last, scale):
            return call("sslActorCumEffect", "AccumulateAppliedSeconds",
                dict(ActorLib=lib, StorageUtil=storage, akTarget="actor", aiType=FxType(1),
                    afNow=now, afLast=last, afTimescale=scale))[0]
        values.update(s1=0.0, t1=9.75)
        self.assertAlmostEqual(update(10.0, 9.0, 20.0), 1080.0)
        self.assertAlmostEqual(update(10.0, 9.8, 20.0), 1080.0)
        self.assertAlmostEqual(update(10.25, 10.0, 40.0), 1620.0)
        self.assertAlmostEqual(update(9.0, 10.25, 40.0), 1620.0)
        self.assertAlmostEqual(update(9.25, 9.0, 40.0), 2160.0)

        values.clear()
        values["legacy1"] = 10.0 / 20.0 * 86400.0 - 45.0
        self.assertAlmostEqual(update(10.0, 9.0, 20.0), 45.0)
        self.assertAlmostEqual(update(10.25, 10.0, 20.0), 1125.0)

    def test_replacement_tracks_nodes_only_after_success(self):
        for slot, variant in ((FxType(0), "legacy"), (FxType(-1), "legacy"),
                              (FxType(0), "new"), (FxType(-1), "new"), (FxType(0), "tracked")):
            selected = variant == "new"
            old = "SexLab/CumFx/Oral/1.dds"
            new = "SexLab/CumFx/Oral/2.dds"
            values = {"set2": "Oral", "layer2": FxType(1), "texture2": old, "seconds2": 37.0}
            tracked = {"nodes2": Array(["Face [ovl0]", "Body [ovl0]"])}
            nodes = {"Face [ovl0]": old, "Body [ovl0]": old}
            if selected:
                values = {"layer2": FxType(0)}
                tracked = {}
                nodes = {}
            elif variant == "tracked":
                tracked["areas2"] = Array(["Face"])
            def fallback_areas(*args):
                if variant != "legacy":
                    self.fail("an exact profile must not resolve areas by path")
                return Array(["Face"])
            def select_profile(*args):
                self.assertEqual(variant, "new")
                return Array(["Oral", "Face"])
            def set_value(actor, key, value):
                values[key] = value
                return value
            def apply(actor, female, area, index, texture, normal):
                nodes[f"{area} [ovl{index}]"] = texture
            storage = NS(GetStringValue=lambda actor,key,default="":values.get(key,default),
                GetIntValue=lambda actor,key,default=0:values.get(key,default),
                SetIntValue=set_value, SetStringValue=set_value, SetFloatValue=set_value,
                StringListToArray=lambda actor,key:tracked.get(key,Array()),
                StringListCopy=lambda actor,key,arr:tracked.update({key:Array(arr)}),
                IntListAdd=lambda *args:None)
            actor = NS(GetLeveledActorBase=lambda:NS(GetSex=lambda:True))
            body = without_diagnostics(engine["body"]("sslActorLibrary", "BeginOverlayLocked"))
            body = body.replace("GetSex() as Bool", "GetSex() != 0")
            engine["execute"](body, dict(akTarget=actor, aiType=FxType(2),
                StorageUtil=storage, ACTIVE_SET_PREFIX="set", ACTIVE_LAYER_PREFIX="layer", ACTIVE_AREAS_PREFIX="areas",
                LAST_APPLIED_TEXTURE_PREFIX="texture", APPLIED_SECONDS_PREFIX="seconds",
                APPLIED_GAME_TIME_PREFIX="time", LAST_COUNTED_GAME_TIME_PREFIX="checkpoint",
                APPLIED_TEXTURE_LIST="listed", APPLIED_NODES_PREFIX="nodes",
                GetFxSetCount=lambda *a:2, GetFxSetAreas=fallback_areas,
                PickFxSetWithAreas=select_profile,
                MiscUtil=NS(FileExists=lambda _:False),
                StringUtil=NS(Substring=lambda s,i,n:s[i:i+n],GetLength=len),
                Utility=NS(GetCurrentGameTime=lambda:42.0,CreateStringArray=lambda n:Array([""]*n)),
                PapyrusUtil=NS(ClearEmpty=lambda a:Array(s for s in a if s), SliceStringArray=lambda a,i:Array(a[i:])),
                GetFxOverlaySlot=lambda *a:slot, ApplyOverlay=apply,
                ClearFxLayer=lambda a,f,t,texture,owned:self.clear_nodes(nodes,texture,owned)))
            if selected:
                if slot == -1:
                    self.assertEqual(nodes, {})
                    self.assertNotIn("set2", values)
                    self.assertNotIn("areas2", tracked)
                else:
                    self.assertEqual(nodes, {"Face [ovl0]":old})
                    self.assertEqual(tracked["areas2"], ["Face"])
                    self.assertEqual(values["set2"], "Oral")
                continue
            if slot == -1:
                self.assertEqual(nodes, {"Face [ovl0]": old, "Body [ovl0]": old})
                self.assertEqual((values["layer2"], values["seconds2"]), (1, 37.0))
            else:
                self.assertEqual(nodes, {"Face [ovl0]":new})
                self.assertEqual(tracked["nodes2"], ["Face [ovl0]"])
                self.assertEqual((values["layer2"], values["seconds2"],values["time2"],values["checkpoint2"]),(2,0.0,42.0,42.0))

    def clear_nodes(self, nodes, texture, owned, shared=()):
        def remove_area(actor, female, area, path):
            for node in list(nodes):
                if node.startswith(area + " [ovl") and nodes[node] == path:
                    del nodes[node]
        call("sslActorLibrary", "ClearFxLayer", dict(akTarget="actor", isFemale=False,
            aiType=FxType(2), asTexture=texture, akNodes=Array(owned),
            NiOverride=NS(GetNodeOverrideString=lambda a,f,node,*args:nodes.get(node,"")),
            ClearOverlay=lambda a,f,node:nodes.pop(node), GetAreas=lambda:Array(["Body","Face"]),
            OtherFxUsesTextureInArea=lambda a,t,p,area:area in shared, RemoveAreaOverlay=remove_area))

    def test_same_texture_removals_preserve_other_layers(self):
        nodes = {"Body [ovl0]":"texture", "Face [ovl0]":"texture", "Face [ovl1]":"texture"}
        self.clear_nodes(nodes, "texture", ["Body [ovl0]", "Face [ovl0]"])
        self.assertEqual(nodes, {"Face [ovl1]":"texture"})

        nodes = {"Body [ovl0]":"texture", "Face [ovl0]":"texture"}
        self.clear_nodes(nodes, "texture", [], shared=["Face"])
        self.assertEqual(nodes, {"Face [ovl0]":"texture"})

    def test_only_reuse_exact_owned_node(self):
        result, _ = call("sslActorLibrary", "GetFxOverlaySlot", dict(
            akTarget="actor", isFemale=False, aiType=FxType(2), asArea="Body",
            asOldTexture="texture", akNodes=Array(["Body [ovl0]"]),
            GetNumSlots=lambda a:FxType(2),
            NiOverride=NS(GetNodeOverrideString=lambda *a:"texture"),
            GetEmptySlot=lambda *a:self.fail("owned occupied node was reusable")))
        self.assertEqual(result, 0)

    def test_busy_manual_update_waits_past_old_retry_limit(self):
        attempts = iter([0] * 50 + [17])
        waits = []
        result, _ = call("sslActorLibrary", "WaitForFxMutation", dict(
            akActor="actor", TryBeginFxMutation=lambda a:next(attempts),
            Utility=NS(WaitMenuMode=waits.append)))
        self.assertEqual((result,len(waits)), (17,50))

    def test_legacy_shared_texture_is_not_reinterpreted_using_new_areas(self):
        owner = FxType(1)
        for tracked, area, expected in (([], "Body", True), (["Face [ovl0]"], "Body", False),
                                        (["Face [ovl0]"], "Face", True)):
            result, _ = call("sslActorLibrary", "OtherFxUsesTextureInArea", dict(
                akTarget="actor", aiType=FxType(2), asTexture="shared", asArea=area,
                APPLIED_TEXTURE_LIST="list", LAST_APPLIED_TEXTURE_PREFIX="texture",
                APPLIED_NODES_PREFIX="nodes",
                StorageUtil=NS(IntListToArray=lambda *a:Array([owner]),
                    GetStringValue=lambda *a:"shared", StringListToArray=lambda *a:Array(tracked)),
                StringUtil=NS(Find=lambda text,prefix:text.find(prefix))))
            self.assertIs(result,expected)

    def test_tick_skips_while_layer_is_being_replaced_and_releases_token(self):
        for token in (0, 42):
            calls = []
            event("sslActorCumEffect", "OnUpdate", dict(ActorLib="bound", GetTargetActor=lambda:"actor",
                sslActorLibrary=NS(TryBeginFxMutation=lambda a:token,
                    EndFxMutation=lambda a,t:calls.append(("end",t))),
                UpdateTrackedFx=lambda a:calls.append(("tick",a))))
            self.assertEqual(calls, [("tick","actor"),("end",42)] if token else [])

    def test_unbound_legacy_effect_does_not_poll(self):
        calls = []
        for name in ("OnEffectStart","OnCellAttach","OnUpdate"):
            event("sslActorCumEffect", name, dict(ActorLib=None, UnregisterForUpdate=lambda:calls.append("stop")))
        self.assertEqual(calls, ["stop"])

    def test_marker_without_overlay_is_still_removed(self):
        removed = []
        actor = NS(RemoveSpell=removed.append)
        call("sslActorLibrary", "RemoveCumFxLocked", dict(akTarget=actor, aiType=2,
            FX_ALL=-1, FX_VAGINAL=0, FX_ANAL=1, FX_ORAL=2, CumOralSpell="marker",
            APPLIED_TEXTURE_LIST="effects", StorageUtil=NS(IntListRemove=lambda *a:0)))
        self.assertEqual(removed, ["marker"])

    def test_empty_remove_all_stops_polling_spell(self):
        removed, cleaned = [], []
        actor = NS(RemoveSpell=removed.append)
        call("sslActorLibrary", "RemoveCumFxLocked", dict(akTarget=actor, aiType=-1, FX_ALL=-1,
            APPLIED_TEXTURE_LIST="effects", StorageUtil=NS(IntListCount=lambda *a:0),
            MAX_FX_TYPES=3, RemoveCumFxLocked=lambda *a:None,
            abCumFX="poll", RemoveStrayOverlays=cleaned.append))
        self.assertEqual(removed, ["poll"])
        self.assertEqual(cleaned, [actor])


if __name__ == "__main__":
    unittest.main()
