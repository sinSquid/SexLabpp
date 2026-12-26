"""Compile extracted production code with engine stand-ins. Run under a VS developer shell or set CXX."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding='utf-8-sig')


def between(text, start, end):
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


def function(text, start):
    first = text.index(start)
    depth = 1
    pos = text.index('{', first) + 1
    while depth:
        depth += (text[pos] == '{') - (text[pos] == '}')
        pos += 1
    return text[first:pos]


furniture = read('src/Registry/Define/Furniture.cpp')
registry = read('src/Papyrus/SexLabRegistry.cpp')
code = r'''
#include <algorithm>
#include <bit>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <format>
#include <limits>
#include <map>
#include <mutex>
#include <numbers>
#include <optional>
#include <ranges>
#include <shared_mutex>
#include <memory>
#include <stack>
#include <span>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <cstring>
#ifndef _WIN32
#include <strings.h>
#endif
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>
using namespace std;
namespace nearest_furniture {
struct Coordinate {
    float x;
    Coordinate ApplyReturn(Coordinate reference) const {return {x+reference.x};}
    float GetDistance(Coordinate center) const {return std::abs(center.x-x);}
};
struct FurnitureType {int value; auto operator<=>(const FurnitureType&) const=default;};
struct FurnitureOffset {FurnitureType type; Coordinate offset;};
''' + function(furniture,'std::vector<FurnitureOffset> SelectClosestPerType(') + r'''
void test() {
    const vector<FurnitureOffset> clear{{{1},{9}},{{2},{2}},{{1},{1}},{{1},{-1}}};
    auto nearest=SelectClosestPerType(clear,{100},{100});
    assert(nearest.size()==2 && nearest[0].offset.x==1 && nearest[1].offset.x==2);
    nearest=SelectClosestPerType(clear,{100},{107});
    assert(nearest.size()==2 && nearest[0].offset.x==9 && nearest[1].offset.x==2);
    assert(SelectClosestPerType({},{100},{100}).empty());
}
}
namespace stage_order {
namespace RE {using BSFixedString=string;}
struct Stage {
    string id;
    vector<Stage*> edges;
    int visits = 0;
    const string& GetId() const {return id;}
    auto GetOutgoingEdges() {++visits;return edges;}
    template <typename Fn> bool ForEachOutgoingEdge(Fn&& fn) {
        ++visits;
        for (auto* edge : edges)
            if (fn(edge)) return true;
        return false;
    }
};
struct Scene {
    weak_ptr<Stage> start;
    vector<Stage*> stageOrder;
    size_t GetNumStages() const;
    vector<const Stage*> GetAllStages() const;
    void build() {
        const vector<int> legacyToStage(5);
''' + between(read('src/Registry/Animation/Scene.cpp'), '        stageOrder.reserve(', '    }\n\n    bool Scene::HasAssignment') + r'''
    }
''' + between(read('src/Registry/Animation/Scene.h'), '        template <typename Self>', '        _NODISCARD std::vector<const Stage*> GetEndingStages').replace('_NODISCARD ', '') + between(read('src/Registry/Animation/Scene.h'), '        template <typename Self, typename Fn>', '        bool HasAssignment(') + r'''
};
''' + function(read('src/Registry/Animation/Scene.cpp'), 'size_t Scene::GetNumStages(') + function(read('src/Registry/Animation/Scene.cpp'), 'std::vector<const Stage*> Scene::GetAllStages(') + r'''
void test() {
    auto a=make_shared<Stage>(Stage{"A"});
    Stage b{"B"}, c{"C"}, d{"D"}, unreachable{"E"};
    a->edges={&b,&c};
    b.edges={&d}; c.edges={&d}; d.edges={a.get()};
    Scene scene{a};
    scene.build();
    const auto& view=scene;
    assert((view.GetAllStages()==vector<const Stage*>{a.get(),&c,&d,&b}));
    for(int n=0;n<1000;++n) {
        assert(view.GetNumStages()==4 && view.GetStageById("")==a.get());
        assert(view.GetStageById("B")==&b && !view.GetStageById("E"));
    }
    assert(a->visits==1 && b.visits==1 && c.visits==1 && d.visits==1 && unreachable.visits==0);
}
}
namespace graph_test {
struct ActorFragment { static constexpr size_t MAX_ACTOR_COUNT=5; };
void checkCounts(uint64_t info_count, uint64_t position_count) {
    string id="scene";
    const auto a_expectedPositions=info_count;
''' + between(read('src/Registry/Animation/Legacy/Animation.cpp'), '        if (info_count ==', '        positions.reserve(info_count);') + between(read('src/Registry/Animation/Legacy/Animation.cpp'), '        if (position_count !=', '        positions.reserve(position_count);') + r'''
}
#ifndef _WIN32
#define _stricmp strcasecmp
#endif
struct Stage { string id; Stage(char c):id(1,c){} };
namespace Decode {
constexpr int ID_SIZE=1;
void Read(istream& in, uint64_t& value){ in.read(reinterpret_cast<char*>(&value),sizeof value); }
}
void load(const string& records, const vector<Stage>& stages) {
    // Each input vertex record has a one-character ID and a list of outgoing edges.
    ostringstream out; auto number=[&](uint64_t n){out.write(reinterpret_cast<const char*>(&n),sizeof n);};
    number(count(records.begin(),records.end(),';'));
    istringstream source(records); string record;
    while(getline(source,record,';')) {
        out.put(record.at(0)); number(record.size()-1); out<<record.substr(1);
    }
    istringstream a_stream(out.str()); uint64_t stage_count=stages.size(); string id="scene";
    map<const Stage*,vector<const Stage*>> graph;
''' + between(read('src/Registry/Animation/Legacy/Animation.cpp'),'        const auto compareIds','        for (size_t i = 0; i < stage_count;') + r'''
    for (const auto& entry : stages) {
        const auto* stage = &entry;
''' + between(read('src/Registry/Animation/Legacy/Animation.cpp'),"            if (stage->id.front()", '            tags.AddTag(stage->tags)').replace('stage.get()', 'stage') + r'''
    }
''' + between(read('src/Registry/Animation/Legacy/Animation.cpp'),'        uint64_t graph_vertices;', '        // --- Misc') + r'''
    assert(graph.size()==stage_count);
}
void test() {
    checkCounts(1,1);
    checkCounts(5,5);
    for (auto [scene,stage] : {pair{0,0},pair{6,6},pair{2,1},pair{1,2}}) {
        bool rejected=false;
        try { checkCounts(scene,stage); } catch(const runtime_error&) { rejected=true; }
        assert(rejected);
    }
    load("ab;B;",{{'A'},{'B'}});
    load("A;",{{'A'}}); load("AB;BA;",{{'A'},{'B'}});
    load("ABC;BD;CD;D;",{{'A'},{'B'},{'C'},{'D'}});
    for(const auto& invalid:{"AB;A;","AC;B;","A;"}) {
        bool rejected=false; try {load(invalid,{{'A'},{'B'}});} catch(const runtime_error&) {rejected=true;}
        assert(rejected);
    }
    bool rejected=false; try {load("A;A;",{{'A'},{'A'}});} catch(const runtime_error&) {rejected=true;}
    assert(rejected);
} }
namespace ranking {
namespace RE {
using FormID=unsigned; struct Actor{FormID id;};
struct TESForm { template<typename T> static T* LookupByID(FormID id) {
    static T objects[]={{0},{1},{2},{3},{4}};
    return id>0 && id<5 ? &objects[id] : nullptr;
} };
}
struct Encounter { RE::Actor owner,partner; int count; auto GetPartner(RE::Actor* a)const {
    return a->id==owner.id ? &partner : nullptr;
} int GetTimesMet()const{return count;} };
struct StatisticsData { mutable shared_mutex _m; vector<Encounter> _encounters;
    RE::Actor* GetMostFrequentEncounterPartner(RE::Actor*)const;
    vector<RE::Actor*> GetTopEncounterPartners(RE::Actor*,int32_t)const;
};
''' + function(read('src/Registry/Stats.cpp'),'RE::Actor* StatisticsData::GetMostFrequentEncounterPartner(') + function(read('src/Registry/Stats.cpp'),'std::vector<RE::Actor*> StatisticsData::GetTopEncounterPartners(') + r'''
void test() {
    StatisticsData db; RE::Actor owner{4};
    db._encounters={{{4},{1},3},{{4},{2},8},{{4},{3},8},{{4},{1},99},{{4},{9},90},{{2},{4},99}};
    for (int limit: {-1,0,1,2,3,4,100}) {
        vector<unsigned> reference{3,2,1,1}, actual;
        reference.resize(clamp(limit,0,4));
        for(auto* actor:db.GetTopEncounterPartners(&owner,limit)) actual.push_back(actor->id);
        assert(actual==reference);
    }
    assert(db.GetTopEncounterPartners(nullptr,10).empty());
    // The single-result compatibility API keeps the first tie and first count for a duplicate.
    assert(db.GetMostFrequentEncounterPartner(&owner)->id==2);
    assert(!db.GetMostFrequentEncounterPartner(nullptr));
    db._encounters={{{4},{9},90},{{4},{1},0},{{4},{1},99},{{4},{2},0}};
    assert(!db.GetMostFrequentEncounterPartner(&owner));
    db._encounters.clear(); assert(!db.GetMostFrequentEncounterPartner(&owner));
} }
namespace offsets {
struct VM{int errors=0;void TraceStack(const char*,int){++errors;}};
namespace RE{using BSFixedString=string;}
#define STATICARGS VM* a_vm,int a_stackID
struct Coords {vector<float> values{0,0,0,0};auto AsVector()const{return values;}};
struct Transform {Coords coords;const auto& GetOffset()const{return coords;} const auto& GetRawOffset()const{return coords;}};
thread_local bool insideLock=false;
struct EnabledFlag {
    bool value=true;
    operator bool()const{assert(insideLock);return value;}
    EnabledFlag& operator=(bool v){assert(insideLock);value=v;return *this;}
};
struct Scene{
    Transform furnitureOffset;EnabledFlag enabled;
    const Transform& GetFurnitureOffset() const {return furnitureOffset;}
    bool IsEnabled() const {return enabled;}
    void SetEnabled(bool value) {enabled=value;}
};
namespace Registry {
struct Library {Scene scene; shared_mutex m; static Library* GetSingleton(){static Library l;return &l;}
template<typename F>bool ReadScene(const string& id,F cb){
    shared_lock guard{m};if(id!="scene")return false;
    insideLock=true;cb(&scene);insideLock=false;return true;
}
template<typename F>optional<bool> EditSceneIfChanged(const string& id,F cb){
    unique_lock guard{m};if(id!="scene")return nullopt;
    insideLock=true;bool changed=cb(&scene);insideLock=false;return changed;
}};
}
''' + function(registry,'bool IsSceneEnabled(') + function(registry,'void SetSceneEnabled(') + function(registry,'std::vector<float> GetSceneOffset(') + function(registry,'std::vector<float> GetSceneOffsetRaw(') + r'''
void test() {
    auto* l=Registry::Library::GetSingleton(); VM vm;
    assert(GetSceneOffset(&vm,0,"missing")==vector<float>(4,0) && vm.errors==1);
    assert(!IsSceneEnabled(&vm,0,"missing") && vm.errors==2);
    SetSceneEnabled(&vm,0,"missing",true);assert(vm.errors==3);
    assert(IsSceneEnabled(&vm,0,"scene"));
    thread toggle([&]{
        for(int i=0;i<1000;++i) SetSceneEnabled(&vm,0,"scene",i%2==0);
    });
    for(int i=0;i<1000;++i) (void)IsSceneEnabled(&vm,0,"scene");
    toggle.join();
    assert(!IsSceneEnabled(&vm,0,"scene") && vm.errors==3);
    thread writer([&]{for(int i=0;i<10000;++i) {
        unique_lock lock{l->m};for(auto& v:l->scene.furnitureOffset.coords.values) v=float(i);
    }});
    for(int i=0;i<10000;++i) {
        auto values=i%2 ? GetSceneOffset(&vm,0,"scene") : GetSceneOffsetRaw(&vm,0,"scene");
        assert(values==vector<float>(4,values.front()));
    }
    writer.join();
} }
#undef STATICARGS
namespace queries {
namespace RE {struct StaticFunctionTag{};struct Actor{};using BSFixedString=string;}
struct VM {int errors=0;void TraceStack(const char*,int){++errors;}};
#define STATICARGS VM* a_vm,int a_stackID,RE::StaticFunctionTag*
namespace logger {void info(auto&&...){} void warn(auto&&...){}}
namespace Registry {
struct ActorFragment {static int MakeFragmentList(const auto&,const auto&){return 1;}};
struct TagDetails {string tag;};
thread_local bool reading=false;
struct Scene {
    string name,id; vector<string> tags{"tag"}; bool HasCreatures()const{return false;}
    const string& GetName() const {return name;}
    const string& GetId() const {return id;}
    bool IsCompatibleTags(const TagDetails& d)const {
        assert(reading);
        return d.tag.empty() || find(tags.begin(),tags.end(),d.tag)!=tags.end();
    }
    bool HasAssignment(int)const {assert(!reading);return true;}
};
namespace Animation {
using Scene = ::queries::Registry::Scene;
struct AnimPack {
    struct Entry { Scene* ptr; Scene* get() const {return ptr;} Scene* operator->() const {return ptr;} };
    vector<Entry> scenes;
    string GetName() const {return "pack";}
    const auto& GetScenes() const {return scenes;}
};
}
struct Library {
    static Library* GetSingleton(){static Library lib;return &lib;}
    shared_mutex m; vector<Scene> scenes{{"Z","z"},{"A","a"}};
    void ForEachPackage(auto cb){
        shared_lock lock{m};
        Animation::AnimPack p{{{&scenes[0]},{&scenes[1]}}};
        reading=true;cb(&p);reading=false;
    }
    void ForEachScene(auto cb){shared_lock lock{m};reading=true;for(auto& s:scenes)if(cb(&s))break;reading=false;}
    bool ReadScene(const string& id,auto cb){shared_lock lock{m};
        for(auto& s:scenes)if(s.id==id){reading=true;cb(&s);reading=false;return true;}return false;}
};
}
''' + function(registry, 'std::vector<RE::BSFixedString> ValidateScenesA(') + function(
    read('src/Papyrus/sslObject/sslAnimationSlots.cpp'),'std::vector<RE::BSFixedString> CreateProxyArray(') + r'''
void test() {
    assert(CreateProxyArray(nullptr,-1,0,"","").empty());
    assert((CreateProxyArray(nullptr,1,0,"","")==vector<string>{"z"}));
    for(auto cap:{0,numeric_limits<int>::max()})
        assert((CreateProxyArray(nullptr,cap,0,"","")==vector<string>{"a","z"}));
    VM vm; RE::Actor actor;
    assert((ValidateScenesA(&vm,0,nullptr,{"a","bad","z"},{&actor},"tag",{})==vector<string>{"a"}));
    assert(vm.errors==1);
    auto* lib=Registry::Library::GetSingleton();
    thread writer([&]{for(int i=0;i<2000;++i){
        unique_lock guard{lib->m};lib->scenes.front().tags = i%2 ? vector<string>{"tag"} : vector<string>{};
    }});
    for(int i=0;i<2000;++i){
        auto ids=ValidateScenesA(&vm,0,nullptr,{"z","a"},{&actor},"tag",{});
        assert((ids==vector<string>{"z","a"} || ids==vector<string>{"a"}));
    }
    writer.join();
} }
namespace annotations {
namespace RE {struct StaticFunctionTag{}; using BSFixedString=string;}
struct VM{void TraceStack(const char*,int){}};
struct TagData {
    vector<string> _annotations;
    struct Bits { void set(int){} void reset(int){} } _annoBasetags;
    const auto& GetAnnotations()const{return _annotations;}
    bool HasTag(const string& tag)const{return tag=="Stock" || HasAnnotation(tag);}
    bool HasAnnotation(const string&) const;
    bool AddAnnotation(string);
    bool RemoveAnnotation(const string&);
};
const map<string,int> TagTable{{"Stock",1}};
''' + ''.join(function(read('src/Registry/Define/Tags.cpp'), signature) for signature in (
    'bool TagData::HasAnnotation(', 'bool TagData::AddAnnotation(', 'bool TagData::RemoveAnnotation(')) + r'''
namespace Registry {
struct Scene{TagData tags; TagData& GetTags(){return tags;}};
struct Library{
    mutex m; Scene scene;
    static Library* GetSingleton(){static Library lib;return &lib;}
    unsigned dirty=0;
    optional<bool> EditSceneIfChanged(const string& id,auto edit){
        lock_guard guard{m}; if(id!="scene")return nullopt;
        const bool changed=edit(&scene);dirty+=changed;return changed;
    }
};
}
''' + function(registry, 'bool TrySetSceneAnnotation(') + r'''
void test(){
    VM vm;
    auto change=[&](string id,string tag,bool add){
        return TrySetSceneAnnotation(&vm,0,nullptr,id,tag,add);
    };
    for(bool add:{false,true}){
        assert(!change("scene","",add));
        assert(!change("missing","custom",add));
        assert(!change("scene","Stock",add));
    }
    assert(!change("scene","missing",false));
    assert(Registry::Library::GetSingleton()->dirty==0);
    auto& tags=Registry::Library::GetSingleton()->scene.tags;
    // Scene YAML restores the annotation vector as supplied, including duplicates.
    tags._annotations={"custom","Stock","custom"};
    assert(change("scene","custom",false));
    assert(!tags.HasAnnotation("custom") && !change("scene","custom",false));
    assert(tags.HasAnnotation("Stock") && !change("scene","Stock",true));
    assert(change("scene","Stock",false));
    assert(tags.HasTag("Stock") && !tags.HasAnnotation("Stock"));

    for(bool add:{true,false}){
        bool first=false, second=false;
        thread other([&]{first=change("scene","custom",add);});
        second=change("scene","custom",add);
        other.join();
        assert(first!=second);
    }
    assert(Registry::Library::GetSingleton()->scene.tags._annotations.empty());
    assert(Registry::Library::GetSingleton()->dirty==4);
} }
namespace hud_sample {
namespace RE {struct Actor { int id; };}
namespace Thread {
struct Instance {
    struct Position {
        struct Data{RE::Actor* actor; auto GetActor() const{return actor;}} data{};
        uint32_t sampledInteractionMask{};
        uint64_t sampledInteractionLayout{}, publishedHudLayout{};
        optional<int32_t> hudSampleSequence;
        float hudEnjoyment{};
        optional<uint32_t> hudInteractionMask;
    } pos;
    uint64_t interactionLayout=1; int revision=1, reads=0, writes=0;
    vector<bool> flags{true,false};
    static auto GetInstance(Instance* instance){return instance;}
    int GetSetupRevision()const{return revision;}
    uint64_t GetInteractionLayout()const{return interactionLayout;}
    auto GetPosition(RE::Actor* actor){return actor==pos.data.actor ? &pos : nullptr;}
    uint32_t GetCurrentHudMask(Position&,bool = false);
    void EnjBarsUpdateSlider(RE::Actor*,float value,string,uint32_t mask){
        ++writes;pos.hudEnjoyment=value;pos.hudInteractionMask=mask;pos.publishedHudLayout=interactionLayout;
    }
};
namespace Interaction {
constexpr int kInterTypeCount=2;
auto GetInteractionFlagsImpl(Instance* i,RE::Actor*,nullptr_t){++i->reads;return i->flags;}
uint32_t InteractionMask(const vector<bool>& flags){return (flags[0]?1u:0u)|(flags[1]?2u:0u);}
}
''' + function(read('src/Thread/Thread.cpp'),'uint32_t Instance::GetCurrentHudMask(') + r'''
}
struct Alias {Thread::Instance* owningQuest; RE::Actor* actor;auto GetActorReference(){return actor;}};
#define ALIASARGS Alias* a_alias
#define QUESTARGS Thread::Instance* a_qst
struct Access {
    Thread::Instance* instance;
    auto get() const {return instance;}
    auto operator->() const {return instance;}
    explicit operator bool() const {return instance!=nullptr;}
};
#define GET_INSTANCE(ret) Access instance{a_qst}; if (!instance) return ret
''' + function(read('src/Papyrus/sslThreadModel.cpp'),'std::vector<bool> SampleActorInteractions(') + function(
    read('src/Papyrus/sslThreadModel.cpp'),'void EnjBarsUpdateValue(') + r'''
#undef GET_INSTANCE
#undef QUESTARGS
#undef ALIASARGS
void test(){
    RE::Actor actor{1},replacement{2};
    Thread::Instance instance; instance.pos.data.actor=&actor;
    Alias alias{&instance,&actor};
    auto sample=[&](int n){return SampleActorInteractions(&instance,&actor,true,instance.revision,n);};
    auto publish=[&](int revision,int n,bool refresh=false){EnjBarsUpdateValue(&alias,75.f,&actor,revision,n,refresh);};
    sample(11);publish(1,11);
    assert(instance.reads==1 && instance.writes==1 && instance.pos.hudInteractionMask==1);
    sample(12);++instance.interactionLayout;instance.flags={false,true};publish(1,12);
    assert(instance.reads==3 && instance.writes==2 && instance.pos.hudInteractionMask==2);
    sample(13);sample(14);publish(1,13);
    assert(instance.writes==2 && instance.pos.hudSampleSequence==14);
    alias.actor=&replacement;publish(1,14);assert(instance.pos.hudSampleSequence==14);
    alias.actor=&actor;instance.revision=2;sample(14);publish(1,14);
    assert(instance.pos.hudSampleSequence==14);publish(2,14);assert(!instance.pos.hudSampleSequence);
    // A completed effect can yield until a later collision frame in the same stage.
    sample(15);const auto reads=instance.reads;instance.flags={true,false};publish(2,15,true);
    assert(instance.reads==reads+1 && instance.pos.hudInteractionMask==1);
    publish(2,15,true);assert(instance.reads==reads+1);  // late duplicate does not resample

}
}
namespace voices {
namespace RE {struct StaticFunctionTag{};using BSFixedString=string;}
namespace Registry {using FixedStringCompare=less<string>;}
''' + function(read('src/Papyrus/sslObject/sslVoiceSlots.cpp'),'std::vector<RE::BSFixedString> OrderVoiceSlots(') + r'''
void test(){
    assert((OrderVoiceSlots(nullptr,{"Zulu","old","Zulu",""},{"","Alpha","Zulu","Alpha"})==vector<string>{"Zulu","Alpha"}));
    assert(OrderVoiceSlots(nullptr,{"Zulu"},{""}).empty());
}}
namespace permutations {
namespace RE {struct Actor {}; }
namespace Registry {struct ActorFragment {static constexpr int MAX_ACTOR_COUNT=5;};}
struct Instance {
    struct Position { RE::Actor* actor; unsigned availableSlots=0; };
    vector<Position> positions;
    vector<vector<RE::Actor*>> assignments;
    decltype(assignments)::iterator activeAssignment;
    int activeStage=0, advances=0;
    void AdvanceScene(int) { ++advances; }
    Position* GetPosition(RE::Actor* actor) {
        assert(actor);
        for(auto& position:positions) if(position.actor==actor) return &position;
        return nullptr;
    }
    int32_t GetUniquePermutations(RE::Actor*);
    int32_t GetCurrentPermutation(RE::Actor*);
    bool SetNextPermutation(RE::Actor*);
    void refresh() {
''' + between(read('src/Thread/Thread.cpp'), '        static_assert(Registry::ActorFragment::MAX_ACTOR_COUNT', '        baseCoordinates = center.GetBaseCoordinates();') + r'''
        activeAssignment=assignments.begin();
    }
};
''' + ''.join(function(read('src/Thread/Thread.cpp'), signature) for signature in (
    'int32_t Instance::GetUniquePermutations(', 'int32_t Instance::GetCurrentPermutation(', 'bool Instance::SetNextPermutation(')) + r'''
void test(){
    RE::Actor a,b,c,other;
    Instance t;
    t.positions={{&a},{&b},{&c}};
    t.assignments={{&a,&b,&c},{&c,&b,&a},{&b,&c,&a}};
    t.refresh();
    assert(!t.SetNextPermutation(&a));
    t.activeStage=1;
    assert(!t.SetNextPermutation(nullptr) && !t.SetNextPermutation(&other));
    assert(t.GetUniquePermutations(&a)==2 && t.GetCurrentPermutation(&a)==1);
    assert(t.SetNextPermutation(&a) && t.GetCurrentPermutation(&a)==2);
    assert(t.activeAssignment==t.assignments.begin()+1);
    assert(t.SetNextPermutation(&a) && t.GetCurrentPermutation(&a)==1);
    t.assignments={{&c,&a,&b}};
    t.refresh();
    assert(t.GetUniquePermutations(&a)==1 && !t.SetNextPermutation(&a));
    assert(t.advances==2);
}
}
namespace guards {
void checkVersion5(uint64_t sceneCount) {
''' + between(read('src/Registry/Animation/AnimPack.cpp'),'            if (sceneCount != 0)','\n        }') + r'''
}
struct Stage {size_t count;size_t GetNumOutgoingEdges()const{return count;}};
bool open(Stage* stage, int a_quest, int& _linkedThread, vector<int>& _choices){
    auto Close=[&](){_linkedThread=0;};
''' + between(read('src/Thread/Interface/StageSelectMenu.cpp'),'        const auto count = stage->GetNumOutgoingEdges()', '        int choiceIdx') + r'''
    return true;
}
void test(){
    checkVersion5(0);
    for(uint64_t count:{uint64_t{1},numeric_limits<uint64_t>::max()}){
        bool caught=false;
        try {checkVersion5(count);} catch(const runtime_error&){caught=true;}
        assert(caught);
    }
    int owner=1; vector<int> choices{1,2};
    for(Stage stage: {Stage{0},Stage{1}}){
        assert(!open(&stage,2,owner,choices));
        assert(owner==1 && choices.size()==2);
    }
    Stage valid{3};
    assert(open(&valid,2,owner,choices) && choices.empty() && owner==0);
}
}
namespace editor_focus {
struct Panel {
    struct Row {string annotations;vector<char> annotBuf;};
    vector<Row> _entries;
    int _hoveredIndex=0, writes=0;
    bool _editingAnnotation=true;
    void OnAnnotationSave(Row& row){assert(&row==&_entries.front());++writes;}
    void FinishAnnotationEdit();
    void skipCard(){
        int hoveredRowIndex=-1;
''' + between(read('src/Thread/Interface/Elements/SceneSelectPanel.cpp'),'            _infoCardY = ImGuiMCP::GetMousePos()', '        if (_hoveredIndex >= 0').split('}',1)[1] + r'''
''' + between(read('src/Thread/Interface/Elements/SceneSelectPanel.cpp'),'                ImGuiMCP::PopID();\n            } else {', '            }\n            ImGuiMCP::End();').split('else {',1)[1] + r'''
    }
};
''' + function(read('src/Thread/Interface/Elements/SceneSelectPanel.cpp'),'void SceneSelectPanel::FinishAnnotationEdit(').replace('SceneSelectPanel::','Panel::') + r'''
void test_flush(){
    Panel p;
    p._entries.push_back({"old",{'n','e','w',0}});
    p.skipCard();assert(p.writes==1);p.FinishAnnotationEdit();
    assert(p.writes==1);
    p._editingAnnotation=true;p._entries[0].annotations="new";
    p.FinishAnnotationEdit();assert(p.writes==1);
    p._editingAnnotation=true;p._entries.clear();
    p.FinishAnnotationEdit();assert(p.writes==1);
}
namespace ImGuiMCP {
bool active, lost;
bool IsItemActive(){return active;}
bool IsItemDeactivatedAfterEdit(){return lost;}
}
void test(){
    for(int action=0;action<3;++action){
        bool _editingAnnotation=true,keepInfoCardOpen=false;
        int _hoveredIndex=0, hoveredRowIndex=1, saved=-1;
''' + between(read('src/Thread/Interface/Elements/SceneSelectPanel.cpp'),'        if (!_editingAnnotation && hoveredRowIndex', '            _infoCardY =') + r'''
        }
        int e=_hoveredIndex;
        assert(e==0);
        bool submitted=action==0;
        ImGuiMCP::lost=action==1;
        ImGuiMCP::active=action==2;
        auto OnAnnotationSave=[&](int row){saved=row;};
''' + between(read('src/Thread/Interface/Elements/SceneSelectPanel.cpp'),'                _editingAnnotation = ImGuiMCP::IsItemActive()', '                ImGuiMCP::PopID()') + r'''
        assert(saved==(action==2 ? -1 : 0));
        assert(keepInfoCardOpen==(action==2));
    }
}
}
namespace ui_batch {
namespace Animation {struct Scene{};}
struct Counter {
    int reads=0,depth=0;
    void lock_shared(){++reads;++depth;}
    void unlock_shared(){--depth;}
};
struct Library {
    mutable Counter _mScenes;
    unordered_map<const Animation::Scene*, const int*> scenePackages;
''' + function(read('src/Registry/Library.h'),'template <typename Visitor>\n        void ReadSceneBatch(') + r'''
};
struct Callback {void* UserData;int BufSize;char* Buf;};
struct Entry {string annotations;vector<char> annotBuf;};
void test(){
    Library lib;
    Animation::Scene a,b;
    int pack=1;lib.scenePackages[&a]=&pack;
    vector<const Animation::Scene*> scenes(65,&a);scenes[32]=&b;
    size_t i=0;
    lib.ReadSceneBatch(scenes,[&](auto* sc,auto* pkg){
        assert(lib._mScenes.depth==1 && sc==scenes[i++] && pkg==(sc==&a ? &pack : nullptr));
    });
    assert(i==65 && lib._mScenes.reads==3 && !lib._mScenes.depth);
    Entry e{string(254,'a')+"\xe4\xb8\xad"};
''' + between(read('src/Thread/Interface/Elements/SceneSelectPanel.cpp'),'                if (e.annotBuf.empty())','                const ImGuiMCP::ImVec2 annotSz').replace('ImGuiMCP::ImGuiInputTextCallbackData','Callback') + r'''
    assert(e.annotations==e.annotBuf.data());
    Callback data{&e.annotBuf,1024,e.annotBuf.data()};
    resize(&data);
    assert(data.Buf==e.annotBuf.data() && e.annotations==data.Buf && e.annotBuf.size()==1024);
}
}
namespace perf {
struct Stage {
    vector<const Stage*> edges;
    mutable unsigned scans=0;
    size_t weight=0;
    const auto& GetTags() const {return *this;}
    size_t CountTags(int) const {return weight;}
    bool HasOutgoingEdges() const {return !edges.empty();}
    bool ForEachOutgoingEdge(auto fn) const {
        ++scans;
        for (auto e:edges) if(fn(e)) return true;
        return false;
    }
    vector<const Stage*> GetLongestPath() const;
};
''' + function(read('src/Registry/Animation/Stage.cpp'),'std::vector<const Stage*> Stage::GetLongestPath(') + r'''
namespace Registry {
using TagData=int;
struct Library {
    static Library* GetSingleton(){static Library l;return &l;}
    void ReadScene(const Stage* s,auto fn){fn(s);}
};
}
struct Random {
    static inline size_t ticket;
    template<class T> static T draw(T low,T high){assert(ticket>=low && ticket<=high);return ticket;}
};
struct Instance {const Stage* GetActiveScene(){return nullptr;}};
int pick(const Stage* stage) {
    int a_tags=0;
    Instance local;auto instance=&local;
''' + between(read('src/Papyrus/sslThreadModel.cpp'), '        if (!stage->HasOutgoingEdges())', '    bool CanSelectScene(') + r'''
void test(){
    Stage a,b,c,d;
    a.edges={&b,&c}; b.edges={&d}; c.edges={&d};
    assert((a.GetLongestPath()==vector<const Stage*>{&a,&b,&d}));
    assert(d.scans==1);
    d.edges={&a,&c};
    assert((a.GetLongestPath()==vector<const Stage*>{&a,&b,&d,&c}));
    b.weight=2;c.weight=4;
    for(Random::ticket=0;Random::ticket<8;++Random::ticket)
        assert(pick(&a)==(Random::ticket<3 ? 0 : 1));
    Stage empty;assert(pick(&empty)==0);
    vector<Stage> nodes(121);
    for(int i=0;i<120;i+=3){
        nodes[i].edges={&nodes[i+1],&nodes[i+2]};
        nodes[i+1].edges=nodes[i+2].edges={&nodes[i+3]};
    }
    assert(nodes[0].GetLongestPath().size()==81);
    for(auto& n:nodes) {assert(n.scans==1);n.scans=0;}
    // A self-loop at the last merge cannot extend a simple path.
    nodes.resize(25);
    nodes.back().edges={&nodes.back()};
    assert(nodes.front().GetLongestPath().size()==17);
    for(auto& n:nodes) assert(n.scans==1);
}
}
int main(){editor_focus::test_flush();editor_focus::test();guards::test();ui_batch::test();perf::test();permutations::test();stage_order::test();hud_sample::test();nearest_furniture::test();annotations::test();voices::test();graph_test::test();ranking::test();offsets::test();queries::test();}
'''

panel = read('src/Thread/Interface/Elements/SceneSelectPanel.cpp')
rebuild = function(panel, 'void SceneSelectPanel::RebuildEntries(')
close = function(panel, 'void SceneSelectPanel::Close(')
assert close.index('FinishAnnotationEdit();') < close.index('_filteredIndices.clear();')
assert '_entries.clear();' not in close
assert rebuild.index('FinishAnnotationEdit();') < rebuild.index('_entries.clear();')
assert rebuild.index('_hoveredIndex = -1') < rebuild.index('GetThreadInstance()')
editor = between(panel, 'ImGuiMCP::PushID(static_cast<const void*>(e.scene))', 'ImGuiMCP::PopID()')
assert 'InputTextMultiline' in editor
assert panel.index('OnAnnotationSave(e)') < panel.index('OnSceneSelected(a_hud, *selectedScene)')

thread = read('src/Thread/Thread.cpp')
for signature in ('void Instance::AdvanceScene(', 'bool Instance::SetActiveScene('):
    assert '++interactionLayout;' in function(thread, signature)

with tempfile.TemporaryDirectory(prefix='sexlab-scene-query-tests-') as temp:
    path = Path(temp)
    source = path/'queries.cpp'
    source.write_text(code, encoding='utf-8')
    compiler = os.environ.get('CXX') or ('cl' if shutil.which('cl') else 'g++')
    exe = path/('queries.exe' if os.name=='nt' else 'queries')
    if Path(compiler).stem.lower()=='cl':
        args = ['/nologo','/EHsc','/std:c++latest','/Fe:'+str(exe)]
    else:
        args = ['-std=c++23','-pthread','-o',str(exe)]
    subprocess.run([compiler,*args,str(source)],cwd=temp,check=True)
    subprocess.run([str(exe)],cwd=temp,check=True,timeout=15)
print('PASS: scene batches, annotation buffer, paths, weighted stages, nearest valid furniture per type, graph loading, partner ranking, concurrent offsets/tags, proxy limits')
