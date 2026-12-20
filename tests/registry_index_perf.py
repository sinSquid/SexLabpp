"""Run the production fragment-key generator and scene-name index against reference semantics."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8-sig")


def function(source, prefix):
    start = source.index(prefix)
    pos = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[pos] == "{") - (source[pos] == "}")
        pos += 1
    return source[start:pos]


fragment = read("src/Registry/Define/Fragment.cpp")
library = read("src/Registry/Library.cpp")
loader = read("src/Registry/Library_SaveLoad.cpp")
name_build = loader[loader.index("            SceneNameIndex names;"):loader.index("        });", loader.index("            SceneNameIndex names;"))]
assert loader.index("PublishScenePackage(") < loader.index("scenesByName.reset();")
assert "ActorFragment::MakeSceneHashes(positionFragments)" in loader
assert "Combinatorics::ForEachCombination<ActorFragment>" not in loader

code = r'''
#include <algorithm>
#include <array>
#include <bitset>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <optional>
#include <random>
#include <shared_mutex>
#include <span>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

struct ActorFragment {
    static constexpr size_t MAX_ACTOR_COUNT=5, MAX_FRAGMENT_BITS=11;
    using ValueType=unsigned;
    using FragmentHash=std::bitset<55>;
    struct Bits {
        unsigned v;
        unsigned underlying() const{return v;}
    } value;
    bool operator==(const ActorFragment& rhs) const{return value.v==rhs.value.v;}
    static FragmentHash MakeFragmentHash(std::span<const ActorFragment>);
    static std::unordered_set<FragmentHash> MakeSceneHashes(const std::vector<std::vector<ActorFragment>>&);
};
using FragmentValues = std::array<ActorFragment::ValueType,ActorFragment::MAX_ACTOR_COUNT>;
static size_t generated=0;
''' + function(fragment, "ActorFragment::FragmentHash PackFragmentHash(") + "\n" + function(fragment, "ActorFragment::FragmentHash ActorFragment::MakeFragmentHash(") + "\n" + function(fragment, "std::unordered_set<ActorFragment::FragmentHash> ActorFragment::MakeSceneHashes(").replace("hashes.insert(PackFragmentHash", "++generated;\n                hashes.insert(PackFragmentHash") + r'''

using Options=std::vector<std::vector<ActorFragment>>;
using Hash=ActorFragment::FragmentHash;
using Keys=std::unordered_set<Hash>;
Hash referenceKey(std::vector<ActorFragment> tuple) {
    assert(!tuple.empty());
    std::sort(tuple.begin(),tuple.end(),[](const auto& lhs,const auto& rhs){return lhs.value.v<rhs.value.v;});
    Hash key=tuple.front().value.v;
    for(size_t i=1;i<5;++i) {
        key<<=11;
        if(i<tuple.size())key|=tuple[i].value.v;
    }
    return key;
}
Keys reference(const Options& positions, size_t& leaves) {
    Keys keys;
    leaves=0;
    if(positions.empty())return keys;
    std::vector<ActorFragment> tuple(positions.size());
    const auto enumerate=[&](auto&& self,size_t slot)->void {
        if(slot==positions.size()) {
            const auto key=referenceKey(tuple);
            assert(ActorFragment::MakeFragmentHash(tuple)==key);
            ++leaves;keys.insert(key);return;
        }
        for(auto item:positions[slot]){tuple[slot]=item;self(self,slot+1);}
    };
    enumerate(enumerate,0);return keys;
}
void check(const Options& positions) {
    size_t leaves;
    const auto expected=reference(positions,leaves);
    generated=0;
    const auto actual=ActorFragment::MakeSceneHashes(positions);
    assert(actual==expected && generated<=leaves);
}
std::vector<ActorFragment> makeOptions(std::initializer_list<unsigned> values) {
    std::vector<ActorFragment> out;
    for(auto n:values)out.push_back({{n}});
    return out;
}
void keysTest() {
    auto a=makeOptions({5,13,517,525,1029,1037,1541,1549});
    auto b=makeOptions({6,14,518});
    check({});check({a,{}});check({a});check({a,b,a,b,a});
    auto reversed=a;std::reverse(reversed.begin(),reversed.end());
    check({a,reversed,b,a});check({makeOptions({5,5,6}),makeOptions({5,5,6})});
    check({makeOptions({2,6}),makeOptions({6,2}),makeOptions({2,6,12})});
    std::mt19937 random(9341);
    for(size_t trial=0;trial<240;++trial) {
        Options inputs(1+random()%5);
        for(size_t i=0;i<inputs.size();++i) {
            if(i && random()%3==0){inputs[i]=inputs[random()%i];continue;}
            const size_t n=1+random()%4;
            for(size_t k=0;k<n;++k)inputs[i].push_back({{unsigned(1+random()%2047)}});
        }
        check(inputs);
    }
    Options repeated(5,a);
    size_t oldLeaves;
    const auto before=reference(repeated,oldLeaves);
    generated=0;
    auto after=ActorFragment::MakeSceneHashes(repeated);
    assert(before==after && oldLeaves==32768 && generated==792 && after.size()==792);
    std::printf("5 x 8: %zu Cartesian candidates -> %zu generated keys, all %zu buckets identical\n",oldLeaves,generated,after.size());
    // Maximum uniform human domain (3 sex choices x 2 x 2 x 2 independent flags).
    std::vector<ActorFragment> full;
    for(unsigned sex:{5u,6u,20u})for(unsigned vampire:{0u,8u})
        for(unsigned sub:{0u,512u})for(unsigned unconscious:{0u,1024u})
            full.push_back({{sex|vampire|sub|unconscious}});
    generated=0;
    assert(ActorFragment::MakeSceneHashes(Options(5,full)).size()==98280);
    assert(generated==98280);
}

namespace RE {using BSFixedString=std::string;}
struct Scene {std::string id,name; const std::string& GetName() const { return name; }};
namespace Animation { using Scene = ::Scene; }
struct Package {std::vector<std::unique_ptr<Scene>> scenes; const auto& GetScenes() const { return scenes; }};
struct Library {
    mutable std::shared_mutex _mScenes;
    std::vector<std::unique_ptr<Package>> packages;
    std::unordered_map<std::string,const Scene*> sceneMap;
    using SceneNameIndex=std::unordered_map<std::string,const Scene*,std::hash<std::string_view>>;
    std::optional<SceneNameIndex> scenesByName;
    void build() {
''' + name_build + r'''
    }
    const Scene* GetSceneByName(const RE::BSFixedString&) const;
};
''' + function(library,"const Animation::Scene* Library::GetSceneByName(") + r'''
void namesTest() {
    Library lib;
    auto append=[&](std::string id,std::string name){
        auto sc=std::make_unique<Scene>(Scene{std::move(id),std::move(name)});
        const auto result=sc.get();
        lib.sceneMap[result->id]=result;
        lib.packages.back()->scenes.push_back(std::move(sc));
        return result;
    };
    lib.packages.emplace_back(std::make_unique<Package>());
    auto first=append("same","Duplicate");
    auto empty=append("empty","");
    lib.packages.emplace_back(std::make_unique<Package>());
    auto other=append("same","Other");
    append("third","Duplicate");
    auto check=[&]{
        assert(lib.GetSceneByName("Duplicate")==first && lib.GetSceneByName("Other")==other);
        assert(lib.GetSceneByName("")==empty && !lib.GetSceneByName("missing"));
    };
    check();lib.build();check();lib.scenesByName.reset();check();
}
int main(){keysTest();namesTest();std::puts("PASS: old hash encoding, indexed lookup, first duplicate name, empty, miss, fallback");}
'''

with tempfile.TemporaryDirectory(prefix="pplus-registry-index-") as tmp:
    path = Path(tmp)
    src = path / "index.cpp"
    src.write_text(code, encoding="utf-8")
    exe = path / ("index.exe" if os.name == "nt" else "index")
    compiler = os.environ.get("CXX") or ("cl" if shutil.which("cl") else "g++")
    ms = Path(compiler).stem.lower() in ("cl", "clang-cl")
    opts = ["/nologo", "/O2", "/EHsc", "/std:c++latest", "/Fe:"+str(exe)] if ms else ["-std=c++23", "-O2", "-o", str(exe)]
    subprocess.run([compiler, *opts, str(src)], cwd=path, check=True)
    subprocess.run([str(exe)], cwd=path, check=True, timeout=30)
