"""Execute the production scene filter, scene view, query and clip snapshot paths."""
from pathlib import Path
import shutil
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]


def source(path):
    return (root/path).read_text(encoding='utf-8-sig')


def function(text, signature):
    start = text.index(signature)
    pos = text.index('{', start) + 1
    depth = 1
    while depth:
        depth += (text[pos] == '{') - (text[pos] == '}')
        pos += 1
    return text[start:pos]


panel = source('src/Thread/Interface/Elements/SceneSelectPanel.cpp')
setup = function(source('src/Thread/ThreadAnimation.cpp'), 'void Instance::TryStartAnimations()')
snapshot = setup[setup.index('        // Capture the whole pending group'):setup.index('        // Apply native locks')]
assert setup.index(snapshot) < setup.index('NotifyAnimationGraph(pending.event)')
assert 'std::vector<std::vector<ActiveClip>>' not in setup

code = r'''
#include <algorithm>
#include <atomic>
#include <cassert>
#include <cctype>
#include <chrono>
#include <cstdint>
#include <map>
#include <numeric>
#include <optional>
#include <shared_mutex>
#include <span>
#include <string>
#include <vector>
using namespace std;
struct SceneSelectPanel {
    struct SceneEntry { string name,tags,author; };
    vector<SceneEntry> _entries;
    vector<int> _filteredIndices;
    string _searchBuffer,_lastFilter;
    bool MatchesFilter(const SceneEntry&,string_view);
    void RebuildFilter(bool=true);
    int checks=0;
};
''' + function(panel,'bool SceneSelectPanel::MatchesFilter(').replace('if (a_filter.empty())','++checks;\n        if (a_filter.empty())') + function(panel,'void SceneSelectPanel::RebuildFilter(') + r'''
void check_filter(){
    SceneSelectPanel panel;
    panel._entries={{"Apple","",""},{"pear","snap",""},{"maple","",""},{"item","","Author"}};
    auto check=[&](string query,vector<int> expected,int checks,bool reset=false){
        panel.checks=0;panel._searchBuffer=query;panel.RebuildFilter(reset);
        assert(panel._filteredIndices==expected && panel.checks==checks);
    };
    check("",{0,1,2,3},0,true);check("A",{0,1,2,3},4);
    check("ap",{0,1,2},4);check("apP",{0},3);check("APP",{0},0);
    check("A",{0,1,2,3},4);check("AU",{3},4);check("x",{},4);check("xy",{},0);
    panel._entries={{"xy","",""}};check("xy",{0},1,true);check("",{0},0);
}
namespace snapshot_test {
struct Pending {int actor;bool transitionAcknowledged;float retryDelay;vector<int> previousClips;};
void capture(vector<Pending>& pendingAnimations,int failing,int pass,bool& dispatch){
    auto GetActiveClips=[&](int actor,vector<int>& out){
        assert(out.empty()); if(actor==failing)return false;out.push_back(pass);return true;
    };
''' + snapshot + r'''
    dispatch=true;
}
void check(){
    vector<Pending> p{{0,false,0,{3,4}},{1,false,0,{}},{2,true,0,{7}},{3,false,.1f,{8}}};
    bool dispatch=false;
    p[0].previousClips.reserve(8);auto* memory=p[0].previousClips.data();
    capture(p,1,9,dispatch);assert(!dispatch);
    capture(p,-1,11,dispatch);assert(dispatch);
    assert(p[0].previousClips.data()==memory && p[0].previousClips==vector<int>{11});
    assert(p[1].previousClips==vector<int>{11} && p[2].previousClips==vector<int>{7} && p[3].previousClips==vector<int>{8});
}}
namespace Registry::Animation {
struct Scene {string id; bool enabled,hidden,matches; bool IsEnabled()const{return enabled;}
    bool IsPrivate()const{return hidden;}bool IsCompatibleTags(const struct TagDetails&)const{return matches;}};
}
struct Instance{
    vector<vector<const Registry::Animation::Scene*>> scenes;const Registry::Animation::Scene* activeScene;
    mutable optional<size_t> activePoolIndex;
    span<const Registry::Animation::Scene* const> GetThreadScenes()const;
};
''' + function(source('src/Thread/Thread.cpp'),'std::span<const Registry::Animation::Scene* const> Instance::GetThreadScenes()') + r'''
namespace query {
namespace RE{struct Actor{};}
struct Settings{static inline atomic<bool> bDebugMode{false};};
namespace spdlog{enum class level{debug};bool should_log(level){return false;}}
namespace Util{int joins=0;string StringJoin(const vector<string_view>&,const char*){++joins;return "tag";}}
namespace logger{string message; void warn(const char* msg,auto&&...){message=msg;} void info(const char* msg,auto&&...){message=msg;}}
struct Key {int value;auto operator<=>(const Key&) const=default;string to_string()const{return std::to_string(value);}};
struct ActorFragment{static constexpr size_t MAX_ACTOR_COUNT=5;ActorFragment(RE::Actor*,bool){} static Key MakeFragmentHash(vector<ActorFragment> f){return {int(f.size())};}};
struct TagDetails{TagDetails(const vector<string_view>&){}};
struct Scene{bool enabled,hidden,matches;bool IsEnabled()const{return enabled;}bool IsPrivate()const{return hidden;}
    bool IsCompatibleTags(const TagDetails&)const{assert(enabled&&!hidden);return matches;}};
namespace Animation {using Scene = ::query::Scene;}
struct Library{mutable shared_mutex _mScenes;map<Key,vector<Scene*>> scenes;
    vector<const Scene*> LookupScenesMatching(const vector<RE::Actor*>&,const TagDetails&,const vector<RE::Actor*>&,const vector<string_view>&)const;
    vector<const Scene*> LookupScenes(const vector<RE::Actor*>&,const vector<string_view>&,const vector<RE::Actor*>&)const;};
''' + function(source('src/Registry/Library.cpp'),'std::vector<const Animation::Scene*> Library::LookupScenes(') + function(source('src/Registry/Library.cpp'),'std::vector<const Animation::Scene*> Library::LookupScenesMatching(') + r'''
void check(){
    RE::Actor actor;Library lib;Scene a{true,false,true},b{false,false,true},c{true,true,true},d{true,false,false};
    auto search=[&](){return lib.LookupScenes({&actor},{"tag"},{});};
    assert(search().empty() && logger::message.find("No animations")!=string::npos);
    lib.scenes[{1}]={&b,&c};assert(search().empty() && logger::message.find("animations are enabled")!=string::npos);
    lib.scenes[{1}]={&b,&d};assert(search().empty() && logger::message.find("use requested tags")!=string::npos);
    lib.scenes[{1}]={&b,&a,&d,&a,&c};Util::joins=0;logger::message="";
    assert((search()==vector<const Scene*>{&a,&a})&&Util::joins==0&&logger::message.empty());
    Settings::bDebugMode=true;assert(search().size()==2&&Util::joins==1&&logger::message.starts_with("Found"));
}}
int main(){
    check_filter(); snapshot_test::check(); query::check();
    Registry::Animation::Scene a,b;Instance i{{{&a,&b,&a},{&b}},&a};
    auto list=i.GetThreadScenes();assert(list.size()==3&&list.data()==i.scenes[0].data());
    assert(*i.activePoolIndex==0 && i.GetThreadScenes().data()==list.data());
    i.activeScene=&b;i.activePoolIndex.reset();assert(i.GetThreadScenes().data()==list.data());
    i.activeScene=nullptr;i.activePoolIndex.reset();assert(i.GetThreadScenes().empty());
    assert(*i.activePoolIndex==i.scenes.size() && i.GetThreadScenes().empty());
}
'''
with tempfile.TemporaryDirectory(prefix='pplus-query-and-ui-') as tmp:
    src = Path(tmp)/'query_ui.cpp'
    exe = src.with_suffix('.exe' if os.name == 'nt' else '.test')
    src.write_text(code, encoding='utf8')
    compiler = os.environ.get('CXX') or ('cl' if shutil.which('cl') else 'g++')
    flags = (['/nologo','/EHsc','/std:c++latest','/Fe:'+str(exe)] if Path(compiler).stem.lower() in ('cl','clang-cl')
             else ['-std=c++23','-o',str(exe)])
    subprocess.run([compiler,*flags,str(src)],cwd=tmp,check=True)
    subprocess.run([str(exe)],cwd=tmp,check=True,timeout=15)
print('PASS: incremental filtering, retry snapshots, borrowed views and one-pass query diagnostics')
