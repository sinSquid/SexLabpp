"""Run the scene request and fallback code with actor/registry stand-ins."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

from full_review_papyrus_1111 import Array, NS, call, source

ROOT = Path(__file__).resolve().parents[1]


def function(file, signature):
    text = (ROOT / file).read_text(encoding="utf-8-sig")
    start = text.index(signature)
    end = text.index("\n    }", start)
    return text[start:end + 6] + "\n"


class SceneRequests(unittest.TestCase):
    def test_query_and_explicit_list_are_distinct(self):
        for query, ids, context in [(True, ["one"], "A,-B"), (False, ["two"], "!Meta"), (True, ["three"], "")]:
            thread = NS(SceneQueryTags="", RequestedSceneIDs=None, AddActorsA=lambda *_: True,
                        SetScenes=lambda _: None, CenterOnObject=lambda _: None,
                        SetFurnitureStatus=lambda _: None, AddContextEx=lambda _: None,
                        SetHook=lambda _: None, StartThread=lambda: "started")
            env = dict(NewThread=lambda: thread, Config=NS(DebugMode=False), akPositions=Array(),
                       akSubmissive=Array(), akCenter=None, aiFurniture=1, asHook="", asScenes=Array(ids),
                       asContext=context, abTagQuery=query, Utility=NS(ResizeStringArray=lambda a,n: Array(a[:n])))
            result, _ = call("SexLabFramework", "StartSceneRequest", env)
            self.assertEqual(result, "started")
            self.assertEqual(thread.SceneQueryTags, context if query else "")
            self.assertEqual(thread.RequestedSceneIDs, None if query else ids)

    def test_rejection_before_scene_change_preserves_playback(self):
        env = dict(asStage="", asNewScene="outside", aiRevision=3,
                   GetActiveScene=lambda: "original", IsCurrentPlayback=lambda revision: revision == 3,
                   _animationSyncPending=False, _sceneResetSyncPending=False, CanSelectScene=lambda _: False,
                   UnregisterForUpdate=lambda: self.fail("cancelled current stage"),
                   AddExperience=lambda *_: self.fail("awarded experience on rejection"),
                   SetActiveScene=lambda _: self.fail("attempted invalid change"))
        result, _ = call("sslThreadModel", "ResetSceneAtStage", env)
        self.assertFalse(result)
        self.assertFalse(env["_animationSyncPending"])
        self.assertFalse(env["_sceneResetSyncPending"])

    def test_search_preserves_original_pool_and_playback(self):
        for candidates, expected in [([], False), (["old"], False), (["old", "next"], True)]:
            chosen = []
            env = dict(SceneQueryTags="A", RequestedSceneIDs=Array(), PlaybackRevision=3,
                       _Positions=Array(), asTagString="B", GetSubmissives=Array,
                       GetPlayingScenes=lambda: Array(["old", "next"]), GetActiveScene=lambda: "old",
                       SexLabRegistry=NS(ValidateScenesA=lambda pool, *_: Array(candidates)),
                       CanSelectScene=lambda scene: scene == "next", IsCurrentPlayback=lambda _: True,
                       ResetScene=lambda scene: chosen.append(scene) or True,
                       EndAnimation=lambda: self.fail("ended active scene"))
            result, _ = call("sslThreadModel", "ResetAnimationQuick", env)
            self.assertEqual(result, expected)
            self.assertEqual(chosen, ["next"] if expected else [])

    def test_invalid_queued_request_does_not_replace_valid_request(self):
        env = dict(_sceneResetSyncPending=False, _nextSceneResetAt=0, _animationSyncPending=True,
                   _queuedSceneReset="", Utility=NS(GetCurrentRealTime=lambda: 10),
                   CanSelectScene=lambda scene: scene == "allowed")
        for scene, expected in [("allowed", True), ("outside", False)]:
            env["asNewScene"] = scene
            result, _ = call("sslThreadModel", "ResetScene", env)
            self.assertEqual(result, expected)
            self.assertEqual(env["_queuedSceneReset"], "allowed")

    def test_legacy_list_and_empty_request(self):
        for ids in ([], ["one", "two"]):
            observed = []
            thread = NS(AddActors=lambda *_: True, SetScenes=observed.append, RequestedSceneIDs=None,
                        CenterOnObject=lambda _: None, DisableBedUse=lambda _: None, SetHook=lambda _: None,
                        SetConsent=lambda _: None, StartThread=lambda: True, GetThreadID=lambda: 8)
            env = dict(Positions=Array(), Anims=Array(ids), Victim=None, Hook="", AllowBed=True,
                       CenterOn=None, Config=NS(DebugMode=False), NewThread=lambda: thread,
                       sslBaseAnimation=NS(AsSceneIDs=lambda values: Array(values)))
            result, _ = call("SexLabFramework", "StartSex", env)
            self.assertEqual(result, 8)
            self.assertEqual(observed, [ids] if ids else [])
            self.assertEqual(thread.RequestedSceneIDs, ids or None)

    def test_queued_change_rejected_or_superseded_during_sync(self):
        for outcome in ("rejected", "ignored", "started", "completed", "recycled"):
            with self.subTest(outcome=outcome):
                effects = []
                env = dict(PlaybackRevision=3, _animationSyncPending=True, _queuedSceneReset="queued",
                           _sceneResetSyncPending=False, _animationStarted=False, HasPlayer=False, LeadIn=False,
                           GetActiveScene=lambda: "old", SetupRevision=1, TraceStartupPhase=lambda *_: None,
                           OnStageChangedUpdateHUD=lambda: effects.append("hud"),
                           ConfigureStageTimer=lambda _: effects.append("timer"), SendThreadEvent=effects.append,
                           ConsumeFixedLengthTimerExpiration=lambda: False)
                def reset(scene):
                    self.assertEqual(scene, "queued")
                    env["_animationSyncPending"] = outcome == "started"
                    if outcome == "completed":
                        env["GetActiveScene"] = lambda: "queued"
                    if outcome == "recycled":
                        env["PlaybackRevision"] += 1
                    return outcome != "rejected"
                env.update(ResetScene=reset, IsCurrentPlayback=lambda r: r == env["PlaybackRevision"])
                call("sslThreadModel", "OnAnimationSynchronized", env)
                expected = ["hud", "timer", "AnimationStart"] if outcome in ("rejected", "ignored") else []
                self.assertEqual(effects, expected)
                self.assertEqual(env["_queuedSceneReset"], "")

    def test_release_clears_both_constraints(self):
        model = source("sslThreadModel")
        reset = model.split("\nFunction Initialize()\n", 1)[1].split("\nEndFunction", 1)[0]
        self.assertIn('SceneQueryTags = ""', reset)
        self.assertIn("RequestedSceneIDs = none", reset)

    def test_native_fallback_and_final_check(self):
        tags = "src/Registry/Define/Tags.cpp"
        code = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <ranges>
#include <string>
#include <string_view>
#include <set>
#include <shared_mutex>
#include <optional>
#include <vector>
using namespace std;
namespace RE { struct Actor {}; }
namespace logger { void info(auto&&...) {} void warn(auto&&...) {} }
namespace Registry {
struct TagData {
    set<string> values;
    bool IsEmpty() const { return values.empty(); }
    void AddTag(string s) { values.insert(s); }
    bool HasTags(const TagData& tags, bool all) const {
        auto test = [&](auto& tag){ return values.contains(tag); };
        return all ? ranges::all_of(tags.values,test) : ranges::any_of(tags.values,test);
    }
};
struct TagDetails {
    enum TagType { Required, Disallow, Optional, Total };
    TagData _tags[Total];
    TagDetails(const vector<string_view>);
    bool MatchTags(const TagData&) const;
};
''' + function(tags, "TagDetails::TagDetails(const std::vector<std::string_view>") + function(tags, "bool TagDetails::MatchTags(") + r'''
struct ActorFragment {
    RE::Actor* actor;
    auto GetActor() const { return actor; }
    bool IsSubmissive() const { return false; }
};
namespace Animation {
struct Scene {
    string id;
    TagData tags;
    bool usable = true;
    bool furniture = false;
    const auto& GetId() const {return id;}
    const auto& GetName() const {return id;}
    bool IsCompatibleTags(const TagDetails& q) const {return q.MatchTags(tags);}
    bool IsCompatibleFurniture(bool type) const {return type == furniture;}
    bool RequiresFurniture() const {return furniture;}
    bool HasAssignment(const auto&) const {return usable;}
};
}
using Scenes = vector<const Animation::Scene*>;
struct Library {
    Scenes all;
    int lookups = 0;
    mutable shared_mutex _mScenes;
    void FilterSceneTags(Scenes&, const TagDetails&) const;
    static Library* GetSingleton() {static Library lib;return &lib;}
    void ReadScene(const Animation::Scene* s, auto f) const { f(s); }
    Scenes LookupScenesMatching(const auto&, const TagDetails& q, const auto&, const auto&) {
        ++lookups;
        Scenes result;
        for(auto* s:all) if(s->IsCompatibleTags(q)) result.push_back(s);
        return result;
    }
    Scenes LookupScenes(const auto&, const auto&, const auto&) {++lookups;return all;}
};
''' + function('src/Registry/Library.cpp', 'void Library::FilterSceneTags(') + r'''
}
namespace Util {auto StringSplit(const string&, const char*) {return vector<string_view>{};}}
struct Instance {
    enum SceneType {Primary, LeadIn, Custom, Total};
    enum class FurniturePreference {Disallow, Allow};
    using SceneMapping = array<Registry::Scenes,Total>;
    SceneMapping scenes{};
    struct Pos { Registry::ActorFragment data; };
    vector<Pos> positions;
    struct { struct { bool type = false; } offset; } center;
    string sceneQueryTags;
    optional<Registry::TagDetails> sceneQuery;
    set<string> requestedSceneIDs;
    bool MatchesSceneRequest(const Registry::Animation::Scene*) const;
    bool CanSelectScene(const Registry::Animation::Scene*) const;
    vector<Registry::ActorFragment> InitializeScenes(const SceneMapping&, FurniturePreference);
};
''' + function("src/Thread/Thread.cpp", "bool Instance::MatchesSceneRequest(") + function(
            "src/Thread/Thread.cpp", "bool Instance::CanSelectScene(") + function(
            "src/Thread/ThreadCtor.cpp", "std::vector<Registry::ActorFragment> Instance::InitializeScenes(") + r'''
int main() {
    using namespace Registry;
    Animation::Scene one{"one", {{"A","B"}}}, two{"two", {{"A","C"}}}, outside{"outside", {{"D"}}};
    Animation::Scene invalid{"bad", {{"A"}}, false}, chair{"chair", {{"A"}}, true, true};
    auto* lib=Library::GetSingleton();
    lib->all={&one,&two,&outside,&invalid,&chair};
    Instance::SceneMapping input{};
    input[0]={&invalid};
    input[1]={&outside,&one};
    input[2]={&two,&outside};
    auto fallback=[&](vector<string_view> terms, Scenes expected) {
        Instance t;
        t.sceneQuery.emplace(terms);
        t.InitializeScenes(input,Instance::FurniturePreference::Disallow);
        assert(t.scenes[0]==expected);
        assert(!t.CanSelectScene(&chair));
        for(const auto& group:t.scenes)
            for(auto* scene:group) assert(t.CanSelectScene(scene));
        assert(!t.CanSelectScene(&outside));
    };
    fallback({"A"},{&one,&two});
    fallback({"A","B"},{&one});
    fallback({"A","-C"},{&one});
    fallback({"~B","~C","!Context"},{&one,&two});
    fallback({"A","-A"},{});
    Instance explicitList;
    explicitList.requestedSceneIDs={"bad"};
    lib->lookups=0;
    explicitList.InitializeScenes(input,Instance::FurniturePreference::Allow);
    assert(lib->lookups==0 && explicitList.scenes[0].empty());
    assert(!explicitList.CanSelectScene(&one));
    explicitList.requestedSceneIDs={"one","two"};
    input[0]={&one,&two,&outside};
    explicitList.InitializeScenes(input,Instance::FurniturePreference::Allow);
    assert((explicitList.scenes[0]==Scenes{&one,&two}));
    for(int i=0;i<10;++i) {
        assert(explicitList.CanSelectScene(i%2 ? &one : &two));
        assert(!explicitList.CanSelectScene(&outside));
    }
    Instance next;
    next.InitializeScenes({},Instance::FurniturePreference::Disallow);
    assert(lib->lookups==1 && next.CanSelectScene(&outside));
    Instance changed;
    changed.sceneQuery.emplace(vector<string_view>{"A"});
    assert(changed.CanSelectScene(&one));
    one.tags.values.erase("A");
    assert(!changed.CanSelectScene(&one));
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "request.cpp"
            exe = src.with_suffix(".exe")
            src.write_text(code, encoding="utf-8")
            subprocess.run([os.environ.get("CXX", "cl"), "/nologo", "/std:c++latest", "/EHsc",
                            str(src), "/Fe:" + str(exe)], cwd=tmp, check=True)
            subprocess.run([str(exe)], check=True, timeout=15)


if __name__ == "__main__":
    unittest.main()
