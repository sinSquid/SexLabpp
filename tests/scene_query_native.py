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
#include <cassert>
#include <cmath>
#include <cstdint>
#include <format>
#include <limits>
#include <map>
#include <mutex>
#include <numbers>
#include <shared_mutex>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <cstring>
#ifndef _WIN32
#include <strings.h>
#endif
#include <unordered_map>
#include <utility>
#include <vector>
using namespace std;
namespace grid {
struct Settings { static inline float fFurnitureSquare, fFurnitureSquareStepSize; };
namespace glm {
struct vec4 { float x,y,z=0,w=0; };
float distance(vec4 a,vec4 b) { return hypot(a.x-b.x,a.y-b.y); }
}
using Point=glm::vec4;
auto sample(float radiusArg, float stepArg, Point raycastStart, bool blocked=false) {
    Settings::fFurnitureSquare = radiusArg;
    Settings::fFurnitureSquareStepSize = stepArg;
''' + between(furniture,'        float radius =','        std::vector<FurnitureOffset> ret') + r'''
    vector<pair<float,float>> points;
    const auto raycastTarget=raycastStart;
    vector<int> ret;
    const int it=1;
    const auto castRay=[&](Point p,Point){points.emplace_back(p.x,p.y);return !blocked;};
''' + between(furniture,'            bool sampled =','Next_Iteration:;') + r'''
Next_Iteration:;
    assert(!points.empty() && ret.empty()==blocked);
    return points;
}
void test() {
    Point center{517.5f,-970.25f};
    vector<pair<float,float>> old;
    for(float x=center.x-32;x<=center.x+32;x+=8)
        for(float y=center.y-32;y<=center.y+32;y+=8)
            if(hypot(x-center.x,y-center.y)<=32) old.emplace_back(x,y);
    assert(sample(32,8,center)==old && old.size()==49);
    for(float bad:{0.f,-8.f,1.e-20f,numeric_limits<float>::quiet_NaN(),numeric_limits<float>::infinity()})
        assert(sample(32,bad,center)==old);
    for(float step:{64.f,80.f})
        for(bool blocked:{false,true})
            assert((sample(32,step,center,blocked)==vector<pair<float,float>>{{center.x,center.y}}));
    assert(sample(-1,8,center)==old);
    assert(sample(0,8,center).size()==1);
    assert(sample(32,8,{1.e12f,1.e12f}).size()<=81);
''' + between(furniture,'        const auto tilt =','        if (tilt(') + r'''
    assert(tilt(-.4f)==tilt(.4f));
    assert(abs(tilt(2*std::numbers::pi_v<float>-.4f)-.4f)<1.e-5f);
} }
namespace graph_test {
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
''' + between(read('src/Registry/Define/Animation.cpp'),'        const auto compareIds','        for (size_t i = 0; i < stage_count;') + r'''
    for (const auto& entry : stages) {
        const auto* stage = &entry;
''' + between(read('src/Registry/Define/Animation.cpp'),"            if (stage->id.front()", '            tags.AddTag(stage->tags)').replace('stage.get()', 'stage') + r'''
    }
''' + between(read('src/Registry/Define/Animation.cpp'),'        uint64_t graph_vertices;', '        // --- Misc') + r'''
    assert(graph.size()==stage_count);
}
void test() {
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
    vector<RE::Actor*> GetTopEncounterPartners(RE::Actor*,int32_t)const;
};
''' + function(read('src/Registry/Stats.cpp'),'std::vector<RE::Actor*> StatisticsData::GetTopEncounterPartners(') + r'''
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
} }
namespace offsets {
struct VM{int errors=0;void TraceStack(const char*,int){++errors;}};
namespace RE{using BSFixedString=string;}
#define STATICARGS VM* a_vm,int a_stackID
struct Coords {vector<float> values{0,0,0,0};auto AsVector()const{return values;}};
struct Transform {Coords coords;const auto& GetOffset()const{return coords;} const auto& GetRawOffset()const{return coords;}};
struct Scene{Transform furnitureOffset;};
namespace Registry {
struct Library {Scene scene; shared_mutex m; static Library* GetSingleton(){static Library l;return &l;}
template<typename F>bool ReadScene(const string& id,F cb){shared_lock guard{m};if(id!="scene")return false;cb(&scene);return true;}};
}
''' + function(registry,'std::vector<float> GetSceneOffset(') + function(registry,'std::vector<float> GetSceneOffsetRaw(') + r'''
void test() {
    auto* l=Registry::Library::GetSingleton(); VM vm;
    assert(GetSceneOffset(&vm,0,"missing")==vector<float>(4,0) && vm.errors==1);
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
struct AnimPackage {string GetName()const{return "pack";}string GetHash()const{return "hash";}};
struct ActorFragment {static int MakeFragmentList(const auto&,const auto&){return 1;}};
struct TagDetails {string tag;};
thread_local bool reading=false;
struct Scene {
    string name,id; vector<string> tags{"tag"}; bool HasCreatures()const{return false;}
    string GetPackageHash()const{return "hash";}
    bool IsCompatibleTags(const TagDetails& d)const {
        assert(reading);
        return d.tag.empty() || find(tags.begin(),tags.end(),d.tag)!=tags.end();
    }
    vector<int> FindAssignments(int,bool)const {assert(!reading);return {1};}
};
struct Library {
    static Library* GetSingleton(){static Library lib;return &lib;}
    shared_mutex m; vector<Scene> scenes{{"Z","z"},{"A","a"}};
    void ForEachPackage(auto cb){AnimPackage p;cb(&p);}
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
    bool HasTag(const string& tag)const{return tag=="Stock";}
    bool HasAnnotation(const string&) const;
    void AddAnnotation(string);
    void RemoveAnnotation(const string&);
};
''' + ''.join(function(read('src/Registry/Define/Tags.cpp'), signature) for signature in (
    'bool TagData::HasAnnotation(', 'void TagData::AddAnnotation(', 'void TagData::RemoveAnnotation(')) + r'''
namespace Registry {
struct Scene{TagData tags;};
struct Library{
    mutex m; Scene scene;
    static Library* GetSingleton(){static Library lib;return &lib;}
    bool EditScene(const string& id,auto edit){
        lock_guard guard{m}; if(id!="scene")return false;
        edit(&scene);return true;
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
} }
namespace voices {
namespace RE {struct StaticFunctionTag{};using BSFixedString=string;}
namespace Registry {using FixedStringCompare=less<string>;}
''' + function(read('src/Papyrus/sslObject/sslVoiceSlots.cpp'),'std::vector<RE::BSFixedString> OrderVoiceSlots(') + r'''
void test(){
    assert((OrderVoiceSlots(nullptr,{"Zulu","old","Zulu",""},{"","Alpha","Zulu","Alpha"})==vector<string>{"Zulu","Alpha"}));
    assert(OrderVoiceSlots(nullptr,{"Zulu"},{""}).empty());
}}
int main(){annotations::test();voices::test();grid::test();graph_test::test();ranking::test();offsets::test();queries::test();}
'''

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
print('PASS: furniture samples and tilt, graph loading, partner ranking, concurrent offsets/tags, proxy limits')
