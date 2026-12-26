"""Check native frame gates, delayed player restoration, and failed surface replacement."""
import shutil
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "src/Thread"
animation = (root / "ThreadAnimation.cpp").read_text(encoding="utf-8")
manager = (root / "Interaction/NiSurface/CollisionManager.cpp").read_text(encoding="utf-8")
hooks = (root / "Hooks.cpp").read_text(encoding="utf-8")


def function(source, signature):
    start = source.index(signature)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


# Only published active instances tick. All publication sites must advertise them under _mInstances.
for filename in ("Thread.cpp", "ThreadCtor.cpp"):
    file = (root / filename).read_text(encoding="utf-8")
    assert file.count("instances.emplace_back(std::move(instance));") == 1
    assert "instances.emplace_back(std::move(instance));\n" in file
    insert = file.split("instances.emplace_back(std::move(instance));", 1)[1]
    assert insert.lstrip().startswith("_needsFrameUpdate.store(true")
for suffix in ("Shaft", "Vaginal", "General"):
    method = "Detect" + suffix + "Interactions("
    assert manager.count(method) == 2
    assert "LockState()" not in function(manager, "void Scene::" + method)
frame = function(manager, "void Manager::OnFrameUpdate(")
assert frame.index("Instance::LockState()") < frame.index("scene->UpdateInteractions(")
assert "LockState()" not in function(manager, "void Scene::UpdateInteractions(")
assert manager.count("->UpdateInteractions(") == 1

code = r"""
#include <algorithm>
#include <atomic>
#include <cassert>
#include <chrono>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <shared_mutex>
#include <stdexcept>
#include <utility>
#include <vector>
namespace RE {
using FormID = unsigned;
struct Actor {};
struct TESQuest { FormID GetFormID() const {return 42;} };
struct BSTimer { float realTimeDelta = .5f; static BSTimer* GetSingleton(){static BSTimer t;return &t;} };
}
namespace Registry {struct Scene {bool fail=false;}; namespace Animation {using Scene = ::Registry::Scene;} }
namespace logger {void info(auto&&...){} void error(auto&&...){}}
namespace SKSE::stl {template<class F>struct scope_exit {F f;~scope_exit(){f();}};}
namespace Util {
inline int pauseReads=0;
inline bool paused=false;
bool IsGamePausedOrFrozen(){++pauseReads;return paused;}
}
struct PlayerControl{RE::TESQuest* owner;bool restoreRequested;};
std::optional<PlayerControl> playerWeaponControl;
int restored=0;
void ApplyPlayerWeaponRestore(){
    if(playerWeaponControl && playerWeaponControl->restoreRequested){
        playerWeaponControl.reset();++restored;
    }
}
struct Instance {
    static inline std::recursive_mutex guard;
    static inline int stateLocks=0;
    static auto LockState(){++stateLocks;return std::unique_lock{guard};}
    static inline std::atomic_bool _needsFrameUpdate{false};
    static inline std::shared_mutex _mInstances;
    static inline std::vector<Instance*> instances;
    float preparationElapsed=0, timer=0, animation=0;
    void UpdateFixedLengthTimer(float delta){timer+=delta;}
    void UpdatePendingAnimations(float delta){animation+=delta;}
    static void UpdateAnimations(float);
    static void RestorePlayerWeaponAfterEnding(RE::TESQuest*);
};
""" + function(animation, "void Instance::RestorePlayerWeaponAfterEnding(") + function(animation, "void Instance::UpdateAnimations(") + r"""
namespace Interface { struct SceneHUD {
    static SceneHUD& GetSingleton(){static SceneHUD h;return h;}
    RE::TESQuest quest;
    int clears=0,published=0;
    RE::TESQuest* GetLinkedThread(){return &quest;}
    bool draw=true;
    bool IsDebugNodeDrawEnabled(){return draw;}
    void DebugNodeDrawBeginFrame(){}
    void DebugNodeDrawClear(){++clears;}
    void DebugNodeDrawPublish(){++published;}
};}
namespace Thread::Interaction::NiSurface {
struct Scene {
    int frames=0;
    Scene(const std::vector<RE::Actor*>&,const Registry::Scene* def){if(def->fail)throw std::runtime_error("fail");}
    void UpdateInteractions(float,bool){++frames;}
};
struct Manager {
    static inline std::atomic_bool _hasScenes{false};
    static inline bool _drawingNodes=false;
    static inline std::mutex _mutex;
    static inline std::vector<std::pair<RE::FormID,std::shared_ptr<Scene>>> scenes;
    static std::shared_ptr<Scene> Register(RE::FormID,std::vector<RE::Actor*>,const Registry::Scene*) noexcept;
    static void Unregister(RE::FormID) noexcept;
    static void OnFrameUpdate(float);
};
""" + function(manager, "void Manager::OnFrameUpdate(") + function(manager, "std::shared_ptr<Scene> Manager::Register(") + function(manager, "void Manager::Unregister(") + r"""
}
namespace REL {
struct VariantID {int a,b,c;};
template<class T>struct Relocation{
    Relocation(VariantID){} float operator*() const{return .25f;}
};
}
struct Hook {
    static inline std::function<void()> original;
""" + function(hooks, "static void Thunk()") + r"""
};
int main(){
    using M=Thread::Interaction::NiSurface::Manager;
    RE::TESQuest q,other; int originals=0;
    Hook::original=[&]{++originals;};
    for(int i=0;i<120;++i)Hook::Thunk();
    assert(originals==120 && Instance::stateLocks==0 && Util::pauseReads==0);

    Instance inst;
    Instance::instances.push_back(&inst);Instance::_needsFrameUpdate.store(true);
    Registry::Scene good,bad{true};
    auto s=M::Register(42,{},&good);
    Hook::original=[&]{++originals; Util::paused=true;};
    Hook::Thunk();
    assert(inst.timer==.25f && inst.preparationElapsed==.5f && s->frames==0);
    Hook::original=[&]{++originals; Util::paused=false;};
    Hook::Thunk();
    assert(inst.timer==.25f && s->frames==1); // Unpaused inside original.

    auto& hud=Interface::SceneHUD::GetSingleton();
    const auto published=hud.published;
    hud.draw=false;
    M::OnFrameUpdate(.2f);
    M::OnFrameUpdate(.2f);
    assert(hud.clears==1 && hud.published==published && s->frames==3);
    hud.draw=true;
    M::OnFrameUpdate(.2f);
    assert(hud.published==published+1 && s->frames==4);
    hud.clears=0;
    assert(!M::Register(42,{},&bad));
    assert(!M::_hasScenes.load() && Interface::SceneHUD::GetSingleton().clears==1);
    auto first=M::Register(42,{},&good);
    auto second=M::Register(43,{},&good);
    assert(!M::Register(42,{},&bad));
    M::OnFrameUpdate(.2f);assert(second->frames==1 && first->frames==0);
    M::Unregister(43);
    assert(!M::_hasScenes.load() && Interface::SceneHUD::GetSingleton().clears==2);

    Instance::instances.clear();Instance::UpdateAnimations(.5f);
    assert(!Instance::_needsFrameUpdate.load());
    playerWeaponControl=PlayerControl{&q,false};
    Instance::RestorePlayerWeaponAfterEnding(&other);
    assert(!Instance::_needsFrameUpdate.load());
    Instance::RestorePlayerWeaponAfterEnding(&q);
    Util::paused=true;Instance::UpdateAnimations(.5f);
    assert(Instance::_needsFrameUpdate.load() && restored==0);
    Util::paused=false;Instance::UpdateAnimations(.5f);
    assert(!Instance::_needsFrameUpdate.load() && restored==1);
    auto locks=Instance::stateLocks, reads=Util::pauseReads;
    Hook::Thunk();
    assert(Instance::stateLocks==locks && Util::pauseReads==reads);
}
"""
with tempfile.TemporaryDirectory(prefix="pplus-idle-frame-") as temp:
    src = Path(temp)/"frame.cpp"
    src.write_text(code, encoding="utf-8")
    cl = shutil.which("cl")
    if not cl:
        raise SystemExit("Use a Visual Studio Developer PowerShell.")
    subprocess.run([cl, "/nologo", "/std:c++latest", "/EHsc", str(src)], cwd=temp, check=True)
    subprocess.run([str(src.with_suffix(".exe"))], cwd=temp, timeout=15, check=True)
print("PASS: idle hooks, live ticks, pause ordering, failed replacement, and delayed weapon restore")
