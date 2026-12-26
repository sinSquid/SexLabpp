"""Check production offset batching and off-screen graph edges with bounded engine stand-ins."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]


def function(source, signature):
    begin = source.index(signature)
    end = source.index('{', begin) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[begin:end]


panel = (root/'src/Thread/Interface/Elements/OffsetAdjustPanel.cpp').read_text(encoding='utf-8')
graph = (root/'src/Thread/Interface/StageSelectMenu.cpp').read_text(encoding='utf-8')
code = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <optional>
#include <vector>
#include <utility>
namespace ImGuiMCP { struct ImVec2 { float x,y; }; }
''' + function(graph, 'bool EdgeOutsideCanvas(') + r'''
namespace RE {
struct Actor {uint32_t id; int reads{}; auto GetFormID(){++reads;return id;}};
}
namespace Registry {
enum class CoordinateType{ X,Y,Z,R };
struct Coordinate {struct {float x{},y{},z{};} location; float rotation{};};
struct Library {
    static inline bool locked=false;
    static inline int reads=0;
    static Library* GetSingleton(){static Library lib;return &lib;}
    template<class S,class F>void ReadScene(S* s,F cb){
        assert(!locked);locked=true;++reads;cb(s);locked=false;
    }
};
struct Offset {Coordinate value;const auto& GetOffset()const{assert(Library::locked);return value;}};
struct Scene {Offset furnitureOffset; const auto& GetFurnitureOffset() const {return furnitureOffset;} };
struct Stage {
    struct Pos {Offset offset; const auto& GetOffset() const {return offset;} };
    std::vector<Pos> positions;
    const auto& GetPositions() const {return positions;}
};
namespace Animation {using Scene = ::Registry::Scene; using Stage = ::Registry::Stage;}
}
struct Instance {
    std::vector<RE::Actor*> actors;Registry::Scene scene;Registry::Stage stage;
    uint64_t ticket=1, layout=1;int actorLists=0;
    auto GetSetupTicket()const{return ticket;}
    auto GetInteractionLayout()const{return layout;}
    auto* GetActiveScene(){return &scene;}
    auto* GetActiveStage(){return &stage;}
    const auto& GetActors(){++actorLists;return actors;}
};
struct SceneHUD {Instance instance;auto* GetThreadInstance(){return &instance;}};
constexpr float kDegreesPerRadian=57.29578f;
struct OffsetAdjustPanel {
    struct Axis {bool hasBaseline{};float baseline{},value{};};
    struct TargetItem{
        bool isCenter{}, valid=true;uint32_t formId{};unsigned mappingRevision{};
        size_t positionIndex{};const Registry::Scene* sourceScene{};const Registry::Stage* sourceStage{};
        std::array<Axis,4> axes{};std::optional<size_t> draggingAxis;
    };
    struct Def{Registry::CoordinateType coordinate;};
    static constexpr std::array<Def,4> kAxisDefinitions{{{Registry::CoordinateType::X},{Registry::CoordinateType::Y},
                                                         {Registry::CoordinateType::Z},{Registry::CoordinateType::R}}};
    std::vector<TargetItem> _targets;
    std::optional<std::pair<uint64_t,uint64_t>> _actorMapping;
    void RefreshValues(TargetItem&,const Registry::Scene*,const Registry::Stage*,const std::vector<RE::Actor*>&,bool,bool);
    void RefreshStageOffsets(SceneHUD&);
};
''' + function(panel,'void OffsetAdjustPanel::RefreshValues(') + function(panel,'void OffsetAdjustPanel::RefreshStageOffsets(') + r'''
int main(){
    RE::Actor a{1},b{2};SceneHUD hud;auto& inst=hud.instance;
    inst.actors={&a,&b};inst.stage.positions.resize(2);
    inst.scene.furnitureOffset.value.location.x=7;inst.stage.positions[0].offset.value.location.x=13;
    inst.stage.positions[1].offset.value.location.x=21;inst.stage.positions[0].offset.value.rotation=1;
    OffsetAdjustPanel panel;panel._targets.resize(3);auto& t=panel._targets;
    t[0].isCenter=true;t[1].formId=b.id;t[2].formId=a.id;
    panel.RefreshStageOffsets(hud);
    assert(Registry::Library::reads==1 && inst.actorLists==1);
    assert(t[0].axes[0].value==7 && t[1].axes[0].value==21 && t[2].axes[0].value==13);
    assert(t[2].axes[3].value==kDegreesPerRadian);
    const auto reads=a.reads+b.reads;t[2].draggingAxis=0;t[2].axes[0].value=17;
    inst.stage.positions[0].offset.value.location.x=14;
    panel.RefreshStageOffsets(hud);
    assert(reads==a.reads+b.reads && Registry::Library::reads==2 && t[2].axes[0].value==17);
    std::swap(inst.actors[0],inst.actors[1]);++inst.layout;
    panel.RefreshStageOffsets(hud);
    assert(!t[2].draggingAxis && t[2].axes[0].baseline==21 && t[1].axes[0].baseline==14);
    inst.actors={&a};++inst.ticket;panel.RefreshStageOffsets(hud);
    assert(!t[1].valid && t[2].valid && t[2].positionIndex==0);
    // The same actor, scene, stage and slot may be reused by a new setup.
    t[2].draggingAxis=0;t[2].axes[0].value=19;inst.stage.positions[0].offset.value.location.x=24;
    ++inst.ticket;panel.RefreshStageOffsets(hud);
    assert(!t[2].draggingAxis && t[2].axes[0].baseline==24 && t[2].axes[0].value==24);
    using V=ImGuiMCP::ImVec2;
    const V low{0,0},high{100,80};
    assert(EdgeOutsideCanvas({-40,2},{-30,45},low,high,20));
    assert(EdgeOutsideCanvas({15,110},{30,112},low,high,20));
    assert(!EdgeOutsideCanvas({-50,10},{110,70},low,high,20));
    assert(!EdgeOutsideCanvas({-20,15},{-20,65},low,high,20));
    assert(!EdgeOutsideCanvas({115,15},{116,65},low,high,20));
}
'''
with tempfile.TemporaryDirectory(prefix='pplus-panel-frame-') as folder:
    p = Path(folder)/'panel.cpp'
    exe = p.with_suffix('.exe' if os.name == 'nt' else '.test')
    compiler = os.environ.get('CXX') or ('cl' if shutil.which('cl') else 'g++')
    flags = (['/nologo','/EHsc','/std:c++latest','/Fe:'+str(exe)] if Path(compiler).stem.lower() in ('cl','clang-cl')
             else ['-std=c++23','-o',str(exe)])
    p.write_text(code,encoding='utf-8')
    subprocess.run([compiler,*flags,str(p)],cwd=folder,check=True)
    subprocess.run([str(exe)],cwd=folder,check=True,timeout=15)
print('PASS: one scene lock per refresh, drag baselines, remapping, graph margin and crossing edges')
