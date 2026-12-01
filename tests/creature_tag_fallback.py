"""Run the production interaction queries with geometry/engine stand-ins.

Exercises capability fallback through flags, predicates, partner and string queries.
--baseline-ref HEAD demonstrates the registered-scene fallback regression.
"""
import argparse
from pathlib import Path
import subprocess
from creature_geometry import run_cpp

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--baseline-ref')
args = parser.parse_args()
path = 'src/Thread/Interaction/Interaction.cpp'
source = (subprocess.check_output(['git', 'show', f'{args.baseline_ref}:{path}'], cwd=ROOT).decode('utf-8')
          if args.baseline_ref else (ROOT / path).read_text(encoding='utf-8'))
source = '\n'.join(line for line in source.splitlines() if not line.startswith('#include'))
header = (ROOT / 'src/Thread/Interaction/Interaction.h').read_text(encoding='utf-8').replace('#pragma once', '')

model_source = (ROOT/'src/Papyrus/sslThreadModel.cpp').read_text(encoding='utf-8')
batch_impl = model_source[model_source.index('    float CalcInteractionFactorImpl('):
                          model_source.index('    RE::BSFixedString GetInteractionStringImpl(')]
start = model_source.index('            bool MarshallAndDispatch(', model_source.index('void RegisterInteractionFactor('))
dispatch = model_source[start:model_source.index('        };', start)]
code = r'''
#include <algorithm>
#include <array>
#include <cmath>
#include <cassert>
#include <cstdint>
#include <functional>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>
#undef assert
#define assert(condition) do { if (!(condition)) { std::cerr << "FAIL: " << #condition << '\n'; std::exit(42); } } while(false)
namespace logger { template<class... T> void warn(T...) {} template<class... T> void info(T...) {} }
namespace RE {
using FormID=uint32_t;
using BSFixedString=std::string;
struct Node {};
struct Actor { uint32_t formID; Node* root; Node* Get3D() const { return root; } };
template<class T> struct Ptr {
    T* value=nullptr;
    T* get() const { return value; }
    T* operator->() const { return value; }
    explicit operator bool() const { return value; }
};
}
namespace Registry { enum class Sex { Female }; }
namespace Thread::Interaction::NiSurface {
struct Geometry {
    RE::Node *head=nullptr,*leftHand=nullptr,*rightHand=nullptr,*leftThumb=nullptr,*rightThumb=nullptr;
    RE::Node *leftFoot=nullptr,*rightFoot=nullptr,*leftToe=nullptr,*rightToe=nullptr;
    RE::Node *animObjectA=nullptr,*animObjectB=nullptr,*animObjectLeft=nullptr,*animObjectRight=nullptr;
    std::vector<int> shafts;
    bool vaginal=false,anal=false,crotch=false;
    std::optional<int> GetVaginalSegment() const { return vaginal?std::optional<int>{1}:std::nullopt; }
    std::optional<int> GetAnalSegment() const { return anal?std::optional<int>{1}:std::nullopt; }
    std::optional<int> GetCrotchSegment() const { return crotch?std::optional<int>{1}:std::nullopt; }
};
struct Contact { RE::Ptr<RE::Actor> partner; int action; float velocity=0; };
struct ActorState {
    RE::Ptr<RE::Actor> actor;
    RE::Ptr<RE::Node> root;
    Geometry geometry;
    struct { bool female=false; bool any(Registry::Sex) const { return female; } } sex;
    std::vector<Contact> interactions;
};
struct Size { float length=0,radius=0; };
struct Scene {
    std::vector<ActorState> positions;
    mutable int visits=0;
    bool VisitPositions(const std::function<bool(const ActorState&)>& visit) const {
        ++visits;
        for(const auto& p:positions) if(visit(p)) return true;
        return false;
    }
    std::optional<Size> GetShaftSize(uint32_t) const { return std::nullopt; }
};
}
namespace Settings { bool bFallbackToTagsForDetection=true; }
struct Tags {
    std::vector<std::string> values;
    bool HasTag(std::string_view value) const { return std::ranges::find(values,value)!=values.end(); }
};
struct ActiveScene { Tags tags{{"PosTagged"}}; };
struct Stage { struct Position { std::vector<std::string> tags; }; std::vector<Position> positions; };
namespace Thread {
class Instance {
public:
    std::shared_ptr<Interaction::NiSurface::Scene> ni=std::make_shared<Interaction::NiSurface::Scene>();
    std::vector<RE::Actor*> actors;
    ActiveScene active;
    Stage stage;
    struct Access {Instance* instance; Instance* get()const{return instance;}};
    static Access GetInstance(Instance* instance){return {instance};}
    auto GetInstanceNiSurface() { return ni; }
    bool HasInstanceNiSurface() { return bool(ni); }
    void UnregisterInstanceNiSurface() { ni.reset(); }
    auto GetActiveScene() { return &active; }
    auto GetActiveStage() { return &stage; }
    const auto& GetActors() const { return actors; }
};
}
'''+header+'\n'+source+r'''
#define QUESTARGS Thread::Instance* a_qst
namespace SystemConfig {
float GetEnjoymentFactor(void*, int32_t i){return i>=0&&i<27 ? (5.f-i*.875f) : 0.f;}
}
'''+batch_impl+r'''
namespace dispatchFixture {
namespace RE { using VMStackID=uint32_t; namespace BSScript {
namespace Internal { struct VirtualMachine {}; }
struct StackFrame {};
struct Type { std::string name; };
struct Object {Type* type; const Type* GetTypeInfo()const{return type;}};
struct Variable {
    Object* self=nullptr; float value=0;
    bool IsObject()const{return self!=nullptr;}
    Object* GetObject()const{return self;}
    void SetFloat(float f){value=f;}
};
}}
struct Binding {
    virtual bool MarshallAndDispatch(RE::BSScript::Variable&,RE::BSScript::Internal::VirtualMachine&,
        RE::VMStackID,RE::BSScript::Variable& result,const RE::BSScript::StackFrame&)const {
        result.SetFloat(7.5f);return true;
    }
};
struct Production : Binding {
'''+dispatch+r'''
};
void check(){
    Production binding; RE::BSScript::Internal::VirtualMachine vm; RE::BSScript::Variable result;
    for(const std::string name:{"sslThreadController","sslThreadModel","CustomController","Quest",""}){
        RE::BSScript::Type type{name};RE::BSScript::Object object{&type};
        RE::BSScript::Variable self{name.empty()?nullptr:&object};
        assert(binding.MarshallAndDispatch(self,vm,1,result,{}));
        assert(result.value==((name=="sslThreadModel"||name=="sslThreadController") ? 7.5f : -1.f));
    }
}
}
void compareBatch(Thread::Instance* scene, RE::Actor* actor, const std::vector<bool>& flags){
    using namespace Thread::Interaction;
    float expected=.25f;
    for(size_t i=0;i<flags.size();++i){
        if(!flags[i])continue;
        float multiplier=1.5f;
        if(scene && scene->HasInstanceNiSurface()){
            const float speed=std::abs(GetInteractionVelocityImpl(scene,actor,nullptr,static_cast<int32_t>(i)));
            multiplier=std::clamp(1.f+speed/(speed+10.f),1.f,4.f);
        }
        expected+=(.25f+SystemConfig::GetEnjoymentFactor(nullptr,static_cast<int32_t>(i))/5.f)*multiplier;
    }
    if(scene && scene->ni)scene->ni->visits=0;
    assert(CalcInteractionFactorImpl(scene,actor,flags)==expected);
    if(scene && scene->ni){
        const bool any=std::ranges::find(flags,true)!=flags.end();
        assert(scene->ni->visits==static_cast<int>(actor && any));
    }
}

int main() {
    dispatchFixture::check();
    using namespace Thread::Interaction;
    RE::Node rootA,rootB,rootC,node;
    RE::Actor human{1,&rootA},creature{2,&rootB},third{3,&rootC};
    Thread::Instance instance;
    instance.actors={&human,&creature,&third};
    instance.stage.positions={{{"pVaginal","aOral"}},{{"aVaginal","pOral"}},{{"aVaginal"}}};
    instance.ni->positions.resize(3);
    for(int i=0;i<3;++i) {
        instance.ni->positions[i].actor={instance.actors[i]};
        instance.ni->positions[i].root={instance.actors[i]->root};
    }
    auto& humanPos=instance.ni->positions[0];
    auto& creaturePos=instance.ni->positions[1];
    auto& thirdPos=instance.ni->positions[2];
    humanPos.geometry.vaginal=true;
    humanPos.geometry.head=&node;
    thirdPos.geometry.shafts={1};
    // The creature is registered but has no shaft nodes: only this pair needs fallback.
    assert(GetInteractionFlagsImpl(&instance,&creature,&human)[aVaginal]);
    assert(GetInteractionFlagsImpl(&instance,&human,&creature)[pVaginal]);
    assert(!GetInteractionFlagsImpl(&instance,&human,&third)[pVaginal]);
    assert(HasActiveInteractionImpl(&instance,&creature,&human,aVaginal));
    assert(HasActiveInteractionAllImpl(&instance,&creature,{aVaginal,pOral}));
    assert(HasActiveInteractionAnyImpl(&instance,&creature,{aVaginal}));
    assert(GetActiveInterTypesImpl(&instance,&creature,&human).size()==2);
    assert(GetPartnerByInteractionTypeImpl(&instance,&creature,aVaginal)==&human);
    auto partners=GetPartnersByInteractionTypeImpl(&instance,&human,pVaginal);
    assert(partners.size()==1 && partners[0]==&creature);
    assert(GetInteractionStringImpl(&instance,&creature).find("aVaginal")!=std::string::npos);
    assert(GetInteractionVelocityImpl(&instance,&creature,&human,aVaginal)==0);
    // Settings, scene marker and complementary partner tags remain mandatory.
    Settings::bFallbackToTagsForDetection=false;
    assert(!HasActiveInteractionImpl(&instance,&creature,&human,aVaginal));
    Settings::bFallbackToTagsForDetection=true;
    instance.active.tags.values.clear();
    assert(!HasActiveInteractionImpl(&instance,&creature,&human,aVaginal));
    instance.active.tags.values={"PosTagged"};
    instance.stage.positions[0].tags.clear();
    assert(!HasActiveInteractionImpl(&instance,&creature,&human,aVaginal));
    instance.stage.positions[0].tags={"pVaginal","aOral"};
    // Supporting one role does not imply every role is detectable.
    creaturePos.geometry.shafts={1};
    assert(!HasActiveInteractionImpl(&instance,&creature,&human,aVaginal));
    assert(!HasActiveInteractionImpl(&instance,&creature,&human,pOral));
    creaturePos.geometry.shafts.clear();
    // Unload and replacement are transient: do not fabricate tagged contacts.
    creature.root=nullptr;
    assert(!HasActiveInteractionImpl(&instance,&creature,&human,aVaginal));
    creature.root=&node;
    assert(!HasActiveInteractionImpl(&instance,&creature,&human,aVaginal));
    creature.root=&rootB;
    // Native contacts survive merging and take precedence over the lack of tags.
    humanPos.interactions.push_back({{&third},static_cast<int>(CType::Vaginal),3.5f});
    instance.ni->visits=0;
    assert(GetInteractionFlagsImpl(&instance,&human,&third)[pVaginal]);
    assert(instance.ni->visits==1);  // No additional tagged contact for this pair.
    instance.stage.positions[2].tags={"aVaginal"};
    instance.ni->visits=0;
    assert(GetInteractionFlagsImpl(&instance,&human,&third)[pVaginal]);
    assert(instance.ni->visits==1);  // Matching tag already covered by native contact.
    instance.stage.positions[2].tags.clear();
    instance.ni->visits=0;
    assert(GetInteractionFlagsImpl(&instance,&creature,&human)[aVaginal]);
    assert(instance.ni->visits==2);  // A real fallback candidate still checks current geometry.
    partners=GetPartnersByInteractionTypeImpl(&instance,&human,pVaginal);
    assert(partners.size()==2);
    assert(GetInteractionVelocityImpl(&instance,&human,&third,pVaginal)==3.5f);
    bool registered = false;
    for (auto* actor : instance.actors) {
        const auto all = GetActorInteractionVelocities(&instance, actor, registered);
        assert(registered);
        for (int32_t i=0; i<kInterTypeCount; ++i)
            assert(all[i]==GetInteractionVelocityImpl(&instance,actor,nullptr,i));
        assert(FormatInteractionMask(InteractionMask(GetInteractionFlagsImpl(&instance,actor,nullptr)))==
               GetInteractionStringImpl(&instance,actor));
    }
    assert(FormatInteractionMask(0).empty());
    assert(FormatInteractionMask(InteractionMask({true, false, true}))=="bKissing,pAnimObjFace");
    // Include a second partner with the same action, unsupported flags, and long legacy input.
    humanPos.interactions.push_back({{&creature},static_cast<int>(CType::Vaginal),8.f});
    thirdPos.interactions.push_back({{&human},static_cast<int>(CType::Kissing),2.f});
    for(auto* actor:instance.actors){
        compareBatch(&instance,actor,std::vector<bool>(30,true));
        compareBatch(&instance,actor,GetInteractionFlagsImpl(&instance,actor,nullptr));
        compareBatch(&instance,actor,std::vector<bool>(27,false));
    }
    compareBatch(&instance,nullptr,std::vector<bool>(30,true));
    compareBatch(nullptr,&human,std::vector<bool>(30,true));
    // Existing no-NiSurface fallback continues to work.
    instance.ni.reset();
    (void)GetActorInteractionVelocities(&instance,&human,registered);
    assert(!registered);
    compareBatch(&instance,&human,std::vector<bool>(30,true));
    assert(HasActiveInteractionImpl(&instance,&creature,&human,aVaginal));
}
'''
run_cpp(code)
print('PASS: capability fallback through public queries, supported-no-contact, partner roles, tags, unload and native merging')
