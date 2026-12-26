"""Run production hot paths with bounded stand-ins. Requires an MSVC developer shell."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8-sig")


def function(source, signature):
    start = source.index(signature)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


native = read("src/Papyrus/sslThreadModel.cpp")
thread = read("src/Thread/Thread.cpp")
navmesh = read("src/Util/Navmesh.cpp")
animation = read("src/Thread/ThreadAnimation.cpp")
code = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <bit>
#include <cmath>
#include <cstdint>
#include <map>
#include <memory>
#include <numeric>
#include <optional>
#include <ranges>
#include <set>
#include <span>
#include <string>
#include <vector>
namespace RE { using BSFixedString = std::string; }
namespace Registry {
struct TagData {
    std::set<std::string> values;
    bool HasTag(const std::string& tag) const {return values.contains(tag);}
};
namespace Animation {
struct Stage {
    std::string id;
    TagData tags;
    const auto& GetId() const {return id;}
    const auto& GetTags() const {return tags;}
};
struct Scene {
    std::string id;
    std::vector<Stage> stages;
    bool allowed = true;
    const auto& GetId() const {return id;}
    size_t GetNumStages() const {return stages.size();}
    void ForEachStage(auto visitor) const {for(const auto& stage:stages) if(visitor(&stage)) break;}
};
}
struct Library {
    std::map<std::string, Animation::Scene*> byId;
    static Library* GetSingleton() {static Library l;return &l;}
    const auto* GetSceneById(const std::string& id) const {return byId.at(id);}
    void ReadScene(const Animation::Scene* scene,auto visit) const {visit(scene);}
};
}
using Registry::Animation::Scene;
struct Random {
    static inline size_t choice = 0;
    template<class T> static T draw(T low,T high){assert(choice>=low && choice<=high);return choice;}
};
struct Instance {
    Scene* activeScene;
    std::vector<const Scene*> pool;
    std::span<const Scene* const> GetThreadScenes() const {return pool;}
    const auto* GetActiveScene() const {return activeScene;}
    const auto* GetActiveStage() const {return &activeScene->stages.front();}
    bool CanSelectScene(const Scene* scene) const {return scene->allowed;}
    const Scene* PickOtherScene() const;
};
struct Script {
    std::string name;
    Script* GetTypeInfo(){return this;}
    static Script* GetScriptObject(Script* quest,const char*){return quest;}
};
#define QUESTARGS Script* a_qst, Instance* instance
#define GET_INSTANCE(failure) if (!instance) return failure
""" + function(native, "bool UseNativeSceneSearch(") + function(thread, "const Registry::Animation::Scene* Instance::PickOtherScene(") + function(
    native, "uint16_t SimilarityMask(") + function(native, "std::vector<RE::BSFixedString> FindSimilarSceneStageImpl(") + r"""
void verifySelection() {
    Scene active{"current", {{"active", {{"Standing","Furniture"}}}}};
    Scene sameId=active;
    Scene outside{"excluded",{{"a"},{"b"},{"third",active.stages[0].tags}},false};
    Scene first{"A",{{"first",active.stages[0].tags},{"second",active.stages[0].tags},
                     {"mismatch",{{"Standing"}}},{"correct",active.stages[0].tags}}};
    Scene second{"B",{{"first"},{"second"},{"later",active.stages[0].tags}}};
    Instance inst{&active,{&active,&sameId}};
    assert(!inst.PickOtherScene());
    inst.pool={&active,&sameId,&first,&second,&first};
    for(size_t i=0;i<3;++i) {
        Random::choice=i;
        assert(inst.PickOtherScene()==(i==1?&second:&first));
    }
    inst.pool={&active,&sameId,&outside,&first,&second};
    for(auto* s:inst.pool) Registry::Library::GetSingleton()->byId[s->id]=const_cast<Scene*>(s);
    Script controller{"sslThreadController"};
    auto find=[&](){return FindSimilarSceneStageImpl(&controller,&inst);};
    assert((find()==std::vector<std::string>{"A","correct"}));
    first.stages.back().tags.values.insert("PosSlow");
    assert((find()==std::vector<std::string>{"B","later"}));
    second.allowed=false;
    assert((find()==std::vector<std::string>{"",""}));
    controller.name="CustomController";
    assert(!UseNativeSceneSearch(&controller,&inst));
    controller.name="sslThreadModel";
    assert(UseNativeSceneSearch(&controller,&inst));
}
namespace synchronization {
struct Clip {int generator;std::string animationName;float localTime;float weight;};
using ActiveClip=Clip;
struct PendingAnimation {
    int actor{};
    std::vector<Clip> previousClips, observedClips, currentClips;
    int observedGenerator{};
    bool playbackHeld{};
};
namespace logger {void debug(auto&&...){}}
struct Instance {
    std::vector<Clip> sample;
    bool valid=true;
    bool GetActiveClips(int,std::vector<Clip>& out){if(!valid)return false;out=sample;return true;}
    bool HoldAnimation(PendingAnimation& p){return p.playbackHeld=(p.observedGenerator!=3);}
    void CheckPlaybackProgress(PendingAnimation&);
};
""" + function(animation, "void Instance::CheckPlaybackProgress(").replace(
    "a_pending.actor->GetFormID()", "a_pending.actor") + r"""
void test() {
    Instance inst;
    PendingAnimation p;
    p.previousClips={{2,"old",0.5f,1}};
    inst.sample={{1,"",0,1},{2,"old",0.6f,1},{3,"new",0.1f,1},{4,"loop",0.1f,1},{5,"low",1,0}};
    inst.CheckPlaybackProgress(p);
    assert(!p.playbackHeld && p.observedClips.size()==2);
    inst.sample[2].localTime+=.01f;
    inst.sample[3].localTime+=.01f;
    inst.CheckPlaybackProgress(p);
    assert(p.playbackHeld && p.observedGenerator==4);
    p.playbackHeld=false;
    inst.valid=false;
    inst.CheckPlaybackProgress(p);
    assert(p.currentClips.empty() && p.observedClips.empty());
    inst.valid=true;
    inst.sample={{2,"old",0.02f,1}};
    inst.CheckPlaybackProgress(p);
    assert(!p.playbackHeld);
    inst.sample[0].localTime=0.51f;
    inst.CheckPlaybackProgress(p);
    assert(p.playbackHeld && p.observedGenerator==2);
}
}
namespace spatial {
struct Point {float x,y,z;};
struct Bounds {Point min,max;};
struct Search {
    std::vector<Bounds> reached,reachedBounds;
    static constexpr size_t TRIANGLES_PER_BLOCK = 16;
    bool hasNavmesh=false;
    void prepare(){
""" + navmesh[navmesh.index("        hasNavmesh = !reached.empty();"):navmesh.index(
    "    std::optional<float> NavmeshReachability::GetWalkDistance")] + r"""
    void compare(Point a_targetPos,float a_snapRadius) const {
        constexpr float MAX_TARGET_BELOW_FLOOR=64.0f, MAX_TARGET_ABOVE_FLOOR=96.0f;
        std::vector<size_t> actual,expected;
""" + navmesh[navmesh.index("        const auto outside ="):navmesh.index(
    "            const auto closest = ClosestPointOnTriangle(a_targetPos")] + r"""
            actual.push_back(i-1);
        }
        for(size_t j=0;j<reached.size();++j) {
            const auto& tri = reached[j];
            if (a_targetPos.x < tri.min.x - a_snapRadius || a_targetPos.x > tri.max.x + a_snapRadius ||
                a_targetPos.y < tri.min.y - a_snapRadius || a_targetPos.y > tri.max.y + a_snapRadius ||
                a_targetPos.z < tri.min.z - 64.0f || a_targetPos.z > tri.max.z + 96.0f)
                continue;
            expected.push_back(j);
        }
        assert(actual==expected);
    }
};
void test(){
    for(size_t n:{1u,16u,17u,32u,65u,257u}){
        Search search;
        for(size_t i=0;i<n;++i) {
            float x=float(i)*25-500,y=float(i%17)*20-130;
            search.reached.push_back({{x,y,-60},{x+45,y+55,80}});
        }
        search.prepare();
        for(float x=-700;x<6500;x+=15) for(float z:{-125.f,-124.f,0.f,176.f,177.f})
            for(float radius:{80.f,110.f}) search.compare({x,0,z},radius);
    }
}
}
namespace clip_reuse {
namespace RE {
struct Control {float weight;};
struct hkbClipGenerator {const char* animationName;float localTime;Control* animationControl;};
struct hkStringPtr {static constexpr uintptr_t kManaged=1;};
}
struct ActiveClip {RE::hkbClipGenerator* generator;std::string animationName;float localTime;float weight;};
void capture(std::vector<ActiveClip>& a_clips, std::vector<RE::hkbClipGenerator*> inputs) {
""" + animation[animation.index("        size_t captured = 0;"):animation.index(
    "        for (const auto& activeNode : *activeNodes)", animation.index("        size_t captured = 0;"))] + r"""
    for(auto* input:inputs) addClip(input);
    a_clips.resize(captured);
}
void test(){
    std::vector<ActiveClip> clips;
    alignas(8) const char name[]="a long clip name to exercise the owned string buffer";
    alignas(8) const char other[]="replacement";
    RE::Control control{0.75f};
    RE::hkbClipGenerator a{name,1.0f,nullptr},b{other,1.5f,&control};
    capture(clips,{&a,&a,&b,nullptr});
    assert(clips.size()==2 && clips[0].animationName==name && clips[1].weight==.75f);
    b.animationName=name;b.localTime=3.0f;
    capture(clips,{&b,&b});
    assert(clips.size()==1 && clips[0].generator==&b && clips[0].localTime==3.0f && clips[0].animationName==name);
    capture(clips,{});
    assert(clips.empty());
}
}
int main(){verifySelection();synchronization::test();spatial::test();clip_reuse::test();}
"""

with tempfile.TemporaryDirectory(prefix="pplus-hotpaths-") as work:
    path = Path(work)
    (path / "hotpaths.cpp").write_text(code, encoding="utf-8")
    subprocess.run(["cl", "/nologo", "/O2", "/EHsc", "/std:c++latest", "/utf-8", "hotpaths.cpp"],
                   cwd=path, check=True)
    subprocess.run([str(path / "hotpaths.exe")], cwd=path, check=True, timeout=20)

print("PASS: weighted duplicate scene IDs, stage tags and fallback, clip restart/hold, navmesh pruning and order")
