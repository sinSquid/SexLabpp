"""Exercise production AABB projection, contact ordering and frame-local fitting with MSVC."""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
ni = root / 'src/Thread/Interaction/NiSurface'
bounds = (root/'src/Registry/Util/RayCast/ObjectBound.cpp').read_text(encoding='utf-8')
actor = (ni/'ActorState.cpp').read_text(encoding='utf-8')
manager = (ni/'CollisionManager.cpp').read_text(encoding='utf-8')
actor_geometry = (ni/'ActorGeometry.cpp').read_text(encoding='utf-8')
shaft = (ni/'Shaft.cpp').read_text(encoding='utf-8')
surface = (ni/'SurfaceCache.cpp').read_text(encoding='utf-8')


def section(s, first, end):
    start = s.index(first)
    return s[start:s.index(end, start)]


project = section(bounds, '    const glm::mat3 projection =', '    return bound;')
inside = section(actor, '    bool ActorState::Frame::IsInsideHead(', '    void ActorState::Frame::RecordInteraction(')
general = section(manager, '    void Scene::DetectVaginalInteractions(', '    void Manager::OnFrameUpdate(')
record = section(actor, '    void ActorState::Frame::RecordInteraction(', '    bool ActorState::Frame::DetectKissing(')
fit = section(shaft, '                const bool reuse =', '                return segment;') + 'return segment;'
reset = section(shaft, '    void Shaft::UpdateCollisionShape(', '        if (').split('{', 1)[1]
assert reset.strip() == 'fittedSegment.reset();'
assert 'position.interactions.swap(position.pendingInteractions)' in manager
assert 'position.pendingInteractions.clear();' in manager

code = r'''
#define GLM_ENABLE_EXPERIMENTAL
#include <glm/ext.hpp>
#include <glm/gtx/euler_angles.hpp>
#include <algorithm>
#include <array>
#include <memory>
#include <chrono>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <optional>
#include <random>
#include <vector>

struct Bound {
    glm::vec3 boundMin,boundMax,rotation,worldBoundMin,worldBoundMax;
};
static Bound optimized(Bound bound, glm::vec3 glmBodyPosition, glm::vec3 glmLocalTRotated) {
''' + project + r'''
    return bound;
}
static void checkBounds() {
    std::mt19937 gen(17);
    std::uniform_real_distribution<float> coord(-8192.f,8192.f), angle(-6.3f,6.3f);
    auto next=[&]() { return glm::vec3{coord(gen),coord(gen),coord(gen)}; };
    for(int i=0;i<12000;++i){
        auto p=next(),q=next();
        const auto body=next(), translation=next();
        if(i%4==0)q.z=p.z;
        if(i%9==0)q=p;
        Bound b{glm::min(p,q),glm::max(p,q),{angle(gen),angle(gen),angle(gen)},{},{}};
        if(i%5==0)b.rotation={0.f,0.f,0.f};
        const glm::mat3 rot=glm::eulerAngleXYZ(b.rotation.x,b.rotation.y,b.rotation.z);
        glm::vec3 lo{std::numeric_limits<float>::max()}, hi{-std::numeric_limits<float>::max()};
        for(unsigned c=0;c<8;++c) {
            const glm::vec3 corner{c&1?b.boundMax.x:b.boundMin.x,c&2?b.boundMax.y:b.boundMin.y,c&4?b.boundMax.z:b.boundMin.z};
            const auto world=body+rot*(corner+translation);
            lo=glm::min(lo,world);hi=glm::max(hi,world);
        }
        auto result=optimized(b,body,translation);
        assert(lo == result.worldBoundMin && hi == result.worldBoundMax);
    }
}

namespace frame_tests {
namespace RE {using NiPoint3 = glm::vec3;}
namespace Registry {enum class Sex {Male};}
struct Bounds {
    float edge;
    bool IsPointInside(const RE::NiPoint3& p) const {return p.x<=edge;}
};
struct Sample {
    float edge{};
    mutable int projections{};
    Bounds Project()const{++projections;return {edge};}
};
struct Actor {
    bool loaded{};
    int reads{};
    void GetGraphVariableBool(const char*,bool& out){++reads;out=loaded;}
};
struct ActorState {
    Actor* actor;
    struct Toe {struct {RE::NiPoint3 translate;} world;};
    struct {Toe *leftToe{},*rightToe{};bool animObjectA{},animObjectB{},animObjectRight{},animObjectLeft{};} geometry;
    struct {bool any(Registry::Sex)const{return false;}} sex;
    struct Frame {
        ActorState& state;
        Sample headSample;
        mutable std::optional<Bounds> projectedHead;
        bool vaginalOpening{};
        int contacts{},oral{},limbs{},kiss{},toes{},objects{};
        bool IsInsideHead(const RE::NiPoint3&)const;
        bool operator!=(const Frame& other)const{return this!=&other;}
        void DetectVaginalContact(const Frame&){++contacts;}
        void DetectVaginalOral(const Frame&){++oral;}
        void DetectVaginalLimb(const Frame&){++limbs;}
        void DetectKissing(const Frame&){++kiss;}
        void DetectToeSucking(const Frame&,const RE::NiPoint3&,const RE::NiPoint3&){++toes;}
        void DetectAnimObjectFace(const Frame&){++objects;}
    };
};
struct Scene {
    void DetectVaginalInteractions(std::vector<ActorState::Frame>&,const ActorState::Frame&);
    void DetectGeneralInteractions(std::vector<ActorState::Frame>&,const ActorState::Frame&);
};
''' + inside + general + r'''
void test(){
    Actor actor{};
    ActorState a{&actor},b{&actor};
    std::vector<ActorState::Frame> frames{{a,{1}},{b,{2}}};
    Scene scene;
    auto sample=[&]{
        scene.DetectGeneralInteractions(frames,frames[0]);
        scene.DetectVaginalInteractions(frames,frames[0]);
    };
    sample();
    assert(!actor.reads && frames[1].kiss==1 && !frames[1].limbs && !frames[1].objects);
    ActorState::Toe toe{};
    a.geometry.animObjectRight=true;a.geometry.leftToe=&toe;
    sample();assert(actor.reads==1 && !frames[1].objects && !frames[1].toes);
    actor.loaded=true;a.geometry.rightToe=&toe;frames[0].vaginalOpening=true;
    sample();
    assert(actor.reads==2 && frames[0].objects==1 && frames[1].objects==1);
    assert(!frames[0].contacts && frames[1].contacts==1 && frames[0].oral==1 && frames[1].limbs==1);
    assert(frames[0].toes==1 && frames[1].toes==1 && frames[1].kiss==3);
    assert(!frames[0].headSample.projections);
    assert(frames[0].IsInsideHead({1,0,0}) && !frames[0].IsInsideHead({2,0,0}));
    assert(frames[0].headSample.projections==1);
    frames.clear();frames.push_back({a,{2}});
    assert(!frames[0].projectedHead && frames[0].IsInsideHead({2,0,0}));
}
}
struct Interaction {
    unsigned partner,action;
    int payload;
    bool operator<(const Interaction& o)const {
        return partner<o.partner || (partner==o.partner && action<o.action);
    }
};
struct ActorState {
    std::vector<Interaction> interactions,pendingInteractions;
    struct Frame {ActorState& state;void RecordInteraction(Interaction);};
};
''' + record + r'''
static void checkContacts(){
    ActorState actor;
    ActorState::Frame frame{actor};
    actor.interactions.push_back({3,2,20});
    for(auto v : {Interaction{5,1,1}, {2,3,2}, {5,1,3}, {2,1,4}})
        frame.RecordInteraction(v);
    assert(actor.interactions.size()==1 && actor.interactions.front().payload==20);
    actor.interactions.swap(actor.pendingInteractions);actor.pendingInteractions.clear();
    assert(actor.interactions.size()==3);
    assert(actor.interactions[0].payload==4 && actor.interactions[1].payload==2 && actor.interactions[2].payload==1);
    for(int round=0;round<10;++round){
        frame.RecordInteraction({2,1,round});
        actor.interactions.swap(actor.pendingInteractions);actor.pendingInteractions.clear();
        assert(actor.interactions.size()==1 && actor.interactions.front().payload==round);
    }
    auto cap=actor.pendingInteractions.capacity();
    frame.RecordInteraction({2,1,1});
    assert(cap==actor.pendingInteractions.capacity());
}
namespace Settings { bool bAdjustNodes=false; }
namespace Eigen {using Vector3f=float;}
namespace GeometryMath {
    int fits=0;
    float ToEigen(float x){return x;}
    float LeastSquares(const std::vector<float>& v,float) { ++fits;return v.front()+v.back(); }
}
constexpr float MIN_SHAFT_LENGTH=1;
struct Node { struct { float translate; } world; };
struct Shaft {
    mutable std::optional<float> fittedSegment;
    std::vector<Node*> skeletonNodes;
    void BeginFrame(){
''' + reset + r'''
    }
    float fit() const{
''' + fit + r'''
    }
};
static void checkFit(){
    Node a{{1}},b{{2}};
    Shaft s{{},{&a,&b}};
    assert(s.fit()==3 && s.fit()==3 && GeometryMath::fits==1);
    a.world.translate=4;s.BeginFrame();
    assert(s.fit()==6 && GeometryMath::fits==2);
    Settings::bAdjustNodes=true;
    assert(s.fit()==6);a.world.translate=7;assert(s.fit()==9 && GeometryMath::fits==4);
    Settings::bAdjustNodes=false;
    assert(s.fit()==9 && s.fit()==9 && GeometryMath::fits==5);
}
namespace equipment {
struct Biped {
    struct Object { std::shared_ptr<int> partClone; int* part=nullptr; int* addon=nullptr; };
    std::array<Object,42> objects{};
};
namespace RE {
struct Actor {
    std::shared_ptr<Biped> biped;
    int reads=0;
    const auto& GetBiped(){++reads;return biped;}
};
}
''' + section(surface,'        void HashValue(', '        // Asset paths') + r'''
struct Geometry {
    bool parent=true;
    struct Runtime {std::shared_ptr<int> skinInstance;} data{std::make_shared<int>(0)};
    Runtime& GetGeometryRuntimeData(){return data;}
};
struct Surface {std::shared_ptr<Geometry> geometry;int* skinInstance;};
constexpr int SHAFT_EQUIPMENT_STABLE_FRAMES=2;
namespace logger {void info(const char*,double,const char*){}}
struct Shaft {
    RE::Actor* ownerActor=nullptr;
    std::optional<int> collisionShape;
    std::optional<float> fittedSegment;
    std::optional<Surface> surface;
    uint64_t equipmentSignature=0;
    int stableEquipmentFrames=0,searches=0;
    bool surfaceSearchPending=false;
    void Bind(){
        auto geometry=std::make_shared<Geometry>();
        surface.emplace(Surface{geometry,geometry->data.skinInstance.get()});
    }
    void DiscoverSurface(RE::Actor*){++searches;Bind();}
    void UpdateCollisionShape(std::optional<std::uint64_t>& a_frameEquipmentSignature);
};
''' + section(shaft,'    void Shaft::UpdateCollisionShape(', '        auto* skinData = surface->skinInstance->skinData.get();') + r'''
}
struct ActorGeometry { std::vector<Shaft> shafts;void UpdateShafts(); };
''' + section(actor_geometry,'    void ActorGeometry::UpdateShafts()', '    std::optional<ShaftSize>') + r'''
void checkEquipment(){
    RE::Actor actor{std::make_shared<Biped>()};
    ActorGeometry geometry;
    geometry.shafts.resize(3);
    for(auto& shaft:geometry.shafts) shaft.ownerActor=&actor;
    auto& bound=geometry.shafts.back();
    bound.Bind();

    geometry.UpdateShafts(); // Two missing surfaces, one actor signature read.
    assert(actor.reads==1 && geometry.shafts[0].stableEquipmentFrames==1);
    actor.biped->objects[0].partClone=std::make_shared<int>(1);
    geometry.UpdateShafts(); // Equipment changed during the settle window.
    assert(actor.reads==2 && geometry.shafts[0].stableEquipmentFrames==1);
    geometry.UpdateShafts();
    assert(actor.reads==3 && geometry.shafts[0].searches==1 && geometry.shafts[1].searches==1 && bound.searches==0);
    geometry.UpdateShafts();
    assert(actor.reads==3); // All surfaces bound: no hash.
    bound.surface->geometry->parent=false;
    geometry.UpdateShafts(); // Same-frame invalidation counts as the first steady frame.
    assert(actor.reads==4 && bound.stableEquipmentFrames==1 && !bound.surface);
    geometry.UpdateShafts();
    assert(actor.reads==5 && bound.searches==1 && bound.surface);

    actor.biped.reset();
    geometry.shafts[0].surface.reset();
    bound.surface.reset();
    geometry.UpdateShafts();
    assert(actor.reads==6 && bound.equipmentSignature==0 && geometry.shafts[0].equipmentSignature==0);
    RE::Actor second{std::make_shared<Biped>()};
    ActorGeometry another;
    another.shafts.emplace_back().ownerActor=&second;
    another.UpdateShafts();
    assert(second.reads==1 && another.shafts.front().equipmentSignature!=0);
}
}
int main(){frame_tests::test();checkBounds();checkContacts();checkFit();equipment::checkEquipment();}
'''
for s in (shaft,surface):
    assert 'sample.totalWeight += influence.weight;' in s
    assert 'position / sample.totalWeight' in s
    assert 'totalWeight += influence.weight' not in s[s.index('bone.transform = bone.node->world * skinData->GetBoneDataSkinToBone'):]

override = os.environ.get('GLM_INCLUDE_DIR')
if override:
    inc = Path(override)
else:
    roots = (root.parent / (root.name + '-build-tools') / 'XmakePackages/g/glm',
             Path(os.environ['LOCALAPPDATA']) / '.xmake/packages/g/glm')
    inc = next((p for cache in roots for p in cache.glob('*/*/include')
                if (p/'glm/ext.hpp').is_file()), None)
if not inc:
    raise SystemExit('Set GLM_INCLUDE_DIR to the installed GLM include directory')
with tempfile.TemporaryDirectory(prefix='pplus-geometry-perf-') as td:
    cpp = Path(td)/'perf.cpp'
    cpp.write_text(code, encoding='utf-8')
    subprocess.run(['cl','/nologo','/O2','/fp:precise','/EHsc','/std:c++latest','/I'+str(inc),str(cpp)],cwd=td,check=True)
    subprocess.run([str(cpp.with_suffix('.exe'))],cwd=td,timeout=15,check=True)
print('PASS: 12000 equivalent AABBs, contact order, fitting, per-actor equipment signature and rebind timing')
