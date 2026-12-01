"""Compile production algorithms with minimal engine stand-ins (not game tests).

REGISTRY_TEST_BASELINE=HEAD runs the same cases against a prior Git snapshot.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('REGISTRY_TEST_BASELINE')


def read(path):
    if BASE:
        return subprocess.check_output(['git', 'show', f'{BASE}:{path}'], cwd=ROOT).decode('utf-8')
    return (ROOT / path).read_text(encoding='utf-8')


def function(source, signature):
    start = source.index(signature)
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


PREAMBLE = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <functional>
#include <format>
#include <memory>
#include <map>
#include <queue>
#include <set>
#include <shared_mutex>
#include <string>
#include <utility>
#include <vector>
using namespace std;
namespace RE {struct StaticFunctionTag{}; using BSFixedString=string;}
'''

animation = read('src/Registry/Define/Animation.cpp')
util = read('src/Papyrus/SexLabUtil.cpp')
library = read('src/Papyrus/sslLibrary/sslThreadLibrary.cpp')
registry = read('src/Papyrus/SexLabRegistry.cpp')
groups = {}
groups['paths'] = PREAMBLE + r'''
struct Stage{};
struct Scene {
 enum class NodeType{Root,Default,Sink};
 const Stage* root=nullptr;
 map<const Stage*,vector<const Stage*>> graph;
 NodeType GetStageNodeType(const Stage* p)const {return p==root?NodeType::Root:graph.at(p).empty()?NodeType::Sink:NodeType::Default;}
 vector<const Stage*> GetLongestPath(const Stage*)const;
 vector<const Stage*> GetShortestPath(const Stage*)const;
};
''' + function(animation, 'std::vector<const Stage*> Scene::GetLongestPath(') + function(animation, 'std::vector<const Stage*> Scene::GetShortestPath(') + r'''
int main(){
 Stage a,b,c,d,e,f;
 Scene s;s.root=&a;s.graph={{&a,{&b}},{&b,{}}};
 assert((s.GetShortestPath(&a)==vector<const Stage*>{&a,&b}));
 assert((s.GetShortestPath(&b)==vector<const Stage*>{&b}));
 s.graph[&a]={};assert((s.GetLongestPath(&a)==vector<const Stage*>{&a}));
 assert((s.GetShortestPath(&a)==vector<const Stage*>{&a}));
 s.graph={{&a,{&b,&c}},{&b,{&d}},{&c,{&e}},{&e,{&d}},{&d,{&f}},{&f,{}}};
 assert((s.GetLongestPath(&a)==vector<const Stage*>{&a,&c,&e,&d,&f}));
 assert((s.GetShortestPath(&a)==vector<const Stage*>{&a,&b,&d,&f}));
 s.graph={{&a,{&b}},{&b,{&a,&c}},{&c,{}}};
 assert((s.GetLongestPath(&a)==vector<const Stage*>{&a,&b,&c}));
 assert((s.GetShortestPath(&a)==vector<const Stage*>{&a,&b,&c}));
 s.graph[&b]={&a};assert(s.GetShortestPath(&a).empty());assert(s.GetLongestPath(&a).empty());
 // Forty diamonds have 2^40 routes but only121 vertices. DAG suffixes must be cached.
 array<Stage,121> nodes;Scene diamonds;diamonds.root=&nodes[0];
 for(size_t i=0;i<40;++i){const auto j=i*3;diamonds.graph[&nodes[j]]={&nodes[j+1],&nodes[j+2]};
  diamonds.graph[&nodes[j+1]]={&nodes[j+3]};diamonds.graph[&nodes[j+2]]={&nodes[j+3]};}
 diamonds.graph[&nodes[120]]={};assert(diamonds.GetLongestPath(&nodes[0]).size()==81);
}
'''
groups['extrema'] = PREAMBLE + '\n'.join(function(util, sig) for sig in (
    'int IntMinMaxIndex(', 'int IntMinMaxValue(', 'int FloatMinMaxIndex(', 'float FloatMinMaxValue(')) + r'''
int main(){
 assert(IntMinMaxIndex(nullptr,{4,1},false)==1);
 assert(FloatMinMaxIndex(nullptr,{-4.f,-1.f},true)==1);
 assert(IntMinMaxValue(nullptr,{4,1},false)==1);
 assert(FloatMinMaxValue(nullptr,{-4.f,-1.f},true)==-1);
 assert(IntMinMaxIndex(nullptr,{},true)==0);
 assert(IntMinMaxIndex(nullptr,{3,3},true)==0);
 assert(FloatMinMaxIndex(nullptr,{3,-4,0},false)==1);
}
'''

groups['partners'] = PREAMBLE + r'''
namespace RE { struct TESQuest{}; struct TESObjectREFR{}; struct Actor{int id;}; }
struct VM{void TraceStack(const char*,int){}};using StackID=int;
enum class LegacySex{None};
namespace Registry {
struct Position {set<int> ids;bool CanFillPosition(RE::Actor*a)const{return ids.contains(a->id);}};
struct Scene{vector<Position> positions;};
struct Library {Scene* scene=nullptr;static Library*GetSingleton(){static Library l;return &l;}
 const Scene*GetSceneById(string id){return id=="valid"?scene:nullptr;}};
}
vector<RE::Actor*> available;
vector<RE::Actor*> FindAvailableActors(VM*,StackID,RE::TESQuest*,RE::TESObjectREFR*,float,LegacySex,
 RE::Actor*a,RE::Actor*b,RE::Actor*c,RE::Actor*d,string){auto v=available;erase_if(v,[&](auto*p){return p==a||p==b||p==c||p==d;});return v;}
''' + function(library, 'std::vector<RE::Actor*> FindAnimationPartnersImpl(') + r'''
int main(){
 VM vm;RE::TESObjectREFR center;RE::Actor a{1},b{2},c{3};
 Registry::Scene scene{{{{1}},{{2}}}};Registry::Library::GetSingleton()->scene=&scene;
 available={&a,&b};
 assert((FindAnimationPartnersImpl(&vm,0,nullptr,"valid",&center,10,{&a})==vector<RE::Actor*>{&a,&b}));
 assert((FindAnimationPartnersImpl(&vm,0,nullptr,"valid",&center,10,{})==vector<RE::Actor*>{&a,&b}));
 available={&a};assert(FindAnimationPartnersImpl(&vm,0,nullptr,"valid",&center,10,{}).empty());
 assert(FindAnimationPartnersImpl(&vm,0,nullptr,"invalid",&center,10,{}).empty());
 scene.positions={{{1,2}},{{1,2}}};available={&b};
 assert((FindAnimationPartnersImpl(&vm,0,nullptr,"valid",&center,10,{&a,&a})==vector<RE::Actor*>{&a,&b}));
 // Fifth include is also in the search result; never fill two positions with it.
 available={&a,&b};
 assert((FindAnimationPartnersImpl(&vm,0,nullptr,"valid",&center,10,{nullptr,nullptr,nullptr,nullptr,&a})==vector<RE::Actor*>{&a,&b}));
}
'''

groups['sentinel'] = PREAMBLE + r'''
struct VM{int errors=0;void TraceStack(const char*,int){++errors;}};
struct Position{bool climax;};struct Stage{string id;vector<Position> positions;};
struct Scene{vector<int>positions{0,1};vector<Stage*> stages;auto GetClimaxStages()const{return stages;}};
Scene* scene;
#define STATICARGS VM* a_vm,int a_stackID,RE::StaticFunctionTag*
#define SCENE(ret) if(!scene)return ret
''' + function(registry, 'std::vector<RE::BSFixedString> GetClimaxStages(') + r'''
int main(){VM vm;Scene s;scene=&s;Stage a{"A",{{false},{true}}},b{"B",{{true},{false}}};s.stages={&a,&b};
 assert((GetClimaxStages(&vm,0,nullptr,"",-1)==vector<string>{"A","B"}));
 assert((GetClimaxStages(&vm,0,nullptr,"",0)==vector<string>{"B"}));
 assert(GetClimaxStages(&vm,0,nullptr,"",-2).empty());assert(GetClimaxStages(&vm,0,nullptr,"",2).empty());
 assert(vm.errors==2);
}
'''

groups['race_array'] = PREAMBLE + r'''
namespace RE{struct Actor{int race;};}
struct VM{void TraceStack(const char*,int){}};
namespace Registry{struct RaceKey{
 enum Value{Human=0,Dog=1,Canine=2,None=255};Value value;
 RaceKey(Value v):value(v){} RaceKey(RE::Actor*a):value(static_cast<Value>(a->race)){}
 RaceKey(const string&s):value(s=="Human"?Human:s=="Dog"?Dog:None){}
 bool IsValid()const{return value!=None;}explicit operator int32_t()const{return value;}
 RaceKey GetMetaRace()const{return value==Dog?Canine:None;}
};}
#define STATICARGS VM* a_vm,int a_stackID,RE::StaticFunctionTag*
int GetRaceID(VM*,int,RE::StaticFunctionTag*,RE::Actor*a){return a?a->race:0;}
int MapRaceKeyToID(VM*,int,RE::StaticFunctionTag*,string s){return s=="Dog"?1:0;}
''' + function(registry, 'std::vector<int32_t> GetRaceIDA(') + function(registry, 'std::vector<int32_t> MapRaceKeyToIDA(') + r'''
int main(){VM vm;RE::Actor a{0};assert((GetRaceIDA(&vm,0,nullptr,&a)==vector<int32_t>{0}));
 assert((MapRaceKeyToIDA(&vm,0,nullptr,"Human")==vector<int32_t>{0}));
 assert((MapRaceKeyToIDA(&vm,0,nullptr,"Dog")==vector<int32_t>{1,2}));
 assert(MapRaceKeyToIDA(&vm,0,nullptr,"invalid").empty());assert(GetRaceIDA(&vm,0,nullptr,nullptr).empty());
}
'''

SEARCH = PREAMBLE + r'''
namespace RE {
 enum class FormType{Furniture};
 struct Point {float x=0,y=0,z=0;float GetDistance(Point p)const{return sqrt((x-p.x)*(x-p.x)+(y-p.y)*(y-p.y)+(z-p.z)*(z-p.z));}};
 struct Base {bool furniture=true;bool Is(FormType)const{return furniture;}};
 struct TESObjectREFR {Point p;Base base;int bed=0;Point GetPosition()const{return p;}float GetPositionZ()const{return p.z;}Base*GetBaseObject(){return &base;}};
 struct TESFaction {};
 struct BGSBipedObjectForm{enum BipedObjectSlot{Head=1};};
 struct BGSKeywordForm{bool noStrip=false;bool ContainsKeywordString(const char*)const{return noStrip;}};
 struct Armor{BGSKeywordForm keywords;template<class T>const T*As()const{return &keywords;}};
 struct Actor:TESObjectREFR{
    bool valid=true;int sex=0;bool member=false;Armor* worn=nullptr;
    bool IsInFaction(TESFaction*)const{return member;}
    Armor* GetWornArmor(BGSBipedObjectForm::BipedObjectSlot)const{return worn;}
 };struct TESQuest{};
 inline int handlesRead=0;
 struct Handle{shared_ptr<Actor>p;shared_ptr<Actor>get()const{++handlesRead;return p;}};
 struct ProcessLists{vector<Handle>highActorHandles;static ProcessLists*GetSingleton(){static ProcessLists p;return &p;}};
 namespace BSContainer{enum class ForEachResult{kContinue};}using VMStackID=int;
}
struct VM{void TraceStack(const char*,int){}};using StackID=int;
enum LegacySex {None=-1,Male=0,Female=1,CrtMale=2,CrtFemale=3};
LegacySex GetLegacySex(RE::Actor*a){return LegacySex(a->sex);}
namespace Settings{bool bCreatureGender=true;}
namespace Registry {
 struct RaceKey{enum Value{Human};RaceKey(const string&){}RaceKey(RE::Actor*){}bool Is(Value)const{return true;}bool IsCompatibleWith(RaceKey)const{return true;}};
 bool IsValidActor(RE::Actor*a){return a->valid;}
 struct FurnitureType {enum Value{None=0,BedRoll=1,BedSingle=2,BedDouble=4};Value value;
 bool Is(Value v)const{return value==v;}static FurnitureType GetBedType(RE::TESObjectREFR*p){return{Value(p->bed)};}
 static bool IsBedType(RE::TESObjectREFR*p){return p->bed!=0;}};
}
vector<RE::TESObjectREFR*> refs;
namespace Util{void ForEachObjectInRange(RE::TESObjectREFR*,float,function<RE::BSContainer::ForEachResult(RE::TESObjectREFR*)>f){for(auto*r:refs)f(r);}}
'''
groups['beds'] = SEARCH + function(library, 'std::vector<RE::TESObjectREFR*> FindBeds(') + function(library, 'int32_t GetBedTypeImpl(') + r'''
int main(){VM vm;RE::TESObjectREFR center,a,b,c;a.bed=1;b.bed=2;c.bed=4;
 a.p={1,0,100};b.p={2,0,600};c.p={3,0,-600};refs={&a,&b,&c};
 assert((FindBeds(&vm,0,nullptr,&center,1000,512)==vector<RE::TESObjectREFR*>{&a}));
 refs.push_back(nullptr);
 assert(FindBeds(&vm,0,nullptr,&center,1000,0).size()==3);
 assert(GetBedTypeImpl(&vm,0,nullptr,&a)==1);assert(GetBedTypeImpl(&vm,0,nullptr,&b)==2);assert(GetBedTypeImpl(&vm,0,nullptr,&c)==3);
 assert(GetBedTypeImpl(&vm,0,nullptr,&center)==0);
}
'''
available_scan = function(library, 'static RE::Actor* VisitAvailableActors(') if 'static RE::Actor* VisitAvailableActors(' in library else ''
groups['radius'] = SEARCH + available_scan + function(library, 'std::vector<RE::Actor*> FindAvailableActors(') + r'''
int main(){VM vm;RE::TESObjectREFR center;center.p={100,100,100};
 auto a=make_shared<RE::Actor>();a->p={100,100,110};auto b=make_shared<RE::Actor>();b->p={100,100,121};
 RE::ProcessLists::GetSingleton()->highActorHandles={{a},{b}};
 assert((FindAvailableActors(&vm,0,nullptr,&center,20,None,nullptr,nullptr,nullptr,nullptr,"")==vector<RE::Actor*>{a.get()}));
 assert(FindAvailableActors(&vm,0,nullptr,&center,0,None,nullptr,nullptr,nullptr,nullptr,"").empty());
 a->valid=false;assert(FindAvailableActors(&vm,0,nullptr,&center,20,None,nullptr,nullptr,nullptr,nullptr,"").empty());
 a->valid=true;assert(FindAvailableActors(&vm,0,nullptr,&center,20,None,a.get(),nullptr,nullptr,nullptr,"").empty());
}
'''

model = read('src/Papyrus/sslThreadModel.cpp')
role_loop = model[model.index('        int sub = 0;'):model.index('            switch (sub)')]
groups['first_actor'] = SEARCH + available_scan + '\n'.join(function(library, signature) for signature in (
    'std::vector<RE::Actor*> FindAvailableActors(', 'RE::Actor* FindAvailableActor(',
    'RE::Actor* FindAvailableActorInFaction(', 'RE::Actor* FindAvailableActorWornForm(')) + r'''
int main(){
    VM vm; RE::TESObjectREFR center; RE::TESFaction faction;
    RE::Armor noStrip{{true}}, regular{{false}};
    auto invalid=make_shared<RE::Actor>(), upper=make_shared<RE::Actor>();
    auto first=make_shared<RE::Actor>(), later=make_shared<RE::Actor>();
    invalid->valid=false; upper->p.z=201; upper->member=true;
    first->p.x=45; first->member=true; first->worn=&noStrip;
    later->p.x=2; later->worn=&regular;
    RE::ProcessLists::GetSingleton()->highActorHandles={{invalid},{upper},{first},{later}};
    const auto all=FindAvailableActors(&vm,0,nullptr,&center,500,None,nullptr,nullptr,nullptr,nullptr,"");
    assert((all==vector<RE::Actor*>{upper.get(),first.get(),later.get()}));
    RE::handlesRead=0;
    assert(FindAvailableActor(&vm,0,nullptr,&center,500,None,nullptr,nullptr,nullptr,nullptr,"")==all.front());
    assert(RE::handlesRead==2);
    auto byFaction=[&](bool member,bool sameFloor){return FindAvailableActorInFaction(&vm,0,nullptr,&faction,&center,500,None,
        nullptr,nullptr,nullptr,nullptr,member,"",sameFloor);};
    RE::handlesRead=0; assert(byFaction(true,true)==first.get() && RE::handlesRead==3);
    assert(byFaction(true,false)==upper.get());
    assert(byFaction(false,true)==later.get());
    upper->p.z=200; assert(byFaction(true,true)==upper.get());
    auto byArmor=[&](bool skip,bool shouldWear){return FindAvailableActorWornForm(&vm,0,nullptr,1,&center,500,None,
        nullptr,nullptr,nullptr,nullptr,skip,shouldWear,"",true);};
    RE::handlesRead=0; assert(byArmor(false,true)==first.get() && RE::handlesRead==3);
    assert(byArmor(true,true)==later.get());assert(byArmor(true,false)==upper.get());
    RE::handlesRead=0;
    assert(!FindAvailableActorInFaction(&vm,0,nullptr,nullptr,&center,500,None,nullptr,nullptr,nullptr,nullptr,true,"",false));
    assert(!FindAvailableActorWornForm(&vm,0,nullptr,0,&center,500,None,nullptr,nullptr,nullptr,nullptr,true,true,"",true));
    assert(!FindAvailableActor(&vm,0,nullptr,nullptr,500,None,nullptr,nullptr,nullptr,nullptr,""));
    assert(RE::handlesRead==0);
}
'''

groups['role_order'] = PREAMBLE + r'''
namespace RE {struct Actor{bool IsHumanoid(){return true;}};}
namespace Registry{enum class Sex{Male,Female,Futa};Sex GetSex(RE::Actor*){return Sex::Male;}}
struct Pos {bool submissive;bool IsSubmissive()const{return submissive;}};
struct Scene {vector<Pos>positions;const Pos*GetNthPosition(size_t i)const{return &positions[i];}};
struct Stats{enum{PartnersMale,PartnersFemale,PartnersFuta,PartnersCreature};void AddStatistic(int,int){}};
int Role(RE::Actor*a_actor,const vector<RE::Actor*>&a_positions,Scene*scene){Stats stats;
''' + role_loop + r'''
 return sub;
}
int main(){RE::Actor a,b;Scene first{{{true},{false}}},second{{{false},{true}}};
 assert(Role(&b,{&a,&b},&first)==-1);assert(Role(&b,{&b,&a},&second)==-1);
 assert(Role(&a,{&a,&b},&first)==1);assert(Role(&a,{&b,&a},&second)==1);
}
'''

definitions = read('src/Registry/Library.cpp')
groups['enabled_selectors'] = PREAMBLE + r'''
struct TagDetails{bool MatchTags(int)const{return true;}};
struct RaceKey{};
struct Voice{bool enabled;int tags=0;bool HasRace(RaceKey)const{return true;}};
struct Expression{bool enabled;bool IsEnabled()const{return enabled;}int GetTags()const{return 0;}};
namespace Random{template<class T>T draw(const vector<T>&v){return v.front();}}
struct Library{mutable shared_mutex _mVoice,_mExpressions;map<string,Voice>voices;map<string,Expression>expressions;
 const Voice*GetVoice(const TagDetails&)const;const Voice*GetVoice(RaceKey)const;const Expression*GetExpression(const TagDetails&)const;};
''' + function(definitions, 'const Voice* Library::GetVoice(const TagDetails&') + function(definitions, 'const Voice* Library::GetVoice(RaceKey') + function(definitions, 'const Expression* Library::GetExpression(') + r'''
int main(){Library l;l.voices.emplace("A",Voice{false});l.voices.emplace("B",Voice{true});
 l.expressions.emplace("A",Expression{false});l.expressions.emplace("B",Expression{true});
 assert(l.GetVoice(TagDetails{})->enabled);assert(l.GetVoice(RaceKey{})->enabled);assert(l.GetExpression(TagDetails{})->enabled);
 l.voices.at("B").enabled=false;l.expressions.at("B").enabled=false;
 assert(!l.GetVoice(TagDetails{})&&!l.GetVoice(RaceKey{})&&!l.GetExpression(TagDetails{}));
}
'''

groups['offset_result'] = PREAMBLE + r'''
#include <optional>
struct VM{int errors=0;void TraceStack(const char*,int){++errors;}};
namespace Registry {
namespace glm {float radians(float degrees){return degrees*0.01745329252f;}}
namespace logger {template<class...T>void error(const char*,T...){}}
enum CoordinateType : uint8_t { X,Y,Z,R,Total };
struct Coordinate {
    array<float,3> location{};float rotation=0;
    Coordinate()=default;
    Coordinate(float x,float y,float z,float r):location{x,y,z},rotation(r){}
    Coordinate(const vector<float>& v):Coordinate(v[0],v[1],v[2],v[3]){}
    bool operator==(const Coordinate&)const=default;
};
struct Transform {
    Coordinate _offset{},_raw{};
    bool SetOffset(const Coordinate&);
    bool SetOffset(float,float,float,float);
    bool SetOffset(float,CoordinateType);
    bool ResetOffset();
};
''' + ''.join(function(read('src/Registry/Define/Transform.cpp'),sig) for sig in (
    'bool Transform::SetOffset(const Coordinate&','bool Transform::SetOffset(float x,',
    'bool Transform::SetOffset(float a_value,','bool Transform::ResetOffset(')) + r'''
struct Position {Transform offset;};
struct Stage {vector<Position> positions{2};};
struct Scene {
    vector<int> positions{1,2};Stage a,b;
    Stage* GetStageByID(const string& id){return id=="a"?&a:id=="b"?&b:nullptr;}
    void ForEachStage(auto visit){if(!visit(&a)) visit(&b);}
};
struct Library {
    Scene scene; int edits=0;
    static Library* GetSingleton(){static Library lib;return &lib;}
    optional<bool> EditSceneIfChanged(const string& id,auto fn){
        if(id!="good")return nullopt; const bool changed=fn(&scene);edits+=changed;return changed;
    }
};
}
#define STATICARGS VM* a_vm,int a_stackID,RE::StaticFunctionTag*
#define POSITION(ret) if(n<0||static_cast<size_t>(n)>=scene->positions.size()){a_vm->TraceStack("bad position",a_stackID);return ret;}
''' + ''.join(function(registry,sig) for sig in (
    'void SetStageOffset(', 'void SetStageOffsetA(', 'void ResetStageOffset(', 'void ResetStageOffsetA(')) + r'''
int main(){
    VM vm;auto& lib=*Registry::Library::GetSingleton();
    SetStageOffset(&vm,0,nullptr,"good","a",0,90,Registry::R);
    assert(lib.edits==1 && lib.scene.a.positions[0].offset._offset.rotation==Registry::glm::radians(90));
    SetStageOffset(&vm,0,nullptr,"good","a",0,90,Registry::R);
    assert(lib.edits==1);
    SetStageOffset(&vm,0,nullptr,"good","",0,90,Registry::R);
    assert(lib.edits==2 && lib.scene.b.positions[0].offset._offset.rotation==Registry::glm::radians(90));
    SetStageOffset(&vm,0,nullptr,"good","",0,90,Registry::R);
    assert(lib.edits==2);
    SetStageOffsetA(&vm,0,nullptr,"good","",1,{4,5,6,0.5f});
    assert(lib.edits==3 && lib.scene.b.positions[1].offset._offset.rotation==0.5f);
    SetStageOffsetA(&vm,0,nullptr,"good","",1,{4,5,6,0.5f});
    assert(lib.edits==3);
    ResetStageOffsetA(&vm,0,nullptr,"good","b");
    assert(lib.edits==4 && lib.scene.b.positions[1].offset._offset==Registry::Coordinate{});
    ResetStageOffsetA(&vm,0,nullptr,"good","b");
    ResetStageOffset(&vm,0,nullptr,"good","b",0);
    assert(lib.edits==4);
    ResetStageOffset(&vm,0,nullptr,"good","a",0);
    assert(lib.edits==5 && vm.errors==0);
    ResetStageOffset(&vm,0,nullptr,"missing","a",0);
    SetStageOffsetA(&vm,0,nullptr,"good","",0,{1});
    SetStageOffset(&vm,0,nullptr,"good","bad",0,1,Registry::X);
    ResetStageOffset(&vm,0,nullptr,"good","a",-1);
    assert(lib.edits==5 && vm.errors==4);
}
'''

stats = read('src/Registry/Stats.cpp')
groups['encounter_init_reset'] = PREAMBLE + r'''
#include <new>
#include <mutex>
#include <cstring>
#define __fallthrough [[fallthrough]]
namespace RE{using FormID=uint32_t;enum class FormType{ActorCharacter};struct Actor{uint32_t formID;int race;
 uint32_t GetFormID()const{return formID;}bool IsNot(FormType)const{return race<0;}};
 struct Calendar{static Calendar*GetSingleton(){static Calendar c;return &c;}float GetCurrentGameTime(){return 12;}};
 enum class BSEventNotifyControl{kContinue};struct TESResetEvent{Actor*object;};template<class T>struct BSTEventSource{};}
struct RaceKey{int value=-1;RaceKey()=default;RaceKey(RE::Actor*a):value(a->race){}};
enum class Sex{Other};namespace Registry{Sex GetSex(RE::Actor*){return Sex::Other;}}
struct ActorEncounter{
 enum class EncounterType{Any,Victim,Aggressor,Submissive,Dominant};
 struct EncounterObj{RE::FormID id;RaceKey race;Sex sex;EncounterObj(RE::Actor*);};
 EncounterObj npc1,npc2;float _lastmet;int32_t _timesmet,_timessubmissive,_timesdominant,_timesvictim,_timesaggressor;
 ActorEncounter(RE::Actor*,RE::Actor*,EncounterType);void Update(EncounterType);
 pair<const EncounterObj&,const EncounterObj&> GetParticipants()const{return {npc1,npc2};}
};
struct StatisticsData{using EventResult=RE::BSEventNotifyControl;vector<uint32_t>removed;shared_mutex _m;
 vector<ActorEncounter> _encounters;
 vector<ActorEncounter>::iterator GetEncounterIter(RE::Actor*,RE::Actor*);
 void AddEncounter(RE::Actor*,RE::Actor*,ActorEncounter::EncounterType);
 void DeleteStatistics(uint32_t id){removed.push_back(id);}
 EventResult ProcessEvent(const RE::TESResetEvent*,RE::BSTEventSource<RE::TESResetEvent>*);};
''' + function(stats, 'ActorEncounter::EncounterObj::EncounterObj(RE::Actor*') + function(stats, 'ActorEncounter::ActorEncounter(RE::Actor*') + function(stats, 'void ActorEncounter::Update(') + function(stats, 'std::vector<ActorEncounter>::iterator StatisticsData::GetEncounterIter(') + function(stats, 'void StatisticsData::AddEncounter(') + function(stats, 'StatisticsData::EventResult StatisticsData::ProcessEvent(const RE::TESResetEvent*') + r'''
int main(){RE::Actor a{14,0},b{15,0},nonActor{16,-1};
 alignas(ActorEncounter) unsigned char storage[sizeof(ActorEncounter)];memset(storage,0xCD,sizeof storage);
 auto*p=new(storage)ActorEncounter(&a,&b,ActorEncounter::EncounterType::Any);
 assert(p->npc1.race.value==0&&p->npc2.race.value==0);
 assert(p->_timesmet==1&&p->_timessubmissive==0&&p->_timesdominant==0&&p->_timesvictim==0&&p->_timesaggressor==0);
 for(int i=0;i<300;++i)p->Update(ActorEncounter::EncounterType::Any);
 assert(p->_timesmet==301);
 p->~ActorEncounter();
 StatisticsData d;RE::TESResetEvent good{&a},other{&nonActor},empty{nullptr};
 d.ProcessEvent(&good,nullptr);d.ProcessEvent(&other,nullptr);d.ProcessEvent(&empty,nullptr);d.ProcessEvent(nullptr,nullptr);
 assert((d.removed==vector<uint32_t>{14}));
 RE::Actor owner{1,0},early{2,0},late{3,0};
 d.AddEncounter(&a,&b,ActorEncounter::EncounterType::Any);
 d.AddEncounter(&owner,&early,ActorEncounter::EncounterType::Any);
 d.AddEncounter(&owner,&late,ActorEncounter::EncounterType::Any);
 d.AddEncounter(&b,&a,ActorEncounter::EncounterType::Victim);
 assert(d._encounters[0].npc2.id==2&&d._encounters[1].npc2.id==3&&d._encounters[2]._timesaggressor==1);
}
'''

groups['expression_strength'] = PREAMBLE + r'''
namespace logger {template<class...Args>void error(Args&&...){}}
namespace RE {struct SEXES{enum SEX{kMale,kFemale};};}
struct Expression {
 enum ValueType {MoodType=30,Total=32};
 enum class Scaling {Linear,Square,Cubic,Exponential};
 int version=0;string id;Scaling scaling=Scaling::Linear;
 array<vector<array<float,Total>>,2> data;
 array<float,Total> GetData(RE::SEXES::SEX,float) const;
};
''' + function(read('src/Registry/Define/Expression.cpp'), 'std::array<float, Expression::ValueType::Total> Expression::GetData(') + r'''
int main(){
 Expression p;p.data[0].resize(2);p.data[0][0][0]=1;p.data[0][1][0]=2;
 assert(p.GetData(RE::SEXES::kMale,-20)[0]==1&&p.GetData(RE::SEXES::kMale,200)[0]==2);
 assert(p.GetData(RE::SEXES::kMale,NAN)[0]==1&&p.GetData(RE::SEXES::kMale,INFINITY)[0]==1);
 p.version=1;assert(p.GetData(RE::SEXES::kMale,50)[0]==1.5f);
}
'''

failures = []
with tempfile.TemporaryDirectory(prefix='registry-contracts-') as tmp:
    for name, code in groups.items():
        source, binary = Path(tmp) / f'{name}.cpp', Path(tmp) / name
        source.write_text(code, encoding='utf-8')
        compiler = os.environ.get('CXX') or shutil.which('g++') or 'cl'
        if Path(compiler).stem.lower() in ('cl', 'clang-cl'):
            binary = binary.with_suffix('.exe')
            flags = ['/nologo', '/std:c++latest', '/EHsc', '/utf-8', '/Fe:' + str(binary)]
        else:
            flags = ['-std=c++23', '-o', str(binary)]
        built = subprocess.run([compiler, *flags, str(source)], cwd=tmp, capture_output=True, text=True)
        if built.returncode:
            print(name, built.stdout + built.stderr)
            failures.append(name + ': compile')
            continue
        run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=15)
        if run.returncode:
            print(name, run.stderr)
            failures.append(name + ': assertion')
        else:
            print('PASS', name)
assert not failures, failures
