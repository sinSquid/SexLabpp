"""MSVC harness for the reviewed startup and YAML save failure paths."""

import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def function(path, signature):
    source = (ROOT / path).read_text(encoding='utf-8-sig')
    first = source.index(signature)
    pos = source.index('{', first)
    depth = 1
    while depth:
        pos += 1
        depth += (source[pos] == '{') - (source[pos] == '}')
    return source[first:pos + 1]


code = r'''
#define NOMINMAX
#include <Windows.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <filesystem>
#include <format>
#include <fstream>
#include <functional>
#include <optional>
#include <span>
#include <set>
#include <memory>
#include <mutex>
#include <ranges>
#include <shared_mutex>
#include <string>
#include <string_view>
#include <system_error>
#include <thread>
#include <unordered_map>
#include <vector>
namespace fs = std::filesystem;
namespace Util {
    std::vector<int> StringSplit(const std::string& s, const char*) { assert(s.empty()); return {}; }
}
namespace logger {
    template<class... Args> void debug(Args&&...) {}
    template<class... Args> void warn(Args&&...) {}
    template<class... Args> void error(Args&&...) {}
    template<class... Args> void info(Args&&...) {}
}
namespace YAML {
    struct Node { std::string text; };
    struct Emitter {
        std::ostream& output;
        explicit Emitter(std::ostream& stream) : output(stream) {}
        void operator<<(const Node& node) { output << node.text; }
        bool good() const { return true; }
        std::string GetLastError() const { return {}; }
    };
}
'''

registry = 'src/Registry/Library_SaveLoad.cpp'
code += function(registry, 'template <class Job>\n        void QueueRegistryJob')
code += '\n' + function(registry, 'template <class Items, class Job>\n        void RunPackageJobs')
code += '\n' + function(registry, 'template <class Job>\n        void RunRegistryJob')
code += '\n' + function('src/Util/RegistryYaml.cpp', 'fs::path RegistrySettingsPath(')
code += '\n' + function('src/Util/RegistryYaml.cpp', 'fs::path RegistryIOPath(')
code += '\n' + function('src/Util/RegistryYaml.cpp', 'std::string RegistryPathLabel(')
code += '\n' + function('src/Util/RegistryYaml.cpp', 'bool SaveRegistryYaml(')
code += r'''
namespace ThemeTest {
    constexpr auto THEME_PATH = "ui_theme.json";
    struct Data { int value{}; };
    Data data;
    bool loadComplete{};
    namespace glz {
        bool read_file_json(Data& value, const char* path, std::string&) {
            std::ifstream file(path);
            return !(file >> value.value);
        }
        const char* format_error(bool, const std::string&) { return "invalid"; }
    }
    namespace SKSE {
        struct Tasks {
            std::function<void()> callback;
            void AddTask(std::function<void()> task) { callback = std::move(task); }
        };
        Tasks* GetTaskInterface() { static Tasks tasks; return &tasks; }
    }
    namespace Util::AsyncIO {
        bool Submit(std::function<void()>) { return false; }
    }
'''
code += function('src/Thread/Interface/UI/Theme.cpp', 'void Load()')
code += r'''
    void test() {
        Load();
        assert(!loadComplete);
        SKSE::GetTaskInterface()->callback();
        assert(loadComplete && data.value == 0);
        std::ofstream(THEME_PATH) << 23;
        Load();
        assert(!loadComplete);
        SKSE::GetTaskInterface()->callback();
        assert(loadComplete && data.value == 23);
        std::ofstream(THEME_PATH) << "invalid";
        Load();
        SKSE::GetTaskInterface()->callback();
        assert(!loadComplete && data.value == 23);
    }
}
'''
code += r'''
struct InlineJob {
    int& calls;
    explicit InlineJob(int& n) : calls(n) {}
    InlineJob(const InlineJob& rhs) : calls(rhs.calls) {
        throw std::system_error(std::make_error_code(std::errc::resource_unavailable_try_again));
    }
    InlineJob(InlineJob&&) = default;
    void operator()() const { ++calls; }
};

namespace RE {
    struct TESQuest {};
    struct BSSpinLockGuard { explicit BSSpinLockGuard(int&) {} };
    struct GraphNode { virtual ~GraphNode() = default; };
    struct hkbClipGenerator : GraphNode {
        hkbClipGenerator() = default;
        hkbClipGenerator(float speed, hkbClipGenerator* control) : playbackSpeed(speed), animationControl(control) {}
        float playbackSpeed{1.0f},startTime{},localTime{},time{};
        hkbClipGenerator* animationControl{};
    };
    struct BSSynchronizedClipGenerator : GraphNode {
        explicit BSSynchronizedClipGenerator(hkbClipGenerator* clip) : clipGenerator(clip) {}
        hkbClipGenerator* clipGenerator;
    };
    struct hkbNodeInfo { GraphNode* nodeClone; };
    template<class T> using hkArray = std::vector<T>;
    using NodeList=hkArray<hkbNodeInfo>;
    struct BehaviorGraph { hkArray<hkbNodeInfo>* activeNodes{}; };
    struct BShkbAnimationGraph { BehaviorGraph* behaviorGraph{}; };
    struct BSAnimationGraphManager {
        struct RuntimeData { size_t activeGraph{}; int updateLock{}; } runtime;
        std::vector<std::unique_ptr<BShkbAnimationGraph>> graphs;
        RuntimeData& GetRuntimeData() { return runtime; }
    };
    using BSAnimationGraphManagerPtr = std::shared_ptr<BSAnimationGraphManager>;
    struct Actor {
        BSAnimationGraphManagerPtr manager;
        bool GetAnimationGraphManager(BSAnimationGraphManagerPtr& out) const { out = manager; return bool(out); }
        const char* GetDisplayFullName() const { return "Actor"; }
        unsigned GetFormID() const { return 1; }
    };
}
template<class T> T skyrim_cast(RE::GraphNode* source) { return dynamic_cast<T>(source); }
namespace Interface {
    struct FurnSelectMenu {
        struct Item { int value; };
        RE::TESQuest* _linkedThread{};
        uint64_t _ticket{};
        std::mutex _mutex;
        std::vector<Item> _items;
        bool registered{}, visible{};
        static FurnSelectMenu& GetSingleton() { static FurnSelectMenu menu; return menu; }
        void Show() { visible = registered; }
        void Hide() { visible = false; }
        bool IsVisible() const { return visible; }
        bool Open(RE::TESQuest*, uint64_t, std::vector<Item>);
        void Close(RE::TESQuest*, uint64_t);
    };
}
namespace Registry {
    struct ActorFragment {
        RE::Actor* actor;
        RE::Actor* GetActor() const { return actor; }
        bool IsSubmissive() const { return true; }
    };
    struct Scene {
        const char* id;
        const char* GetId() const { return id; }
        bool HasAssignment(const std::vector<ActorFragment>& p) const {return !FindAssignments(p,true).empty();}
        const char* name{"test"};
        int score{};
        bool needsFurniture{};
        bool RequiresFurniture() const { return needsFurniture; }
        bool IsCompatibleFurniture(int) const { return true; }
        std::vector<int> FindAssignments(const std::vector<ActorFragment>& p, bool) const {
            assert(p.size() == 1 && p.front().actor);
            return score >= 145 ? std::vector{1} : std::vector<int>{};
        }
    };
    struct Library {
        std::vector<const Scene*> first, second;
        void FilterSceneTags(std::vector<const Scene*>&,int) const {assert(false);}
        std::vector<const Scene*> LookupScenesMatching(const std::vector<RE::Actor*>&,int,
            const std::vector<RE::Actor*>&,const std::vector<int>&)const {assert(false);return {};}
        static Library* GetSingleton() { static Library library; return &library; }
        std::vector<const Scene*> LookupScenes(const std::vector<RE::Actor*>& actors,
            const std::vector<int>&, const std::vector<RE::Actor*>& subs) const {
            assert(actors.size() == 1);
            return subs.empty() ? second : first;
        }
    };
}
namespace Random {
    template<class T> auto draw(const T& entries) { assert(!entries.empty()); return entries.front(); }
}

size_t SceneGraphIndex(RE::Actor*,size_t active){return active;}
struct Instance {
    enum SceneType { Primary, LeadIn, Custom, Total };
    enum class FurniturePreference { Disallow, Allow };
    using SceneMapping = std::array<std::vector<const Registry::Scene*>, Total>;
    struct SetupRequest { uint64_t ticket; int revision; };
    static inline std::recursive_mutex _mSetup;
    static inline std::shared_mutex _mInstances;
    static inline std::unordered_map<RE::TESQuest*, SetupRequest> setupRequests;
    static inline std::vector<std::unique_ptr<Instance>> pendingInstances, instances;
    static inline int resultCalls{};
    RE::TESQuest* linkedQst{};
    uint64_t setupTicket{};
    SceneMapping scenes;
    std::optional<int> sceneQuery;
    std::string sceneQueryTags;
    std::set<std::string> requestedSceneIDs;
    struct Position { Registry::ActorFragment data; bool playbackSpeedPending{}; };
    std::vector<Position> positions;
    float animationPlaybackSpeed{1.0f};
    bool speedRetryPending{};
    struct ActiveClip { const RE::hkbClipGenerator* generator; std::string animationName; float localTime, weight; int32_t nodeIndex{}; };
    struct PendingAnimation {
        RE::Actor* actor;
        std::vector<ActiveClip> previousClips, observedClips, currentClips;
        const RE::hkbClipGenerator* observedGenerator{};
        int32_t observedNode{};
        bool playbackHeld{};
    };
    std::vector<PendingAnimation> pendingAnimations;
    bool ReleaseAnimations();
    std::vector<ActiveClip> sample;
    bool graphAvailable{true};
    bool GetActiveClips(RE::Actor*, std::vector<ActiveClip>& out) {
        if (!graphAvailable) return false;
        out=sample;
        return true;
    }
    bool HoldAnimation(PendingAnimation& pending) { return pending.playbackHeld=true; }
    void CheckPlaybackProgress(PendingAnimation&);
    struct Center {
        struct Offset { int type{}; } offset;
        RE::Actor actor;
        RE::Actor* GetRef() { return &actor; }
    } center;
    bool activationAccepted{};
    bool SetActiveScene(const Registry::Scene*) { return activationAccepted; }
    static bool IsCurrentSetup(RE::TESQuest*, uint64_t, int) { return true; }
    static bool DispatchContinueSetup(RE::TESQuest*, bool result, int) {
        assert(!result);
        ++resultCalls;
        return false;
    }
    static bool HasSetupRequest(RE::TESQuest*, int);
    static void FailSetup(RE::TESQuest*, uint64_t, int);
    static auto LockState() { return std::unique_lock{_mSetup}; }
    std::vector<Registry::ActorFragment> InitializeScenes(const SceneMapping&, FurniturePreference);
    void FinalizeInstanceMake();
    void SetAnimationPlaybackSpeed(float);
};
'''

for path, signature in (
    ('src/Thread/Thread.cpp', 'bool Instance::HasSetupRequest('),
    ('src/Thread/Thread.cpp', 'void Instance::FailSetup('),
    ('src/Thread/ThreadCtor.cpp', 'std::vector<Registry::ActorFragment> Instance::InitializeScenes('),
    ('src/Thread/ThreadCtor.cpp', 'void Instance::FinalizeInstanceMake('),
    ('src/Thread/ThreadAnimation.cpp', 'RE::hkbClipGenerator* GetNodeClip('),
    ('src/Thread/ThreadAnimation.cpp', 'RE::hkbClipGenerator* FindObservedClip('),
    ('src/Thread/ThreadAnimation.cpp', 'bool Instance::ReleaseAnimations('),
    ('src/Thread/ThreadAnimation.cpp', 'void Instance::SetAnimationPlaybackSpeed('),
    ('src/Thread/ThreadAnimation.cpp', 'void Instance::CheckPlaybackProgress('),
):
    code += '\n' + function(path, signature)

menu = 'src/Thread/Interface/FurnSelectMenu.cpp'
code += '\nnamespace Interface {\n' + function(menu, 'bool FurnSelectMenu::Open(')
code += '\n' + function(menu, 'void FurnSelectMenu::Close(') + '\n}\n'

code += r'''
void testWorkerFallback() {
    std::atomic<int> background{};
    int first{}, middle{};
    std::vector<std::jthread> workers;
    QueueRegistryJob(workers, InlineJob{first});
    QueueRegistryJob(workers, [&] { ++background; });
    QueueRegistryJob(workers, InlineJob{middle});
    QueueRegistryJob(workers, [&] { ++background; });
    for (auto& worker : workers) worker.join();
    assert(first == 1 && middle == 1 && background == 2);

    const std::vector<int> entries{0, 1, 2, 3, 4, 5, 6, 7};
    std::array<std::atomic<int>, 8> visits{};
    std::atomic<int> running{}, peak{};
    RunPackageJobs(entries, [&](int index) {
        const int active = ++running;
        int previous = peak;
        while (previous < active && !peak.compare_exchange_weak(previous, active)) {}
        ++visits[index];
        std::this_thread::yield();
        --running;
    }, 2);
    assert(peak >= 1 && peak <= 2 && running == 0);
    for (auto& visit : visits) assert(visit == 1);
}

void testGuardedLoader() {
    unsigned finished{};
    RunRegistryJob("Missing directory", [&] {
        fs::directory_iterator missing{L"missing-fixture-directory"};
        ++finished;
    });
    assert(finished == 0);
    RunRegistryJob("Subsequent loader", [&] { ++finished; });
    assert(finished == 1);
}

std::string load(const fs::path& path) {
    std::ifstream input(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(input), {}};
}

void testYamlReplacement() {
    const fs::path file = L"test-output\\settings.yaml";
    assert(SaveRegistryYaml(file, YAML::Node{"old"}));
    const HANDLE reader = CreateFileW(file.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
                                      OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    assert(reader != INVALID_HANDLE_VALUE);
    assert(!SaveRegistryYaml(file, YAML::Node{"changed"}));
    assert(load(file) == "old");
    assert(std::distance(fs::directory_iterator(file.parent_path()), fs::directory_iterator{}) == 1);
    assert(CloseHandle(reader));
    assert(SaveRegistryYaml(file, YAML::Node{"new"}));
    assert(load(file) == "new");
    assert(!SaveRegistryYaml(file / "not-a-directory.yaml", YAML::Node{"bad"}));
    assert(load(file) == "new");
}

void testSceneSettingsFilename() {
    const fs::path directory = L"test-output";
    const std::string filename = "Test Pack_ABCD.yaml";
    assert(RegistrySettingsPath(directory, filename) == directory / filename);
    const std::vector<std::string> invalid = {
        R"(C:\fixture.yaml)", R"(\fixture.yaml)", R"(..\fixture.yaml)",
        "sub/fixture.yaml", "fixture:stream.yaml", std::string("fixture\0.yaml", 13)
    };
    for (const auto& candidate : invalid) {
        bool rejected{};
        try { (void)RegistrySettingsPath(directory, candidate); }
        catch (const std::invalid_argument&) { rejected = true; }
        assert(rejected);
    }

    // Feed the save function an ordinary path. Only the test's read and cleanup explicitly use the prefix.
    const auto longFile = RegistrySettingsPath(directory, std::string(246, 'a') + ".yaml");
    const fs::path fileOnDisk{LR"(\\?\)" + fs::absolute(longFile).native()};
    const bool first = SaveRegistryYaml(longFile, YAML::Node{"first"});
    const bool second = SaveRegistryYaml(longFile, YAML::Node{"second"});
    const auto result = load(fileOnDisk);
    fs::remove(fileOnDisk);
    assert(first && second && result == "second");
}

void testTicketRollback() {
    RE::TESQuest quest, other;
    Instance::setupRequests.emplace(&quest, Instance::SetupRequest{2, 9});
    Instance::setupRequests.emplace(&other, Instance::SetupRequest{3, 9});
    auto& menu = Interface::FurnSelectMenu::GetSingleton();
    assert(!menu.Open(&quest, 2, {{2}}) && !menu._linkedThread);
    menu.registered = true;
    assert(menu.Open(&other, 3, {{3}}));
    assert(!menu.Open(&quest, 2, {{2}}) && menu._items.front().value == 3);
    for (uint64_t ticket : {1, 2}) {
        auto pending = std::make_unique<Instance>();
        pending->linkedQst = &quest;
        pending->setupTicket = ticket;
        Instance::pendingInstances.push_back(std::move(pending));
    }
    Instance::FailSetup(&quest, 1, 9);
    assert(Instance::pendingInstances.size() == 1 && Instance::pendingInstances.front()->setupTicket == 2);
    assert(Instance::HasSetupRequest(&quest, 9) && Instance::resultCalls == 0);
    Instance::FailSetup(&quest, 2, 9);
    assert(Instance::pendingInstances.empty() && !Instance::HasSetupRequest(&quest, 9));
    assert(Instance::resultCalls == 1 && menu._linkedThread == &other && Instance::HasSetupRequest(&other, 9));
    menu.Close(&other, 2);
    assert(menu.IsVisible());
    menu.Close(&other, 3);
    assert(!menu.IsVisible());
    Instance::setupRequests.clear();
}

void testSceneFallback() {
    Registry::Scene low{"low", "Low", 140}, furniture{"bed", "Bed", 150, true};
    Registry::Scene good{"good", "Good", 150};
    auto* library = Registry::Library::GetSingleton();
    RE::Actor actor;
    Instance instance;
    instance.positions.push_back({{&actor}});
    library->first = {&low, &furniture};
    library->second = {};
    instance.InitializeScenes({}, Instance::FurniturePreference::Disallow);
    assert(instance.scenes[Instance::Primary].empty());
    library->second = {&low, &good};
    instance.InitializeScenes({}, Instance::FurniturePreference::Disallow);
    assert(instance.scenes[Instance::Primary] == std::vector<const Registry::Scene*>{&good});
    bool rejected{};
    try { instance.FinalizeInstanceMake(); } catch (const std::runtime_error&) { rejected = true; }
    assert(rejected);
    instance.activationAccepted = true;
    instance.FinalizeInstanceMake();
}

void testPlaybackGraphBounds() {
    RE::Actor empty{std::make_shared<RE::BSAnimationGraphManager>()};
    RE::Actor pastEnd{std::make_shared<RE::BSAnimationGraphManager>()};
    pastEnd.manager->graphs.push_back(std::make_unique<RE::BShkbAnimationGraph>());
    pastEnd.manager->runtime.activeGraph = pastEnd.manager->graphs.size();
    RE::Actor ready{std::make_shared<RE::BSAnimationGraphManager>()};
    RE::hkbClipGenerator control, playing{1.0f, &control}, held;
    RE::hkArray<RE::hkbNodeInfo> nodes{{&playing}, {&held}};
    RE::BehaviorGraph behavior{&nodes};
    ready.manager->graphs.push_back(std::make_unique<RE::BShkbAnimationGraph>(&behavior));
    Instance instance;
    instance.positions = {{{&empty}}, {{&pastEnd}}, {{&ready}}};
    instance.pendingAnimations.push_back({&ready,{},{},{},&held,1,true});
    instance.SetAnimationPlaybackSpeed(1.75f);
    assert(playing.playbackSpeed == 1.75f && control.playbackSpeed == 1.75f);
    assert(held.playbackSpeed == 0.0f);
    assert(instance.positions[1].playbackSpeedPending && !instance.positions[2].playbackSpeedPending);

    RE::hkbClipGenerator recoveredDirect, recoveredControl, recovered{1.0f, &recoveredControl}, recoveredHeld;
    RE::BSSynchronizedClipGenerator wrapped{&recovered}, wrappedHeld{&recoveredHeld};
    RE::hkArray<RE::hkbNodeInfo> recoveredNodes{{&recoveredDirect}, {&wrapped}, {&wrappedHeld}};
    Instance::PendingAnimation observation{&pastEnd,{},{},{},&recovered,1,true};
    assert(FindObservedClip(recoveredNodes,observation)==&recovered);
    std::swap(recoveredNodes[1],recoveredNodes[2]);
    assert(FindObservedClip(recoveredNodes,observation)==&recovered);
    observation.observedNode=7;observation.observedGenerator=&recoveredDirect;
    assert(FindObservedClip(recoveredNodes,observation)==&recoveredDirect);
    observation.observedNode=0;observation.observedGenerator=&playing;
    assert(!FindObservedClip(recoveredNodes,observation));
    RE::BehaviorGraph recoveredBehavior{&recoveredNodes};
    pastEnd.manager->graphs.front()->behaviorGraph = &recoveredBehavior;
    pastEnd.manager->runtime.activeGraph = 0;
    instance.pendingAnimations.push_back({&pastEnd,{},{},{},&recoveredHeld,2,true});
    control.playbackSpeed = 1.5f;
    instance.SetAnimationPlaybackSpeed(1.75f);
    assert(recoveredDirect.playbackSpeed == 1.75f && recovered.playbackSpeed == 1.75f);
    assert(recoveredControl.playbackSpeed == 1.75f && recoveredHeld.playbackSpeed == 0.0f);
    assert(!instance.positions[1].playbackSpeedPending);
    assert(control.playbackSpeed == 1.5f && held.playbackSpeed == 0.0f);
    assert(instance.speedRetryPending);
    empty.manager=ready.manager;
    instance.SetAnimationPlaybackSpeed(1.75f);
    assert(!instance.speedRetryPending && control.playbackSpeed==1.75f);
    control.playbackSpeed=1.5f;
    instance.SetAnimationPlaybackSpeed(1.75f);
    assert(control.playbackSpeed==1.5f);
    assert(instance.ReleaseAnimations());
    assert(held.playbackSpeed==1.75f && recoveredHeld.playbackSpeed==1.75f);
    recoveredBehavior.activeNodes=nullptr;
    held.playbackSpeed=0;
    assert(!instance.ReleaseAnimations() && held.playbackSpeed==1.75f);
    recoveredBehavior.activeNodes=&recoveredNodes;
    wrappedHeld.clipGenerator=nullptr;
    assert(!instance.ReleaseAnimations());
    wrappedHeld.clipGenerator=&recoveredHeld;
    pastEnd.manager->runtime.activeGraph=1;
    assert(!instance.ReleaseAnimations());
    pastEnd.manager->runtime.activeGraph=0;
    assert(instance.ReleaseAnimations());
    pastEnd.manager.reset();
    assert(!instance.ReleaseAnimations());
    instance.pendingAnimations.clear();
    assert(!instance.ReleaseAnimations());
}

int main() {
    ThemeTest::test();
    Instance sync;
    RE::Actor actor;
    RE::hkbClipGenerator a,b;
    Instance::PendingAnimation pending{&actor};
    pending.previousClips={{&b,"same",0.02f,1.f}};
    sync.sample={{&a,"static",0.f,1.f},{&b,"same",0.01f,1.f}};
    sync.CheckPlaybackProgress(pending);
    assert(!pending.playbackHeld);
    sync.sample[1].localTime=0.03f;
    sync.CheckPlaybackProgress(pending);
    assert(pending.playbackHeld && pending.observedGenerator==&b);
    pending=Instance::PendingAnimation{&actor};
    sync.CheckPlaybackProgress(pending);
    sync.graphAvailable=false;
    sync.CheckPlaybackProgress(pending);
    sync.graphAvailable=true;
    sync.sample[1].localTime=1.f;
    sync.CheckPlaybackProgress(pending);
    assert(!pending.playbackHeld);
    sync.sample[1].localTime=1.1f;
    sync.CheckPlaybackProgress(pending);
    assert(pending.playbackHeld && pending.observedGenerator==&b);
    testWorkerFallback();
    testGuardedLoader();
    testYamlReplacement();
    testSceneSettingsFilename();
    testTicketRollback();
    testSceneFallback();
    testPlaybackGraphBounds();
}
'''

with tempfile.TemporaryDirectory(prefix='aligned-review-') as directory:
    path = Path(directory)
    source = path / 'regressions.cpp'
    binary = path / 'regressions.exe'
    source.write_text(code, encoding='utf-8')
    subprocess.run([os.environ.get('CXX', 'cl'), '/nologo', '/std:c++latest', '/EHsc', '/utf-8',
                    str(source), '/Fe:' + str(binary)], check=True, cwd=path)
    subprocess.run([str(binary)], check=True, cwd=path)

print('Worker fallback, loader exceptions, Windows YAML replacement and paths, ticket rollback, scene fallback and playback graph recovery passed.')
