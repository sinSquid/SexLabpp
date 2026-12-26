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
stage = read("src/Registry/Animation/Stage.cpp")
assert "continuingStage = stageSynchronized && activeStage != a_nextStage;" in function(thread, "void Instance::AdvanceScene(")
assert "stageSynchronized = false;" in function(thread, "bool Instance::SetActiveScene(")
assert "continuingStage && !scaleChanged ? Placement::ReuseExact : Placement::Force" in function(animation, "void Instance::TryStartAnimations(")
assert "stageSynchronized = ReleaseAnimations();" in function(animation, "void Instance::UpdatePendingAnimations(")
assert "activePoolIndex.reset();" in function(thread, "bool Instance::SetActiveScene(")
load = function(stage, "void Stage::Load(")
assert load.index("similarityMask.store(") < load.index("tags.Load(")
code = r"""
#include <algorithm>
#include <array>
#include <atomic>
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
namespace RE {
using BSFixedString = std::string;
struct NiPoint3 {
    float x{},y{},z{};
    bool operator==(const NiPoint3&) const = default;
    float GetSquaredDistance(NiPoint3 p) const {return (x-p.x)*(x-p.x)+(y-p.y)*(y-p.y)+(z-p.z)*(z-p.z);}
};
struct TESObjectREFR {};
}
namespace Registry {
struct TagData {
    std::set<std::string> values;
    static inline int probes{};
    bool HasTag(const std::string& tag) const {++probes;return values.contains(tag);}
    bool AddAnnotation(const std::string& tag){return values.insert(tag).second;}
    bool RemoveAnnotation(const std::string& tag){return values.erase(tag)!=0;}
};
namespace Animation {
struct Stage {
    std::string id;
    TagData tags;
    const auto& GetId() const {return id;}
    static constexpr uint16_t invalidMask=0x8000;
    mutable std::atomic<uint16_t> similarityMask{invalidMask};
    Stage(std::string key,TagData value={}):id(key),tags(value){}
    Stage(const Stage& other):Stage(other.id,other.tags){}
    uint16_t GetSimilarityMask() const;
    bool AddAnnotation(const std::string&);
    bool RemoveAnnotation(const std::string&);
};
""" + function(stage, "uint16_t Stage::GetSimilarityMask(") + function(stage, "bool Stage::AddAnnotation(") + function(
    stage, "bool Stage::RemoveAnnotation(") + r"""
struct Scene {
    std::string id;
    std::vector<Stage> stages;
    bool allowed = true;
    uint64_t edited{};
    auto GetLastEditRevision()const{return edited;}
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
    static inline size_t choice = 0, retry = 0, calls = 0;
    template<class T> static T draw(T low,T high){
        const auto next=calls++==0?choice:retry;
        assert(next>=low && next<=high);return next;
    }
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
""" + function(native, "bool UseNativeSceneSearch(") + function(thread, "const Registry::Animation::Scene* Instance::PickOtherScene(") + function(native, "std::vector<RE::BSFixedString> FindSimilarSceneStageImpl(") + r"""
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
    int counts[2]{};
    for(size_t i=0;i<5;++i) for(size_t j=0;j<3;++j){
        Random::choice=i;Random::retry=j;Random::calls=0;
        auto* selected=inst.PickOtherScene();
        assert(selected==&first || selected==&second);
        assert(Random::calls==(i<2?2:1));
        ++counts[selected==&second];
    }
    assert(counts[0]==10 && counts[1]==5);
    inst.pool={&active,&sameId,&outside,&first,&second};
    for(auto* s:inst.pool) Registry::Library::GetSingleton()->byId[s->id]=const_cast<Scene*>(s);
    Script controller{"sslThreadController"};
    auto find=[&](){return FindSimilarSceneStageImpl(&controller,&inst);};
    Registry::Animation::Stage all{"all"};
    unsigned mask=0;
    for(auto* tag:{"Oral","Vaginal","Anal","Furniture","Toys","Magic","Lying",
                   "Standing","Forced","Unconscious","PosTagged","PosFast","PosSlow"}){
        mask=mask*2+1;
        assert(all.AddAnnotation(tag) && all.GetSimilarityMask()==mask);
    }
    assert(all.AddAnnotation("unrelated") && all.GetSimilarityMask()==8191);
    assert((find()==std::vector<std::string>{"A","correct"}));
    const auto probes=Registry::TagData::probes;
    assert((find()==std::vector<std::string>{"A","correct"}));
    assert(probes==Registry::TagData::probes);
    auto& edited=first.stages.back();
    const auto original=edited.GetSimilarityMask();
    assert(edited.AddAnnotation("PosSlow"));
    assert(edited.GetSimilarityMask()==(original | 4096));
    assert(edited.RemoveAnnotation("PosSlow") && edited.GetSimilarityMask()==original);
    assert(edited.AddAnnotation("PosSlow"));
    assert((find()==std::vector<std::string>{"B","later"}));
    second.allowed=false;
    assert((find()==std::vector<std::string>{"",""}));
    controller.name="CustomController";
    assert(!UseNativeSceneSearch(&controller,&inst));
    controller.name="sslThreadModel";
    assert(UseNativeSceneSearch(&controller,&inst));
}
namespace placement {
struct Root {struct {RE::NiPoint3 translate;} world;};
struct Actor {
    Root* root;
    RE::NiPoint3 pos{},angle{};
    int updates{};
    auto GetPosition()const{return pos;}
    auto GetAngle()const{return angle;}
    auto GetAngleZ()const{return angle.z;}
    auto* Get3D()const{return root;}
    void SetAngle(RE::NiPoint3 value){angle=value;}
    void SetPosition(RE::NiPoint3 value,bool){pos=value;}
    void Update3DPosition(bool){++updates;}
};
struct Coordinate {
    RE::NiPoint3 point{};
    float rotation{};
    auto AsNiPoint()const{return point;}
    const auto& GetOffset()const{return *this;}
    void Apply(Coordinate& dest)const{dest=*this;}
};
struct Stage {
    std::array<Coordinate,1> slots{};
    const auto& GetPositions()const{return slots;}
};
bool PlaceVRBody(Actor*,Coordinate){return false;}
namespace VRAnimObjects {void Update(Actor*,Coordinate){}}
struct Instance {
    std::array<Actor*,1>* activeAssignment;
    Stage* activeStage;
    struct RootHandle {const Root* root;const Root* get()const{return root;}} synchronizedRoot;
    Scene* activeScene{};
    Coordinate baseCoordinates{};
    Instance* GetPosition(Actor*){return this;}
    enum class Placement { Force, ReuseExact, CorrectDrift };
    void ReassertPlacement(size_t,Placement);
};
""" + function(thread, "void Instance::ReassertPlacement(") + r"""
void test(){
    Root root{},other{};
    Actor actor{&root};
    std::array actors{&actor};
    Stage stage{};
    Instance inst{&actors,&stage,&root};
    auto dispatch=[&](bool check){inst.ReassertPlacement(0,check?Instance::Placement::ReuseExact:Instance::Placement::Force);return actor.updates;};
    assert(dispatch(false)==1 && dispatch(true)==1);
    actor.pos.x=0.001f;
    inst.ReassertPlacement(0,Instance::Placement::CorrectDrift);
    assert(actor.updates==1 && dispatch(true)==2);
    actor.angle.x=0.01f;assert(dispatch(true)==3);
    actor.angle.y=0.01f;assert(dispatch(true)==4);
    actor.angle.z=0.001f;assert(dispatch(true)==5);
    actor.root=&other;assert(dispatch(true)==6);
    actor.root=nullptr;assert(dispatch(true)==7);
    actor.root=&root;root.world.translate.z=1;assert(dispatch(true)==8);
    root.world.translate.z=0;stage.slots[0].point.y=2;assert(dispatch(true)==9);
    root.world.translate.y=2;assert(dispatch(true)==9);
    assert(dispatch(false)==10);
}
}
namespace panel {
struct Entry {
    Scene* scene;
    int refreshes{};
    void RefreshTagsLocked(){++refreshes;}
};
void update(std::vector<Entry>& _entries,uint64_t& _editRevision,uint64_t revision) {
    auto* lib=Registry::Library::GetSingleton();
""" + function(read("src/Thread/Interface/Elements/SceneSelectPanel.cpp"), "if (_editRevision != revision)") + r"""
}
void test(){
    Scene changed{"A"},untouched{"A"},other{"B"};
    std::vector<Entry> list{{&changed},{&untouched},{&changed}};
    uint64_t revision=0;
    other.edited=1;update(list,revision,1);
    assert(revision==1 && list[0].refreshes==0 && list[1].refreshes==0);
    changed.edited=2;update(list,revision,2);update(list,revision,2);
    assert(list[0].refreshes==1 && list[2].refreshes==1 && list[1].refreshes==0);
    changed.edited=4;untouched.edited=3;update(list,revision,4);
    assert(list[0].refreshes==2 && list[2].refreshes==2 && list[1].refreshes==1);
}
}
namespace synchronization {
struct Clip {int generator;std::string animationName;float localTime;float weight;int32_t nodeIndex{};};
using ActiveClip=Clip;
struct PendingAnimation {
    int actor{};
    std::vector<Clip> previousClips, observedClips, currentClips;
    int observedGenerator{},observedNode{};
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
namespace access_order {
struct Candidate {RE::NiPoint3 floorPoint;float totalDist;};
std::vector<int> calls;
std::optional<float> probe(std::vector<Candidate> candidates,int open) {
    std::vector<const RE::TESObjectREFR*> ignoredRefs;
    RE::TESObjectREFR furniture;
    auto* a_furnitureRef=&furniture;
    RE::NiPoint3 a_targetPos;
    auto HasUnobstructedAccess=[&](auto pos,auto,const auto& refs){
        assert(refs.size()==1 && refs[0]==a_furnitureRef);
        calls.push_back((int)pos.x);return pos.x==open;
    };
""" + navmesh[navmesh.index("        if (candidates.empty())", navmesh.index("NavmeshReachability::GetWalkDistance")):navmesh.index(
    "    bool NavmeshReachability::IsEdgeBlockedByDoor")] + r"""
void test(){
    std::vector<Candidate> points;
    for(int i=0;i<48;++i) points.push_back({{float(i*11),0,0},float(i)});
    for(int ties:{0,1}) {
        std::reverse(points.begin(),points.end());
        if(ties)for(auto& p:points)p.totalDist=std::floor(p.totalDist/2);
        auto sorted=points;
        std::ranges::sort(sorted,{},&Candidate::totalDist);
        for(int open=-1;open<48;++open){
            std::vector<int> expected;
            std::optional<float> dist;
            for(const auto& p:sorted){
                if(expected.size()==24)break;
                int x=(int)p.floorPoint.x;
                if(std::ranges::any_of(expected,[&](int prev){return std::abs(x-prev)<=20;}))continue;
                expected.push_back(x);
                if(x==open*11){dist=p.totalDist;break;}
            }
            calls.clear();
            assert(probe(points,open*11)==dist && calls==expected);
        }
    }
    assert(!probe({},0));
}
}
namespace clip_reuse {
namespace RE {
struct Control {float weight;};
struct hkbClipGenerator {const char* animationName;float localTime;Control* animationControl;};
struct hkStringPtr {static constexpr uintptr_t kManaged=1;};
}
struct ActiveClip {RE::hkbClipGenerator* generator;std::string animationName;float localTime;float weight;int32_t nodeIndex{};};
void capture(std::vector<ActiveClip>& a_clips, std::vector<RE::hkbClipGenerator*> inputs) {
""" + animation[animation.index("        size_t captured = 0;"):animation.index(
    "        for (int32_t i = 0; i < activeNodes->size()", animation.index("        size_t captured = 0;"))] + r"""
    int32_t index=0;for(auto* input:inputs) addClip(input,index++);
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
    assert(clips[0].nodeIndex==0 && clips[1].nodeIndex==2);
    b.animationName=name;b.localTime=3.0f;
    capture(clips,{&b,&b});
    assert(clips.size()==1 && clips[0].generator==&b && clips[0].localTime==3.0f && clips[0].animationName==name);
    capture(clips,{});
    assert(clips.empty());
}
}
int main(){placement::test();panel::test();access_order::test();verifySelection();synchronization::test();spatial::test();clip_reuse::test();}
"""

with tempfile.TemporaryDirectory(prefix="pplus-hotpaths-") as work:
    path = Path(work)
    (path / "hotpaths.cpp").write_text(code, encoding="utf-8")
    subprocess.run(["cl", "/nologo", "/O2", "/EHsc", "/std:c++latest", "/utf-8", "hotpaths.cpp"],
                   cwd=path, check=True)
    subprocess.run([str(path / "hotpaths.exe")], cwd=path, check=True, timeout=20)

print("PASS: weighted duplicate scene IDs, stage tags and fallback, clip restart/hold, navmesh pruning and order")
