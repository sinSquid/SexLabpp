"""Exercise the production registry save/load entries with the actual yaml-cpp library on Windows."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile


root = Path(__file__).resolve().parents[1]
source = (root / 'src/Registry/Library_SaveLoad.cpp').read_text(encoding='utf-8-sig')


def function(signature, text=source):
    start = text.index(signature)
    end = text.index('{', start)
    depth = 1
    while depth:
        end += 1
        depth += (text[end] == '{') - (text[end] == '}')
    return text[start:end + 1]


code = r'''
#define NOMINMAX
#define YAML_CPP_STATIC_DEFINE
#include <Windows.h>
#include <yaml-cpp/yaml.h>
#include <atomic>
#include <algorithm>
#include <array>
#include <functional>
#include <memory>
#include <string_view>
#include <vector>
#include <cassert>
#include <filesystem>
#include <format>
#include <fstream>
#include <map>
#include <mutex>
#include <optional>
#include <set>
#include <shared_mutex>
#include <string>
#include <system_error>
#include <utility>
#include <unordered_set>
#include <unordered_map>
namespace fs = std::filesystem;
namespace logger {
    template <class... Args> void info(Args&&...) {}
    template <class... Args> void warn(Args&&...) {}
    template <class... Args> void error(Args&&...) {}
}
namespace RE {
    using BSFixedString = std::string;
    struct ActorBase { bool IsUnique() const { return true; } };
    struct Actor {
        unsigned id;
        ActorBase base;
        ActorBase* GetActorBase() { return &base; }
    };
    struct TESForm {
        template <class T> static T* LookupByID(unsigned id) {
            static T actor{1};
            return id == 1 ? &actor : nullptr;
        }
    };
}
namespace Util {
    unsigned FormFromString(const std::string& actor) { return actor == "live" ? 1 : (actor == "earlier" ? 2 : 0); }
    std::string FormToString(const RE::Actor*) { return "live"; }
}
struct Scene {
    const auto& GetId() const {return id;}
    auto GetNumPositions() const {return positions.size();}
    std::string id;
    bool enabled{true};
    std::vector<int> positions{0, 1};
    bool privateScene{false};
    std::string tag{"tag"};
    mutable std::atomic<uint64_t> lastEditRevision{};
    auto GetLastEditRevision()const{return lastEditRevision.load();}
    bool IsPrivate() const { return privateScene; }
    bool IsEnabled() const { return enabled; }
    bool IsCompatibleTags(const struct TagDetails& tags) const;
    void Load(const YAML::Node& node) { enabled = node["enabled"].as<bool>(); }
    void Save(YAML::Node& node) const { node["enabled"] = enabled; }
};
struct TagDetails { const std::vector<std::string_view>& filter; };
bool Scene::IsCompatibleTags(const TagDetails& tags) const { return tags.filter.empty() || tag == tags.filter.front(); }
struct ActorFragment { static constexpr size_t MAX_ACTOR_COUNT = 5; };
namespace Registry { using Scene = ::Scene; }
struct AnimPackage {
    std::string name, hash;
    const auto& GetScenes() const {return scenes;}
    std::vector<std::unique_ptr<Scene>> scenes;
    mutable uint64_t editGeneration{1}, savedGeneration{0};
    const auto& GetName() const { return name; }
    const auto& GetHash() const { return hash; }
};
namespace Animation {using Scene=::Scene; using AnimPack=::AnimPackage;}
namespace Registry {namespace Animation=::Animation;}
struct Voice {
    std::string id;
    bool enabled{true};
    const std::string& GetId() const { return id; }
    void Load(const YAML::Node&);
    void Save(YAML::Node&) const;
};
struct Library {
    static inline fs::path SCENE_USER_CONFIG, VOICE_SETTING_PATH, VOICE_SETTINGS_CACHES_PATH;
    mutable std::shared_mutex _mScenes, _mVoice;
    uint64_t sceneEditRevision{};
    std::map<std::string, Scene*> sceneMap;
    mutable std::mutex _sceneSaveMutex;
    std::vector<std::unique_ptr<AnimPackage>> packages;
    std::map<const Scene*, const AnimPackage*> scenePackages;
    using SceneCountIndex = std::array<std::vector<const Scene*>, 6>;
    std::optional<SceneCountIndex> scenesByActorCount;
    void FinishSceneIndex();
    bool SaveScenes() const;
    void EditScene(const Scene*, const std::function<void(Scene*)>&);
    bool EditSceneIfChangedLocked(const Scene*, const std::function<bool(Scene*)>&);
    bool EditSceneIfChanged(const Scene*, const std::function<bool(Scene*)>&);
    std::optional<bool> EditSceneIfChanged(const std::string&, const std::function<bool(Scene*)>&);
    std::vector<const Scene*> GetByTags(int32_t,const std::vector<std::string_view>&) const;
    void FilterSceneIds(std::vector<std::string>&) const;
    std::vector<const Scene*> ResolveSceneIds(const std::vector<std::string>&,std::vector<std::string>&) const;
    std::map<std::string, Voice> voices;
    std::map<unsigned, const Voice*> savedVoices;
    std::set<std::string> removedVoiceCacheKeys;
    void InitializeSceneSettings();
    void InitializeVoiceSettings();
    void InitializeVoiceCache();
    bool SaveVoices() const;
};
'''

yaml_io = (root / 'src/Util/RegistryYaml.cpp').read_text(encoding='utf-8-sig')
for signature in ('fs::path RegistryIOPath(', 'std::string RegistryPathLabel(',
                  'std::optional<YAML::Node> ReadRegistryYaml(', 'bool SaveRegistryYaml('):
    extracted = function(signature, yaml_io)
    code += '\n' + extracted.replace('bool a_validateEntireFile)', 'bool a_validateEntireFile = false)')

code += 'namespace Util {' + function('fs::path RegistrySettingsPath(', yaml_io) + '}'
code += function('struct SceneSettingsPathLess') + ';'
code += function('fs::path PackageSettingsPath(')

for signature in (
    'template <class Job>\n        void RunRegistryJob',
    'void Library::InitializeSceneSettings(', 'void Library::InitializeVoiceSettings(',
    'void Library::InitializeVoiceCache(', 'bool Library::SaveVoices(',
):
    code += '\n' + function(signature)

library_source = (root/'src/Registry/Library.cpp').read_text(encoding='utf-8-sig')
for signature in ('void Library::EditScene(const Registry::Animation::Scene*', 'std::optional<bool> Library::EditSceneIfChanged(',
                  'bool Library::EditSceneIfChanged(const Registry::Animation::Scene*', 'bool Library::EditSceneIfChangedLocked(',
                  'void Library::FilterSceneIds(',
                  'std::vector<const Animation::Scene*> Library::ResolveSceneIds(', 'std::vector<const Animation::Scene*> Library::GetByTags('):
    code += function(signature, library_source)

code += r'''
std::function<void()> afterSnapshot;
size_t writes = 0;
bool failWrite = false;
bool writeSnapshot(const fs::path& path, const YAML::Node& data) {
    ++writes;
    if (afterSnapshot) afterSnapshot();
    return !failWrite && SaveRegistryYaml(path,data);
}
template<class Items,class Job>void RunPackageJobs(const Items& items,Job job,size_t) {
    for (auto&& item : items) job(item);
}
'''
code += function('bool Library::SaveScenes(').replace('SaveRegistryYaml(path, data)', 'writeSnapshot(path, data)')
chunk = source[source.index('            SceneCountIndex index;'):source.index('        });',source.index('            SceneCountIndex index;'))]
code += 'void Library::FinishSceneIndex() {' + chunk + '}'

voice_source = (root / 'src/Registry/Define/Voice.cpp').read_text(encoding='utf-8-sig')
for signature in ('void Voice::Load(', 'void Voice::Save('):
    code += '\n' + function(signature, voice_source)

settings_source = (root / 'src/UserData/Settings.cpp').read_text(encoding='utf-8-sig')
code += r'''
namespace Util { using ::ReadRegistryYaml; }
struct Settings {
    static inline fs::path YAMLPATH{"mcm.yaml"};
    static inline bool _canSaveYaml{};
    static inline int first{}, last{};
    static inline std::vector<int> array{1, 2};
    template<class T> static T Read(const T& value) { return value; }
    static void InitializeYAML();
};
'''
code += settings_source[settings_source.index('template <typename T>'):settings_source.index('void Settings::InitializeINI()')].replace(
    '#include "mcm.def"', 'MCM_SETTING(first, 0)\nMCM_SETTING(array, {})\nMCM_SETTING(last, 0)')

code += r'''
void testSceneRoundtrip(const fs::path& directory) {
    Library library;
    Library::SCENE_USER_CONFIG = directory;
    Scene scene{"scene"};
    Scene invalid{"invalid"};
    library.sceneMap.emplace(invalid.id, &invalid);
    library.sceneMap.emplace(scene.id, &scene);
    const auto file = directory / (std::wstring(246, L'a') + L".yaml");
    const auto other = directory / L"\u4E2D\u6587.yaml";
    YAML::Node settings;
    settings[invalid.id]["enabled"] = "broken";
    settings[scene.id]["enabled"] = false;
    assert(SaveRegistryYaml(file, settings));
    library.InitializeSceneSettings();
    assert(!scene.enabled);
    assert(fs::remove(RegistryIOPath(file)));
    scene.enabled = true;
    assert(SaveRegistryYaml(other, settings));
    library.InitializeSceneSettings();
    assert(!scene.enabled);
}

std::string readBytes(const fs::path& file) {
    std::ifstream input(RegistryIOPath(file), std::ios::binary);
    return {std::istreambuf_iterator<char>{input}, {}};
}

void writeBytes(const fs::path& file, std::string_view bytes) {
    std::ofstream output(RegistryIOPath(file), std::ios::binary);
    output << bytes;
    output.close();
    assert(output);
}

void testDuplicateIdsAcrossSettingsFiles(const fs::path& directory) {
    Library lib;
    lib.SCENE_USER_CONFIG = directory;
    auto add = [&](const std::string& name) {
        auto package=std::make_unique<AnimPackage>();
        package->name=name; package->hash="h";
        auto scene=std::make_unique<Scene>(); scene->id="same_id";
        auto* ptr=scene.get();
        lib.scenePackages[ptr]=package.get();
        lib.sceneMap[ptr->id]=ptr;
        package->scenes.push_back(std::move(scene));
        lib.packages.push_back(std::move(package));
        return ptr;
    };
    auto* shadowed=add("Z");
    auto* winner=add("A");
    assert(lib.SaveScenes());
    assert(lib.EditSceneIfChanged(winner,[](Scene* s){s->enabled=false;return true;}));
    assert(lib.SaveScenes());
    shadowed->enabled=false;
    winner->enabled=true;
    lib.InitializeSceneSettings();
    assert(shadowed->enabled && !winner->enabled);

    // Older packs may supply overrides in standalone YAML or in another package's file.
    fs::remove(directory/"A_h.yaml");
    fs::remove(directory/"Z_h.yaml");
    writeBytes(directory/"custom.yml","same_id: {enabled: true}");
    lib.InitializeSceneSettings();
    assert(winner->enabled);
    fs::remove(directory/"custom.yml");
    auto* other=add("other"); other->id="other_id";
    lib.sceneMap["same_id"]=winner;
    lib.sceneMap[other->id]=other;
    writeBytes(directory/"OTHER_h.yaml","same_id: {enabled: false}");
    lib.InitializeSceneSettings();
    assert(!winner->enabled && shadowed->enabled);
    assert(winner->lastEditRevision.load()==lib.sceneEditRevision);
    assert(shadowed->lastEditRevision.load()<lib.sceneEditRevision);
}

void testIncrementalScenes(const fs::path& directory) {
    Library::SCENE_USER_CONFIG = directory;
    Library library;
    auto add = [&](std::string name, std::string id, size_t actors) {
        auto package = std::make_unique<AnimPackage>();
        package->name = std::move(name); package->hash = "h";
        auto scene = std::make_unique<Scene>();
        scene->id = std::move(id);
        scene->positions.resize(actors);
        auto* ptr = scene.get();
        auto* pkg = package.get();
        package->scenes.push_back(std::move(scene));
        library.packages.push_back(std::move(package));
        library.sceneMap[ptr->id] = ptr;
        library.scenePackages[ptr] = pkg;
        return ptr;
    };
    auto* old = add("same","x",1);
    auto* winner = add("SAME","x",2);
    auto* unique = add("same","b",2);
    auto* other = add("other","z",1);
    const auto groupFile = directory/"same_h.yaml";
    auto checkIndices = [&] {
        assert((library.GetByTags(2,{"tag"})==std::vector<const Scene*>{unique,winner}));
        assert((library.GetByTags(1,{})==std::vector<const Scene*>{other}));
        assert(library.GetByTags(-1,{}).empty() && library.GetByTags(6,{}).empty());
        assert(library.GetByTags(2,{"missing"}).empty());
        std::vector<std::string> ids{"x","bad","b","x","bad2"}, missing;
        assert((library.ResolveSceneIds(ids,missing)==std::vector<const Scene*>{winner,unique,winner}));
        assert((missing==std::vector<std::string>{"bad","bad2"}));
        library.FilterSceneIds(ids);
        assert((ids==std::vector<std::string>{"x","b","x"}));
    };
    checkIndices();
    library.FinishSceneIndex();
    checkIndices();
    old->enabled=false;
    assert(library.SaveScenes() && writes==2);
    assert(ReadRegistryYaml(groupFile).value()["x"]["enabled"].as<bool>());
    assert(library.SaveScenes() && writes==2);
    const auto unchangedRevision = winner->lastEditRevision.load();
    library.EditScene(unique,[](Scene* s){s->enabled=false;});
    assert(unique->lastEditRevision.load()==library.sceneEditRevision);
    assert(winner->lastEditRevision.load()==unchangedRevision);
    assert((library.GetByTags(2,{"tag"})==std::vector<const Scene*>{winner}));
    afterSnapshot=[&]{library.EditScene(unique,[](Scene* s){s->enabled=true;});};
    assert(library.SaveScenes() && writes==3);
    assert(!ReadRegistryYaml(groupFile).value()["b"]["enabled"].as<bool>());
    afterSnapshot={};
    assert(library.SaveScenes() && writes==4);
    assert(ReadRegistryYaml(groupFile).value()["b"]["enabled"].as<bool>());
    assert(fs::remove(groupFile));
    failWrite=true;
    assert(!library.SaveScenes() && writes==5);
    failWrite=false;
    assert(library.SaveScenes() && writes==6 && fs::is_regular_file(groupFile));
    library.EditScene(other,[](Scene* s){s->privateScene=true;});
    assert(library.GetByTags(1,{}).empty());
    failWrite=true;
    assert(!library.SaveScenes() && writes==7);
    failWrite=false;
    assert(library.SaveScenes() && writes==8);
    assert(library.SaveScenes() && writes==8);
    const auto keepEnabled=[](Scene* s){if(s->enabled)return false;s->enabled=true;return true;};
    assert(!library.EditSceneIfChanged("absent",keepEnabled).has_value());
    const auto revision=library.sceneEditRevision;
    const auto beforeNoOp=library.sceneMap.at("b")->GetLastEditRevision();
    assert(library.EditSceneIfChanged("b",keepEnabled)==false);
    assert(library.sceneEditRevision==revision && library.sceneMap.at("b")->GetLastEditRevision()==beforeNoOp);
    assert(library.SaveScenes() && writes==8);
    assert(library.EditSceneIfChanged("b",[](Scene* s){s->enabled=false;return true;})==true);
    failWrite=true;
    assert(!library.SaveScenes() && writes==9);
    failWrite=false;
    assert(library.SaveScenes() && writes==10);
    try {
        library.EditSceneIfChanged("b",[](Scene* s)->bool{s->enabled=true;throw std::runtime_error("after write");});
        assert(false);
    } catch(const std::runtime_error&) {}
    assert(library.SaveScenes() && writes==11);
    assert(ReadRegistryYaml(groupFile).value()["b"]["enabled"].as<bool>());
    assert(library.SaveScenes() && writes==11);
    assert(!library.EditSceneIfChanged(unique,keepEnabled));
    assert(library.SaveScenes() && writes==11);
    assert(library.EditSceneIfChanged(unique, [](Scene* s) {s->enabled=false;return true;}));
    assert(library.SaveScenes() && writes==12);
}

void testVoiceRoundtrip(const fs::path& directory) {
    const auto settings = directory / "Voices.yaml";
    const auto cache = directory / "Voices_NPC.yaml";
    Library::VOICE_SETTING_PATH = settings;
    Library::VOICE_SETTINGS_CACHES_PATH = cache;
    Library library;
    library.voices.emplace("sample", Voice{"sample"});

    assert(!ReadRegistryYaml(settings) && !ReadRegistryYaml(cache));
    assert(library.SaveVoices());

    YAML::Node profiles, assignments;
    profiles["sample"] = false;
    profiles["future"] = true;
    assignments["live"] = "sample";
    assignments["unloaded"] = "sample";
    assert(SaveRegistryYaml(settings, profiles) && SaveRegistryYaml(cache, assignments));
    library.InitializeVoiceSettings();
    library.InitializeVoiceCache();
    assert(!library.voices.at("sample").enabled && library.savedVoices.at(1)->id == "sample");

    library.voices.at("sample").enabled = true;
    assert(library.SaveVoices());
    const auto updated = ReadRegistryYaml(settings).value();
    assert(updated["sample"].as<bool>());
    assert(updated["future"].as<bool>());
    assert(ReadRegistryYaml(cache).value()["unloaded"].as<std::string>() == "sample");

    const auto corrupt = std::string("sample: [unclosed");
    writeBytes(settings, corrupt);
    library.removedVoiceCacheKeys.insert("unloaded");
    assert(!library.SaveVoices());
    assert(readBytes(settings) == corrupt);
    assert(!ReadRegistryYaml(cache).value()["unloaded"].IsDefined());

    const std::string wrongVoice = "earlier: [invalid]\nsample: false\n";
    library.voices.emplace("earlier", Voice{"earlier"});
    writeBytes(settings, wrongVoice);
    library.InitializeVoiceSettings();
    assert(!library.voices.at("sample").enabled);
    assert(!library.SaveVoices() && readBytes(settings) == wrongVoice);

    for (const std::string_view multiple : {"sample: false\n---\nunclosed: [value\n",
                                            "sample: false\n---\nfuture: true\n"}) {
        writeBytes(settings, multiple);
        assert(!library.SaveVoices() && readBytes(settings) == multiple);
    }
    const std::string multipleAssignments = "live: sample\n---\nother: sample\n";
    writeBytes(cache, multipleAssignments);
    assert(SaveRegistryYaml(settings, profiles));
    assert(!library.SaveVoices() && readBytes(cache) == multipleAssignments);

    writeBytes(cache, "earlier: [invalid]\nlive: sample\n");
    library.savedVoices.clear();
    library.InitializeVoiceCache();
    assert(!library.savedVoices.contains(2) && library.savedVoices.at(1)->id == "sample");
    assert(library.SaveVoices());
    assert(ReadRegistryYaml(cache).value()["earlier"].IsSequence());

    library.voices.at("sample").enabled = true;
    assert(SaveRegistryYaml(settings, profiles));
    const auto native = RegistryIOPath(cache);
    const auto original = readBytes(cache);
    HANDLE handle = CreateFileW(native.c_str(), GENERIC_READ, 0, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    assert(handle != INVALID_HANDLE_VALUE);
    assert(!library.SaveVoices());
    assert(CloseHandle(handle));
    assert(readBytes(cache) == original);
    assert(ReadRegistryYaml(settings).value()["sample"].as<bool>());
}

int main() {
    Settings::InitializeYAML();
    assert(Settings::_canSaveYaml);
    writeBytes(Settings::YAMLPATH, "first: broken\narray: [9]\nlast: 37\n");
    Settings::InitializeYAML();
    assert(!Settings::_canSaveYaml && Settings::first == 0 && Settings::last == 37);
    assert((Settings::array == std::vector<int>{1, 2}));
    writeBytes(Settings::YAMLPATH, "first: 7\narray: [4, 5]\nlast: 8\n");
    Settings::InitializeYAML();
    assert(Settings::_canSaveYaml && Settings::first == 7 && Settings::last == 8);
    assert((Settings::array == std::vector<int>{4, 5}));
    const auto sceneDir = fs::path("scenes");
    testSceneRoundtrip(sceneDir);
    testIncrementalScenes(sceneDir/"incremental");
    testDuplicateIdsAcrossSettingsFiles(sceneDir/"duplicates");
    const auto voiceDir = fs::path("voice") / std::string(90, 'a') / std::string(90, 'b') / std::string(90, 'c');
    assert(fs::absolute(voiceDir).native().size() >= MAX_PATH);
    testSceneRoundtrip(voiceDir / "scenes");
    testVoiceRoundtrip(voiceDir);
}
'''

if override := os.environ.get('YAML_CPP_ROOT'):
    packages = [Path(override)]
else:
    local_cache = root.parent / (root.name + '-build-tools') / 'XmakePackages' / 'y' / 'yaml-cpp'
    packages = sorted(local_cache.glob('*/*'))
package = next((item for item in packages if (item / 'lib/yaml-cpp.lib').is_file()), None)
if package is None or not (package / 'include/yaml-cpp/yaml.h').is_file():
    raise SystemExit('Set YAML_CPP_ROOT to the installed static yaml-cpp package.')

with tempfile.TemporaryDirectory(prefix='registry-yaml-') as directory:
    path = Path(directory)
    cpp = path / 'registry_yaml.cpp'
    exe = path / 'registry_yaml.exe'
    try:
        cpp.write_text(code, encoding='utf-8')
        subprocess.run([os.environ.get('CXX', 'cl'), '/nologo', '/std:c++latest', '/EHsc', '/utf-8', '/MD',
                        '/D_ITERATOR_DEBUG_LEVEL=0', '/I' + str(package / 'include'), str(cpp),
                        str(package / 'lib/yaml-cpp.lib'), '/Fe:' + str(exe)], cwd=path, check=True)
        subprocess.run([str(exe)], cwd=path, check=True)
    finally:
        # TemporaryDirectory created this exact directory. Use the extended form to clean its long files.
        shutil.rmtree('\\\\?\\' + str(path), ignore_errors=False)

print('Production scene reload and voice merge passed for long paths, Unicode names, missing, malformed and locked files.')
