#include "Thread.h"

#include "Registry/Util/RayCast.h"
#include "Registry/Util/RayCast/ObjectBound.h"
#include "Registry/Util/RayCast/Offsets.h"
#include "Thread/Interface/FurnSelectMenu.h"
#include "Util/World.h"
#include <future>

namespace Thread
{
    Instance::Position::Position(RE::BGSRefAlias* alias, RE::Actor* actor, bool submissive, bool dominant) :
      alias(alias), data(actor, submissive)
    {
        const auto library = Registry::Library::GetSingleton();
        voice = library->GetVoice(actor, { "" });
        if (data.IsHuman()) {
            Registry::TagDetails tags{ submissive ? "Victim" : (dominant ? "Aggressor" : "") };
            expression = library->GetExpression(tags);
        } else {
            expression = nullptr;
        }
    }

    Instance::Instance(RE::TESQuest* a_linkedQst, const std::vector<RE::Actor*>& a_submissives, uint64_t a_ticket, int a_revision) :
      linkedQst(a_linkedQst), setupTicket(a_ticket), setupRevision(a_revision), center(nullptr), scenes({})
    {
        pendingCenterAct = InitializeReferences(a_submissives);
    }

    void Instance::FinalizeInstanceMake()
    {
        auto& priorityScenes = scenes[SceneType::Custom].empty() ? scenes[SceneType::Primary] : scenes[SceneType::Custom];
        const auto& centerTy = center.offset.type;
        for (auto&& sceneArr : scenes) {
            const auto removed = std::erase_if(sceneArr, [&](const auto& scene) {
                return !scene->IsCompatibleFurniture(centerTy);
            });
            if (sceneArr.begin() == priorityScenes.begin()) {
                if (sceneArr.empty())
                    throw std::runtime_error("No compatible scenes found for thread.");
                const auto centerName = center.GetRef()->GetDisplayFullName();
                const auto centerId = center.GetRef()->GetFormID();
                const auto totalScenes = sceneArr.size() + removed;
                logger::info("Thread validated. Center: {}, {:X}, Scenes: {}/{} scenes are compatible.", centerName, centerId, sceneArr.size(), totalScenes);
            }
        }
        const auto firstScene = Random::draw(scenes[SceneType::LeadIn].empty() ? priorityScenes : scenes[SceneType::LeadIn]);
        if (!SetActiveScene(firstScene)) {
            throw std::runtime_error("Failed to set active scene.");
        }
    }

    RE::Actor* Instance::InitializeReferences(const std::vector<RE::Actor*>& a_submissives)
    {
        RE::Actor* centerAct{ nullptr };
        {
            const RE::BSReadLockGuard lock{ linkedQst->aliasAccessLock };
            for (auto&& alias : linkedQst->aliases) {
                const auto aliasref = alias ? skyrim_cast<RE::BGSRefAlias*>(alias) : nullptr;
                if (!aliasref)
                    continue;
                if (alias->aliasName == CENTER_REF_NAME) {
                    center = { aliasref };
                } else if (const auto ref = aliasref->GetActorReference()) {
                    positions.emplace_back(aliasref, ref, std::ranges::contains(a_submissives, ref), !a_submissives.empty());
                    if (ref->IsPlayerRef() || !centerAct) {
                        centerAct = ref;
                    }
                }
            }
        }
        const auto centerId = center.GetRef() ? center.GetRef()->GetFormID() : 0;
        const auto centerName = center.GetRef() ? center.GetRef()->GetDisplayFullName() : "None";
        logger::info("Thread initialized. Center: {}, {:X}, Actors: {}.", centerName, centerId, positions.size());
        return centerAct;
    }

    std::vector<Registry::ActorFragment> Instance::InitializeScenes(const SceneMapping& a_scenes, FurniturePreference a_furniturepref)
    {
        logger::info("Initializing scenes: [{},{},{}].", a_scenes[SceneType::Primary].size(), a_scenes[SceneType::LeadIn].size(), a_scenes[SceneType::Custom].size());
        const auto fragments = positions | std::views::transform([](const auto& position) { return position.data; }) | std::ranges::to<std::vector>();
        for (size_t i = 0; i < SceneType::Total; i++) {
            std::vector<const Registry::Scene*> compatible;
            compatible.reserve(a_scenes[i].size());
            for (const auto* it : a_scenes[i]) {
                if (it->RequiresFurniture() && a_furniturepref == FurniturePreference::Disallow) {
                    logger::warn("Scene {}, {} requires furniture, but furniture is disallowed.", it->id, it->name);
                    continue;
                }
                if (!it->HasAssignment(fragments)) {
                    logger::warn("Scene {}, {} has no assignments.", it->id, it->name);
                    continue;
                }
                compatible.push_back(it);
            }
            scenes[i] = std::move(compatible);
            if (i == SceneType::Primary && scenes[i].empty()) {
                logger::warn("No primary scenes found for thread.");
                const auto lib = Registry::Library::GetSingleton();
                std::vector<RE::Actor*> pos, subm;
                pos.reserve(positions.size());
                for (const auto& position : positions) {
                    auto* actor = position.data.GetActor();
                    pos.push_back(actor);
                    if (position.data.IsSubmissive())
                        subm.push_back(actor);
                }
                do {
                    scenes[i] = lib->LookupScenes(pos, {}, subm);
                    std::erase_if(scenes[i], [&](const auto* scene) {
                        return (scene->RequiresFurniture() && a_furniturepref == FurniturePreference::Disallow) ||
                               !scene->HasAssignment(fragments);
                    });
                    if (!scenes[i].empty())
                        break;
                    if (subm.empty())
                        break;
                    subm.pop_back();
                } while (true);
            }
        }
        logger::info("Scenes initialized: [{},{},{}].", scenes[SceneType::Primary].size(), scenes[SceneType::LeadIn].size(), scenes[SceneType::Custom].size());
        return fragments;
    }

    std::vector<const Registry::Scene*>& Instance::InitializeCenter(RE::Actor* centerAct, FurniturePreference furniturePreference)
    {
        auto& prioScenes = scenes[SceneType::Custom].empty() ? scenes[SceneType::Primary] : scenes[SceneType::Custom];
        if (prioScenes.empty()) {
            throw std::runtime_error("No primary scenes found for thread.");
        }
        const auto sceneTypes = std::ranges::fold_left(prioScenes, REX::EnumSet{ Registry::FurnitureType::None }, [](auto&& acc, const auto& it) {
            return acc | it->GetFurnitureTypes();
        });
        FurnitureMapping furnitureMap;
        std::promise<bool> promise;
        auto future = promise.get_future();
        const auto selectionMethod = GetSelectionMethod(furniturePreference);
        SKSE::GetTaskInterface()->AddTask([&]() mutable {
            const std::lock_guard setupLock{ _mSetup };
            if (((bool (*)(void))Offsets::NotOnGameThread.address())()) {
                logger::error("Task is not on valid thread, this should never happen and can cause random CTD/freezes");
            }
            try {
                if (!IsCurrentSetup(linkedQst, setupTicket, setupRevision))
                    throw std::runtime_error("Thread setup was cancelled");
                if (center.GetRef() && InitializeFixedCenter(centerAct, prioScenes, sceneTypes)) {
                    logger::info("Using fixed center {:X} with offset {}.", center.GetRef()->GetFormID(), center.offset.type.ToString());
                } else if (sceneTypes == Registry::FurnitureType::None) {
                    logger::info("No Furniture scenes found in thread. Using actor {:X} as center.", centerAct->GetFormID());
                    center.SetReference(centerAct, {});
                } else if (selectionMethod == CenterSelection::Actor) {
                    logger::info("Using actor {:X} as center.", centerAct->GetFormID());
                    center.SetReference(centerAct, {});
                } else {
                    furnitureMap = GetUniqueFurnituesOfTypeInBound(centerAct, sceneTypes);
                    promise.set_value(false);
                    return;
                }
            } catch (...) {
                promise.set_exception(std::current_exception());
                return;
            }
            promise.set_value(true);
        });
        const bool selected = future.get();
        const std::lock_guard setupLock{ _mSetup };
        if (!IsCurrentSetup(linkedQst, setupTicket, setupRevision))
            throw std::runtime_error("Thread setup was cancelled");
        if (selected) {
            return prioScenes;
        } else if (furnitureMap.empty()) {
            logger::info("No furniture found in range. Using actor {:X} as center.", centerAct->GetFormID());
            center.SetReference(centerAct, {});
        } else if (selectionMethod == CenterSelection::SelectionMenu) {
            pendingFurnitureMap = std::move(furnitureMap);
            pendingCenterAct = centerAct;
            pendingQst = linkedQst;
        } else {
            const auto [ref, type] = furnitureMap.front();
            center.SetReference(ref, type);
            if (type.type.Is(Registry::FurnitureType::None)) {
                logger::info("Using actor {:X} as center.", centerAct->GetFormID());
            } else {
                logger::info("Using furniture {:X} with offset {} as center.", ref->GetFormID(), type.type.ToString());
            }
        }
        return prioScenes;
    }

    bool Instance::InitializeFixedCenter(RE::Actor* centerAct, std::vector<const Registry::Scene*>& prioScenes, REX::EnumSet<Registry::FurnitureType::Value> sceneTypes)
    {
        const auto& details = center.details = Registry::Library::GetSingleton()->GetFurnitureDetails(center.GetRef());
        if (((bool (*)(void))Offsets::NotOnGameThread.address())()) {
            logger::error("Initialize Fixed Center called on wrong thread, not executing!");
            return false;
        } else {
            auto inBounds = details ? details->GetClosestCoordinatesInBound(center.GetRef(), sceneTypes, centerAct) : std::vector<Registry::FurnitureOffset>{};

            for (auto i = inBounds.begin(); i < inBounds.end(); i++) {
                if (std::ranges::any_of(prioScenes, [type = i->type](const auto& scene) { return scene->IsCompatibleFurniture(type); })) {
                    center.offset = *i;
                    return true;
                }
            }
            if (std::ranges::any_of(prioScenes, [](const auto& scene) { return scene->IsCompatibleFurniture(Registry::FurnitureType::None); })) {
                center.offset = { Registry::FurnitureType::None, {} };
                return true;
            }
            logger::warn("Center reference {:X} is not compatible with any scene.", center.GetRef()->GetFormID());
            return false;
        }
    }

    Instance::CenterSelection Instance::GetSelectionMethod(FurniturePreference furniturePreference)
    {
        if (furniturePreference == FurniturePreference::Disallow) {
            return CenterSelection::Actor;
        } else if (furniturePreference == FurniturePreference::Prefer) {
            return CenterSelection::Furniture;
        }
        const auto pickRandom = []() {
            return Random::draw<float>(0.0f, 1.0f) < Settings::fFurniturePreference ? CenterSelection::Furniture : CenterSelection::Actor;
        };
        const auto player = RE::PlayerCharacter::GetSingleton();
        const auto position = GetPosition(player);
        if (!position) {
            switch (Settings::FurnitureSlection(Settings::iNPCBed.load())) {
            case Settings::FurnitureSlection::Never:
                return CenterSelection::Actor;
            case Settings::FurnitureSlection::Always:
                return CenterSelection::Furniture;
            case Settings::FurnitureSlection::Sometimes:
                return pickRandom();
            default:
                logger::error("Invalid furniture selection setting (npc): {}", Settings::iNPCBed.load());
                return CenterSelection::Actor;
            }
        } else {
            switch (Settings::FurnitureSlection(Settings::iAskBed.load())) {
            case Settings::FurnitureSlection::Never:
                return CenterSelection::Actor;
            case Settings::FurnitureSlection::Always:
                return CenterSelection::Furniture;
            case Settings::FurnitureSlection::AskAlways:
                return CenterSelection::SelectionMenu;
            case Settings::FurnitureSlection::IfNotSubmissive:
                if (!position->data.IsSubmissive()) {
                    return CenterSelection::SelectionMenu;
                }
                __fallthrough;
            case Settings::FurnitureSlection::Sometimes:
                return pickRandom();
            default:
                logger::error("Invalid furniture selection setting (player): {}", Settings::iAskBed.load());
                return CenterSelection::Actor;
            }
        }
    }

    Instance::FurnitureMapping Instance::GetUniqueFurnituesOfTypeInBound(RE::Actor* a_centerAct, REX::EnumSet<Registry::FurnitureType::Value> a_furnitureTypes)
    {
        std::vector<RE::TESObjectREFR*> inUseFurniture{};
        const auto processlist = RE::ProcessLists::GetSingleton();
        for (auto&& handle : processlist->highActorHandles) {
            const auto it = handle.get().get();
            if (!it || GetPosition(it))
                continue;
            if (const auto furni = it->GetOccupiedFurniture().get()) {
                inUseFurniture.push_back(furni.get());
            }
        }
        std::vector<std::pair<RE::TESObjectREFR*, glm::vec4>> raycastStart{};
        for (auto&& p : positions) {
            auto act = p.data.GetActor();
            assert(act);
            auto head = act->GetNodeByName("NPC Head [Head]");
            if (!head)
                continue;
            auto& t = head->world.translate;
            raycastStart.emplace_back(act, glm::vec4{ t.x, t.y, t.z, 0.0f });
        }
        FurnitureMapping retVal{};
        const auto library = Registry::Library::GetSingleton();
        Util::ForEachObjectInRange(a_centerAct, Settings::fFurnitureScanRadius, [&](RE::TESObjectREFR* a_ref) {
            if (std::ranges::contains(inUseFurniture, a_ref)) {
                return RE::BSContainer::ForEachResult::kContinue;
            }
            const auto details = library->GetFurnitureDetails(a_ref);
            if (!details || details->GetTypes().none(a_furnitureTypes.get())) {
                return RE::BSContainer::ForEachResult::kContinue;
            }
            const auto coordinates = details->GetClosestCoordinatesInBound(a_ref, a_furnitureTypes, a_centerAct);
            if (coordinates.empty()) {
                return RE::BSContainer::ForEachResult::kContinue;
            }
            auto obj = a_ref->Get3D();
            auto node = obj ? obj->AsNode() : nullptr;
            auto box = node ? ObjectBound::MakeBoundingBox(node) : std::nullopt;
            if (!box) {
                return RE::BSContainer::ForEachResult::kContinue;
            }
            const auto endPoint = glm::vec4(box->GetCenterWorld(), 0.0f);
            const auto isReachable = std::ranges::any_of(raycastStart, [&](auto&& it) {
                auto [startRef, startPoint] = it;
                std::vector<RE::NiAVObject*> filterList{ a_ref->Get3D(), startRef->Get3D() };
                do {
                    auto res = Raycast::hkpCastRay(startPoint, endPoint, filterList);
                    if (!res.hit) {
                        return true;
                    }
                    auto hitRef = res.hitObject ? res.hitObject->GetUserData() : nullptr;
                    auto base = hitRef ? hitRef->GetBaseObject() : nullptr;
                    if (!base || base->Is(RE::FormType::Static, RE::FormType::MovableStatic, RE::FormType::Furniture)) {
                        break;
                    }
                    if (base->Is(RE::FormType::Door) && hitRef->IsLocked()) {
                        break;
                    }
                    filterList.push_back(res.hitObject);
                    startPoint = res.hitPos;
                } while (true);
                return false;
            });
            if (isReachable) {
                for (auto&& coordinate : coordinates) {
                    retVal.emplace_back(a_ref, coordinate);
                }
            }
            return RE::BSContainer::ForEachResult::kContinue;
        });
        return retVal;
    }

    bool Instance::OpenCenterRefMenu()
    {
        std::vector<Interface::FurnSelectMenu::Item> items;
        const auto actName = std::format("{}", pendingCenterAct->GetDisplayFullName());
        const auto actID = std::format("0x{:X}", pendingCenterAct->GetFormID());
        items.emplace_back(actName, "", actID);
        for (const auto& [ref, offset] : pendingFurnitureMap) {
            const auto itemName = std::format("{}", ref->GetDisplayFullName());
            const auto itemType = std::format("{}", offset.type.ToString());
            const auto itemID = std::format("0x{:X}", ref->GetFormID());
            items.emplace_back(itemName, itemType, itemID);
        }
        return Interface::FurnSelectMenu::GetSingleton().Open(linkedQst, setupTicket, std::move(items));
    }

    void Instance::SetCenterRefSelected(size_t a_index)
    {
        // Called by Interface::FurnSelectMenu
        if (a_index == 0 || a_index > pendingFurnitureMap.size()) {
            logger::info("SetCenterRefSelected: using actor {:X} as center.", Instance::pendingCenterAct->GetFormID());
            center.SetReference(Instance::pendingCenterAct, {});
        } else {
            const auto [selectedRef, selectedType] = pendingFurnitureMap.at(a_index - 1);
            center.SetReference(selectedRef, selectedType);
            if (selectedType.type.Is(Registry::FurnitureType::None)) {
                logger::info("SetCenterRefSelected: using actor {:X} as center.", pendingCenterAct->GetFormID());
            } else {
                logger::info("SetCenterRefSelected: using furniture {:X} with offset {} as center.", selectedRef->GetFormID(), selectedType.type.ToString());
            }
        }
        Instance::pendingFurnitureMap.clear();
        Instance::pendingCenterAct = nullptr;
        const auto qst = Instance::pendingQst;
        Instance::pendingQst = nullptr;
        FinalizeCenterRefSelection(qst, setupTicket);
    }

    void Instance::SelectCenterReference(RE::TESQuest* a_linkedQst, uint64_t a_ticket, size_t a_index)
    {
        const std::lock_guard setupLock{ _mSetup };
        auto instance = GetPendingInstance(a_linkedQst);
        if (!instance || instance->setupTicket != a_ticket || !instance->pendingQst || !IsCurrentSetup(a_linkedQst, a_ticket, instance->setupRevision))
            return;
        const auto revision = instance->setupRevision;
        try {
            instance->SetCenterRefSelected(a_index);
        } catch (const std::exception& e) {
            logger::error("Failed to select the scene center: {}", e.what());
            FailSetup(a_linkedQst, a_ticket, revision);
        }
    }

    void Instance::FinalizeCenterRefSelection(RE::TESQuest* a_linkedQst, uint64_t a_ticket)
    {
        std::thread([a_linkedQst, a_ticket]() {
            const std::lock_guard setupLock{ _mSetup };
            std::unique_ptr<Instance> instance{};
            {
                std::unique_lock lock{ _mInstances };
                const auto it = std::ranges::find_if(pendingInstances, [a_linkedQst, a_ticket](const auto& i) { return i->linkedQst == a_linkedQst && i->setupTicket == a_ticket; });
                if (it == pendingInstances.end()) {
                    // A cancelled setup must not notify a reused Papyrus thread.
                    return;
                }
                instance = std::move(*it);
                pendingInstances.erase(it);
            }
            const int revision = instance->setupRevision;
            try {
                if (!IsCurrentSetup(a_linkedQst, a_ticket, revision))
                    return;
                instance->FinalizeInstanceMake();
                {
                    std::unique_lock lock{ _mInstances };
                    instances.emplace_back(std::move(instance));
                    _needsFrameUpdate.store(true, std::memory_order_release);
                }
                if (!DispatchContinueSetup(a_linkedQst, true, revision)) {
                    FailSetup(a_linkedQst, a_ticket, revision);
                }
            } catch (const std::exception& e) {
                logger::error("FinalizeCenterRefSelection: Failed to complete thread instance: {}", e.what());
                instance.reset();
                FailSetup(a_linkedQst, a_ticket, revision);
            }
        }).detach();
    }

}  // namespace Thread
