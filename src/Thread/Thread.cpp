#include "Thread.h"
#include "VRAnimObjects.h"

#include "Registry/Library.h"
#include "Registry/Util/RayCast/Offsets.h"
#include "Thread/Interaction/Interaction.h"
#include "Thread/Interface/SceneHUD.h"
#include "Thread/Interface/FurnSelectMenu.h"
#include "Thread/Interface/StageSelectMenu.h"
#include "Util/Script.h"

namespace Thread
{
    namespace
    {
        class VrikSettings
        {
          public:
            virtual unsigned int getBuildNumber() = 0;
            virtual double getSettingDouble(const char*) = 0;
            virtual void setSettingDouble(const char*, double) = 0;
        };

        bool PlaceVRBody(RE::Actor* a_actor, const Registry::Coordinate& a_coordinate)
        {
            if (!REL::Module::IsVR() || !Settings::bHasVRIK || !a_actor->IsPlayerRef())
                return false;
            static auto* api = []() -> VrikSettings* {
                struct Message { void* (*getAPI)(unsigned int) = nullptr; } message;
                SKSE::GetMessagingInterface()->Dispatch(0xF2AFAEE6, &message, sizeof(Message*), "VRIK");
                auto* result = message.getAPI ? static_cast<VrikSettings*>(message.getAPI(1)) : nullptr;
                return result && result->getBuildNumber() >= 80123 ? result : nullptr;
            }();
            if (!api)
                return false;
            const auto target = a_coordinate.AsNiPoint();
            const double yaw = std::fmod(a_coordinate.rotation * 57.29577951308232 + 360.0, 360.0);
            if (!std::isfinite(target.x) || !std::isfinite(target.y) || !std::isfinite(target.z) || !std::isfinite(yaw))
                return false;
            if (api->getSettingDouble("lockPosition") != 2 || api->getSettingDouble("lockRotation") != 1 ||
                std::abs(api->getSettingDouble("lockPositionX") - target.x) > 0.001 ||
                std::abs(api->getSettingDouble("lockPositionY") - target.y) > 0.001 ||
                std::abs(api->getSettingDouble("lockPositionZ") - target.z) > 0.001 ||
                std::abs(std::remainder(api->getSettingDouble("lockRotationAngle") - yaw, 360.0)) > 0.001) {
                api->setSettingDouble("lockPositionX", target.x);
                api->setSettingDouble("lockPositionY", target.y);
                api->setSettingDouble("lockPositionZ", target.z);
                api->setSettingDouble("lockRotationAngle", yaw);
                api->setSettingDouble("lockRotation", 1);
                api->setSettingDouble("lockPosition", 2);
            }
            return true;
        }
    }

    uint64_t Instance::ReserveSetupTicket(RE::TESQuest* a_linkedQst, int a_revision)
    {
        const std::lock_guard setupLock{ _mSetup };
        const auto script = Script::GetScriptObject(a_linkedQst, "sslThreadModel");
        if (!script || Script::GetProperty<int>(script, "SetupRevision") != a_revision)
            return 0;
        const auto ticket = ++nextSetupTicket;
        setupRequests.insert_or_assign(a_linkedQst, SetupRequest{ ticket, a_revision });
        return ticket;
    }

    bool Instance::HasSetupRequest(RE::TESQuest* a_linkedQst, int a_revision)
    {
        const std::lock_guard setupLock{ _mSetup };
        const auto request = setupRequests.find(a_linkedQst);
        return request != setupRequests.end() && request->second.revision == a_revision;
    }

    bool Instance::IsCurrentSetup(RE::TESQuest* a_linkedQst, uint64_t a_ticket, int a_revision)
    {
        const std::lock_guard setupLock{ _mSetup };
        const auto request = setupRequests.find(a_linkedQst);
        if (request == setupRequests.end() || request->second.ticket != a_ticket || request->second.revision != a_revision)
            return false;
        const auto script = Script::GetScriptObject(a_linkedQst, "sslThreadModel");
        return script && Script::GetProperty<int>(script, "SetupRevision") == a_revision;
    }

    void Instance::FailSetup(RE::TESQuest* a_linkedQst, uint64_t a_ticket, int a_revision)
    {
        const std::lock_guard setupLock{ _mSetup };
        Interface::FurnSelectMenu::GetSingleton().Close(a_linkedQst, a_ticket);
        std::unique_ptr<Instance> retired;
        {
            std::unique_lock lock{ _mInstances };
            const auto remove = [&](auto& list) {
                const auto match = std::ranges::find_if(list, [&](const auto& instance) {
                    return instance->linkedQst == a_linkedQst && instance->setupTicket == a_ticket;
                });
                if (match == list.end())
                    return false;
                retired = std::move(*match);
                list.erase(match);
                return true;
            };
            if (!remove(pendingInstances))
                remove(instances);
        }
        retired.reset();

        const auto request = setupRequests.find(a_linkedQst);
        if (request == setupRequests.end() || request->second.ticket != a_ticket || request->second.revision != a_revision)
            return;
        const bool notify = IsCurrentSetup(a_linkedQst, a_ticket, a_revision);
        setupRequests.erase(request);
        if (notify)
            DispatchContinueSetup(a_linkedQst, false, a_revision);
    }

    void Instance::CreateInstance(RE::TESQuest* a_linkedQst, const std::vector<RE::Actor*> a_submissives, const SceneMapping& a_scenes, FurniturePreference a_furniturePreference, uint64_t a_ticket, int a_revision)
    {
        std::unique_ptr<Instance> instance;
        try {
            {
                const std::lock_guard setupLock{ _mSetup };
                if (!IsCurrentSetup(a_linkedQst, a_ticket, a_revision))
                    return;
                if (GetInstance(a_linkedQst) || GetPendingInstance(a_linkedQst)) {
                    logger::warn("Thread instance already exists for quest {:X}.", a_linkedQst->formID);
                    FailSetup(a_linkedQst, a_ticket, a_revision);
                    return;
                }
                instance = std::make_unique<Instance>(a_linkedQst, a_submissives, a_ticket, a_revision);
            }
            instance->InitializeScenes(a_scenes, a_furniturePreference);
            // InitializeCenter waits for an engine task; never retain _mSetup here.
            instance->InitializeCenter(instance->pendingCenterAct, a_furniturePreference);
            const std::lock_guard setupLock{ _mSetup };
            if (!IsCurrentSetup(a_linkedQst, a_ticket, a_revision))
                return;
            const bool pending = instance->pendingQst != nullptr;
            auto* created = instance.get();
            try {
                if (!pending)
                    instance->FinalizeInstanceMake();
                {
                    std::unique_lock lock{ _mInstances };
                    if (pending) {
                        pendingInstances.emplace_back(std::move(instance));
                    } else {
                        instances.emplace_back(std::move(instance));
                        _needsFrameUpdate.store(true, std::memory_order_release);
                    }
                    created->wasPublished = true;
                }
            } catch (...) {
                // A partially finalized surface must retire before another setup can use the quest.
                instance.reset();
                throw;
            }
            if (pending) {
                if (!created->OpenCenterRefMenu()) {
                    logger::error("Failed to open furniture selection for quest {:X}.", a_linkedQst->formID);
                    FailSetup(a_linkedQst, a_ticket, a_revision);
                }
            } else if (!DispatchContinueSetup(a_linkedQst, true, a_revision)) {
                FailSetup(a_linkedQst, a_ticket, a_revision);
            }
        } catch (const std::exception& e) {
            logger::error("Failed to create thread instance: {}", e.what());
            FailSetup(a_linkedQst, a_ticket, a_revision);
        }
    }

    void Instance::DestroyInstance(RE::TESQuest* a_linkedQst, bool a_preservePreparedActors)
    {
        const std::lock_guard setupLock{ _mSetup };
        setupRequests.erase(a_linkedQst);
        Interface::FurnSelectMenu::GetSingleton().Close(a_linkedQst);
        Interface::StageSelectMenu::GetSingleton().CloseForThread(a_linkedQst);
        Interface::SceneHUD::GetSingleton().CloseExternalSceneSelect(a_linkedQst);
        Interface::SceneHUD::GetSingleton().SetSpeedControl(a_linkedQst, false);
        std::vector<std::unique_ptr<Instance>> retired;
        {
            std::unique_lock lock{ _mInstances };
            const auto remove = [&](auto& list) {
                for (auto it = list.begin(); it != list.end();) {
                    if ((*it)->linkedQst == a_linkedQst) {
                        retired.push_back(std::move(*it));
                        it = list.erase(it);
                    } else {
                        ++it;
                    }
                }
            };
            remove(instances);
            remove(pendingInstances);
        }
        for (const auto& instance : retired) {
            instance->ReleaseAnimations();
        }
        // Destructors unregister collision surfaces; never do that under _mInstances.
        retired.clear();
        if (!a_preservePreparedActors) {
            RestorePreparedActors(a_linkedQst);
            RestorePlayerWeaponAfterEnding(a_linkedQst);
        }
    }

    Instance::Access Instance::GetInstance(RE::TESQuest* a_linkedQst)
    {
        auto stateLock = LockState();
        std::shared_lock lock{ _mInstances };
        for (auto&& instance : instances) {
            if (instance->linkedQst == a_linkedQst) {
                return { std::move(stateLock), instance.get() };
            }
        }
        return { std::move(stateLock), nullptr };
    }

    Instance::Access Instance::GetPendingInstance(RE::TESQuest* a_linkedQst)
    {
        auto stateLock = LockState();
        std::shared_lock lock{ _mInstances };
        for (auto&& instance : pendingInstances) {
            if (instance->linkedQst == a_linkedQst) {
                return { std::move(stateLock), instance.get() };
            }
        }
        return { std::move(stateLock), nullptr };
    }

    bool Instance::DispatchContinueSetup(RE::TESQuest* a_linkedQst, bool a_result, int a_revision)
    {
        const auto handle = Script::GetScriptObject(a_linkedQst, "sslThreadModel");
        Script::CallbackPtr callbackPtr{};
        if (handle && Script::DispatchMethodCall(handle, "ContinueSetupForRevision", callbackPtr, std::move(a_result), std::move(a_revision)))
            return true;
        logger::error("Failed to queue setup result for quest {:X}, revision {}.", a_linkedQst->formID, a_revision);
        return false;
    }

    void Instance::Center::SetReference(RE::TESObjectREFR* a_ref, Registry::FurnitureOffset a_offset, std::optional<Registry::Coordinate> a_worldCoord)
    {
        assert(alias && a_ref);
        alias->ForceRefTo(a_ref);
        offset = a_offset;
        worldCoordinates = a_worldCoord;
        details = a_worldCoord ? nullptr : Registry::Library::GetSingleton()->GetFurnitureDetails(a_ref);
        playerCoordinates.reset();
        if (REL::Module::IsVR() && Settings::bHasVRIK && a_ref->IsPlayerRef())
            playerCoordinates = Registry::Coordinate(a_ref);
    }

    Registry::Coordinate Instance::Center::GetBaseCoordinates() const
    {
        if (worldCoordinates) {
            return *worldCoordinates;
        }
        if (GetRef()) {
            return offset.offset.ApplyReturn(GetCoordinates());
        }
        return {};
    }

    void Instance::AdvanceScene(const Registry::Animation::Stage* a_nextStage)
    {
        assert(activeScene && a_nextStage);
        if (!HasInstanceNiSurface()) {
            Interaction::NiSurface::Manager::Register(linkedQst->formID, *activeAssignment, activeScene);
        }
        fixedLengthTimer.state = FixedLengthTimer::State::Stopped;
        activeStage = a_nextStage;
        ++interactionLayout;
        ReleaseAnimations();
        pendingAnimations.clear();
        pendingAnimations.reserve(activeAssignment->size());
        for (size_t i = 0; i < activeAssignment->size(); i++) {
            const auto& actor = activeAssignment->at(i);
            const auto& animationEvent = a_nextStage->GetAnimationEvent(i);

            pendingAnimations.emplace_back(actor, animationEvent, i);
        }
        //if (ControlsMenu()) {
        //    Interface::SceneMenu::UpdateStageInfo();
        //}
    }

    void Instance::RealignActors()
    {
        for (size_t i = 0; i < activeAssignment->size(); i++) {
            ReassertPlacement(i, false);
        }
    }

    bool Instance::MatchesSceneRequest(const Registry::Animation::Scene* a_scene) const
    {
        if (!requestedSceneIDs.empty() && !requestedSceneIDs.contains(a_scene->GetId()))
            return false;
        if (!sceneQuery)
            return true;

        bool matches = false;
        Registry::Library::GetSingleton()->ReadScene(a_scene, [&](const auto* scene) {
            matches = scene->IsCompatibleTags(*sceneQuery);
        });
        return matches;
    }

    bool Instance::CanSelectScene(const Registry::Animation::Scene* a_scene) const
    {
        return a_scene && a_scene->IsCompatibleFurniture(center.offset.type) && MatchesSceneRequest(a_scene);
    }

    bool Instance::SetActiveScene(const Registry::Animation::Scene* a_scene)
    {
        if (!CanSelectScene(a_scene))
            return false;
        const auto fragments = positions | std::views::transform([](const auto& position) { return position.data; }) | std::ranges::to<std::vector>();
        auto newAssignments = a_scene->FindAssignments(fragments);
        if (newAssignments.empty()) {
            logger::warn("Scene {} has no valid assignments.", a_scene->GetId());
            return false;
        }
        CancelFixedLengthTimer();
        assignments = std::move(newAssignments);
        activeScene = a_scene;
        ReleaseAnimations();
        pendingAnimations.clear();
        std::map<RE::Actor*, std::set<size_t>> uniquePositions;
        for (const auto& assignment : assignments) {
            for (size_t i = 0; i < assignment.size(); i++) {
                uniquePositions[assignment[i]].insert(i);
            }
        }
        for (auto&& p : positions) {
            p.uniquePermutations = static_cast<uint8_t>(uniquePositions[p.data.GetActor()].size());
        }
        baseCoordinates = center.GetBaseCoordinates();
        Registry::Library::GetSingleton()->ReadScene(activeScene, [&](const auto* scene) {
            scene->GetFurnitureOffset().Apply(baseCoordinates);
        });
        activeAssignment = assignments.begin();
        ++interactionLayout;

        if (auto* sceneHUD = Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            sceneHUD->RebuildSceneList();
        return true;
    }

    const std::vector<const Registry::Animation::Scene*>& Instance::GetThreadScenes(SceneType a_type) const
    {
        assert(a_type < SceneType::Total);
        return scenes[a_type];
    }

    std::span<const Registry::Animation::Scene* const> Instance::GetThreadScenes() const
    {
        for (auto&& sceneVec : scenes) {
            if (std::ranges::contains(sceneVec, activeScene)) {
                return sceneVec;
            }
        }
        return {};
    }

    const std::vector<RE::Actor*>& Instance::GetActors()
    {
        assert(activeAssignment != assignments.end());
        return *activeAssignment;
    }

    std::vector<const RE::TESObjectREFR*> Instance::GetPositionRefs() const
    {
        std::vector<const RE::TESObjectREFR*> ret{};
        ret.reserve(positions.size());
        for (const auto& p : positions) {
            if (const auto act = p.data.GetActor()) {
                ret.push_back(act);
            }
        }
        return ret;
    }

    Instance::Position* Instance::GetPosition(RE::Actor* a_actor)
    {
        assert(a_actor);
        for (auto& position : positions) {
            if (position.data.GetActor() == a_actor) {
                return &position;
            }
        }
        return nullptr;
    }

    void Instance::UpdatePlacement(RE::Actor* a_actor)
    {
        if (!a_actor || !activeStage || activeAssignment == assignments.end())
            return;
        const auto i = std::distance(activeAssignment->begin(), std::find(activeAssignment->begin(), activeAssignment->end(), a_actor));
        if (static_cast<size_t>(i) >= activeAssignment->size()) {
            logger::warn("Actor {} is not part of the current scene.", a_actor->GetFormID());
            return;
        }
        ReassertPlacement(static_cast<size_t>(i), true);
    }

    void Instance::ReassertPlacement(size_t a_position, bool a_force)
    {
        const auto actor = activeAssignment->at(a_position);
        const auto& position = activeStage->GetPositions()[a_position];
        auto coordinate = baseCoordinates;
        Registry::Library::GetSingleton()->ReadScene(activeScene, [&](const auto*) {
            position.GetOffset().Apply(coordinate);
        });
        if (PlaceVRBody(actor, coordinate)) {
            VRAnimObjects::Update(actor, coordinate);
            return;
        }
        constexpr float positionToleranceSquared = 0.25f;
        constexpr float rotationTolerance = 0.008726646f;
        constexpr float fullRotation = 6.283185307f;
        if (!a_force && actor->GetPosition().GetSquaredDistance(coordinate.AsNiPoint()) <= positionToleranceSquared && std::abs(std::remainder(actor->GetAngleZ() - coordinate.rotation, fullRotation)) <= rotationTolerance) {
            return;
        }
        actor->SetAngle({ 0.0f, 0.0f, coordinate.rotation });
        actor->SetPosition(coordinate.AsNiPoint(), true);
        actor->Update3DPosition(true);
    }

    bool Instance::ReplaceCenterRef(RE::TESObjectREFR* a_ref)
    {
        if (((bool (*)(void))Offsets::NotOnGameThread.address())()) {
            logger::error("ReplaceCenterRef is not on valid thread, this should never happen and can cause random CTD/freezes");
        }
        assert(a_ref);
        if (a_ref == center.GetRef() && !center.worldCoordinates && !a_ref->IsPlayerRef()) {
            return false;
        }
        if (!activeScene || !activeStage) {
            logger::warn("ReplaceCenterRef called without an active scene or stage.");
            return false;
        }

        const auto* details = Registry::Library::GetSingleton()->GetFurnitureDetails(a_ref);
        if (!details) {
            if (!activeScene->IsCompatibleFurniture(Registry::FurnitureType::None)) {
                logger::warn("Scene {} requires furniture and cannot relocate to non-furniture reference {:X}.", activeScene->GetId(), a_ref->GetFormID());
                return false;
            }
            center.SetReference(a_ref, {});
        } else {
            const auto allowedTypes = activeScene->GetFurnitureTypes();
            auto* proximityRef = center.GetRef() ? center.GetRef() : a_ref;
            auto candidates = details->GetClosestCoordinatesInBound(a_ref, allowedTypes, proximityRef, GetPositionRefs());
            if (candidates.empty()) {
                candidates = details->GetClosestCoordinates(a_ref, allowedTypes, proximityRef);
            }
            const auto matched = PickFurnitureOffset(candidates, [&](Registry::FurnitureType a_type) { return activeScene->IsCompatibleFurniture(a_type); });
            if (!matched) {
                if (!activeScene->IsCompatibleFurniture(Registry::FurnitureType::None)) {
                    logger::warn("Reference {:X} is not compatible with active scene {}.", a_ref->GetFormID(), activeScene->GetId());
                    return false;
                }
                center.SetReference(a_ref, {});
            } else {
                center.SetReference(a_ref, *matched);
            }
        }
        baseCoordinates = center.GetBaseCoordinates();
        Registry::Library::GetSingleton()->ReadScene(activeScene, [&](const auto* scene) {
            scene->GetFurnitureOffset().Apply(baseCoordinates);
        });
        AdvanceScene(activeStage);
        return true;
    }

    void Instance::OffsetAdjustSet(uint32_t actorFormId, Registry::CoordinateType axis, float value)
    {
        if (!activeScene || !activeStage)
            return;

        // scene/furniture offset
        if (actorFormId == 0) {
            baseCoordinates = center.GetBaseCoordinates();
            Registry::Library::GetSingleton()->EditSceneIfChanged(activeScene, [&](Registry::Animation::Scene* scene) {
                const bool changed = scene->GetFurnitureOffset().SetOffset(value, axis);
                scene->GetFurnitureOffset().Apply(baseCoordinates);
                return changed;
            });
            RealignActors();

            // position offset
        } else {
            const auto it = std::find_if(activeAssignment->begin(), activeAssignment->end(),
                [&](RE::Actor* a) { return a && a->GetFormID() == actorFormId; });
            if (it == activeAssignment->end())
                return;
            const auto posIdx = static_cast<size_t>(std::distance(activeAssignment->begin(), it));

            const bool stageOnly = GetThreadProperty<bool>("VarUI_AdjustStage");
            Registry::Library::GetSingleton()->EditSceneIfChanged(activeScene, [&](Registry::Animation::Scene* scene) {
                if (stageOnly) {
                    auto* stage = scene->GetStageById(activeStage->GetId());
                    return stage && posIdx < stage->GetPositions().size() && stage->GetPositions()[posIdx].GetOffset().SetOffset(value, axis);
                }
                bool changed = false;
                scene->ForEachStage([&](Registry::Animation::Stage* stage) {
                    if (posIdx < stage->GetPositions().size())
                        changed |= stage->GetPositions()[posIdx].GetOffset().SetOffset(value, axis);
                    return false;
                });
                return changed;
            });
            UpdatePlacement(*it);
        }
    }

    void Instance::OffsetAdjustReset(bool hasFurn)
    {
        if (!activeScene || !activeStage)
            return;
        Registry::Library::GetSingleton()->EditSceneIfChanged(activeScene, [&](Registry::Animation::Scene* scene) {
            bool changed = false;
            if (hasFurn) {
                changed = scene->GetFurnitureOffset().ResetOffset();
                baseCoordinates = center.GetBaseCoordinates();
                scene->GetFurnitureOffset().Apply(baseCoordinates);
            }
            scene->ForEachStage([&](Registry::Animation::Stage* stage) {
                for (auto&& pos : stage->GetPositions())
                    changed |= pos.GetOffset().ResetOffset();
                return false;
            });
            return changed;
        });
        for (size_t i = 0; i < activeAssignment->size(); i++) {
            ReassertPlacement(i, true);
        }
    }

    const Registry::Expression* Instance::GetExpression(RE::Actor* a_actor)
    {
        const auto position = GetPosition(a_actor);
        if (!position) {
            logger::warn("Actor {} is not part of the current scene.", a_actor->GetFormID());
            return nullptr;
        }
        return position->expression;
    }

    void Instance::SetExpression(RE::Actor* a_actor, const Registry::Expression* a_expression)
    {
        const auto position = GetPosition(a_actor);
        if (!position) {
            logger::warn("Actor {} is not part of the current scene.", a_actor->GetFormID());
            return;
        }
        position->expression = a_expression;
    }

    const Registry::Voice* Instance::GetVoice(RE::Actor* a_actor)
    {
        const auto position = GetPosition(a_actor);
        if (!position) {
            logger::warn("Actor {} is not part of the current scene.", a_actor->GetFormID());
            return nullptr;
        }
        return position->voice;
    }

    void Instance::SetVoice(RE::Actor* a_actor, const Registry::Voice* a_voice)
    {
        const auto position = GetPosition(a_actor);
        if (!position) {
            logger::warn("Actor {} is not part of the current scene.", a_actor->GetFormID());
            return;
        }
        position->voice = a_voice;
    }

    int32_t Instance::GetUniquePermutations(RE::Actor* a_actor)
    {
        const auto position = GetPosition(a_actor);
        if (!position) {
            logger::warn("Actor {} is not part of the current scene.", a_actor->GetFormID());
            return 0;
        }
        return position->uniquePermutations;
    }

    int32_t Instance::GetCurrentPermutation(RE::Actor* a_actor)
    {
        const auto position = GetPosition(a_actor);
        if (!position) {
            logger::error("Actor {} is not part of the current scene.", a_actor->GetFormID());
            return 0;
        }

        const auto currentPosition = std::distance(activeAssignment->begin(), std::find(activeAssignment->begin(), activeAssignment->end(), a_actor));
        if (currentPosition < 0 || static_cast<size_t>(currentPosition) == activeAssignment->size()) {
            logger::error("Actor {} is not part of the current assignment.", a_actor->GetFormID());
            return 0;
        }

        std::set<ptrdiff_t> uniquePositions;
        for (const auto& assignment : assignments) {
            const auto actorIt = std::find(assignment.begin(), assignment.end(), a_actor);
            if (actorIt == assignment.end()) {
                logger::error("Actor {} is not part of a scene assignment.", a_actor->GetFormID());
                return 0;
            }
            uniquePositions.insert(std::distance(assignment.begin(), actorIt));
        }

        const auto currentIt = uniquePositions.find(currentPosition);
        return currentIt == uniquePositions.end() ? 0 : static_cast<int32_t>(std::distance(uniquePositions.begin(), currentIt) + 1);
    }

    bool Instance::SetNextPermutation(RE::Actor* a_actor)
    {
        const auto position = GetPosition(a_actor);
        if (!position) {
            logger::error("Actor {} is not part of the current scene.", a_actor->GetFormID());
            return false;
        }
        if (position->uniquePermutations < 2) {
            logger::info("Actor {} has no alternative permutations.", a_actor->GetFormID());
            return false;
        }

        std::set<ptrdiff_t> uniquePositions;
        for (const auto& assignment : assignments) {
            const auto actorIt = std::find(assignment.begin(), assignment.end(), a_actor);
            if (actorIt == assignment.end()) {
                logger::error("Actor {} is not part of a scene assignment.", a_actor->GetFormID());
                return false;
            }
            uniquePositions.insert(std::distance(assignment.begin(), actorIt));
        }

        const auto currentActorIt = std::find(activeAssignment->begin(), activeAssignment->end(), a_actor);
        if (currentActorIt == activeAssignment->end()) {
            logger::error("Actor {} is not part of the current assignment.", a_actor->GetFormID());
            return false;
        }
        const auto currentPosition = std::distance(activeAssignment->begin(), currentActorIt);
        auto targetPosition = uniquePositions.upper_bound(currentPosition);
        if (targetPosition == uniquePositions.end())
            targetPosition = uniquePositions.begin();

        for (auto it = assignments.begin(); it < assignments.end(); it++) {
            const auto actorIt = std::find(it->begin(), it->end(), a_actor);
            if (std::distance(it->begin(), actorIt) == *targetPosition) {
                activeAssignment = it;
                AdvanceScene(activeStage);
                logger::info("Actor {} changed to scene position {}.", a_actor->GetFormID(), *targetPosition + 1);
                return true;
            }
        }
        logger::warn("Actor {} has no alternative permutations.", a_actor->GetFormID());
        return false;
    }

    // ── CONFIGS STATE COMMUNICATION

    template <typename T>
    T Instance::GetThreadProperty(const std::string& a_property)
    {
        const auto scriptObj = Script::GetScriptObject(linkedQst, "sslThreadModel");
        if (!scriptObj)
            return T{};
        return Script::GetTrivialProperty<T>(scriptObj, a_property);
    }
    template bool Instance::GetThreadProperty<bool>(const std::string&);
    template float Instance::GetThreadProperty<float>(const std::string&);
    template int32_t Instance::GetThreadProperty<int32_t>(const std::string&);

    template <typename T>
    void Instance::SetThreadProperty(const std::string& a_property, T a_val)
    {
        const auto scriptObj = Script::GetScriptObject(linkedQst, "sslThreadModel");
        if (!scriptObj)
            return;
        Script::SetProperty<T>(scriptObj, a_property, a_val);
    }
    template void Instance::SetThreadProperty<bool>(const std::string&, bool);
    template void Instance::SetThreadProperty<float>(const std::string&, float);
    template void Instance::SetThreadProperty<int32_t>(const std::string&, int32_t);

    // ── SCENE HUD

    void Instance::InitSceneHUDImpl()
    {
        auto& sceneHUD = Interface::SceneHUD::GetSingleton();
        if (sceneHUD.IsExternalSceneSelect() || !sceneHUD.IsActive() || sceneHUD.GetForThread(linkedQst))
            sceneHUD.Init(linkedQst);
    }

    void Instance::DestroySceneHUDImpl()
    {
        if (auto* sceneHUD = Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            sceneHUD->Destroy();
    }

    void Instance::SetFocusSceneHUDImpl(bool a_focused)
    {
        if (auto* sceneHUD = Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            sceneHUD->SetFocus(a_focused);
    }

    void Instance::UpdateMenuTimerDisplay(float a_duration, float a_left)
    {
        if (auto* sceneHUD = Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            sceneHUD->UpdateStageTimer(a_duration, a_left);
    }

    void Instance::EnjBarsChangeHighlightedPartner(RE::Actor* a_partner)
    {
        if (auto* sceneHUD = Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            sceneHUD->UpdateHighlightedPartner(a_partner);
    }

    uint32_t Instance::GetCurrentHudMask(Position& a_position, bool a_refreshContacts)
    {
        if (a_refreshContacts || a_position.sampledInteractionLayout != interactionLayout) {
            const auto flags = Interaction::GetInteractionFlagsImpl(this, a_position.data.GetActor(), nullptr);
            a_position.sampledInteractionMask = Interaction::InteractionMask(flags);
            a_position.sampledInteractionLayout = interactionLayout;
        }
        return a_position.sampledInteractionMask;
    }

    void Instance::EnjBarsUpdateSlider(RE::Actor* a_position, float a_enjoyment, RE::BSFixedString a_interactions, std::optional<uint32_t> a_mask)
    {
        auto* position = a_position ? GetPosition(a_position) : nullptr;
        if (!position)
            return;
        position->hudEnjoyment = a_enjoyment;
        position->hudInteractionText = a_interactions;
        position->hudInteractionMask = a_mask;
        position->publishedHudLayout = interactionLayout;
        if (auto* sceneHUD = Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            sceneHUD->UpdateEnjoyment(a_position, a_enjoyment, a_interactions, a_mask);
    }

    void Instance::RegisterRaiseEnjAttempt(RE::Actor* a_position, float a_nextTimeCycle)
    {
        if (auto* sceneHUD = Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            sceneHUD->RegisterRaiseEnjoymentAttempt(a_position, a_nextTimeCycle);
    }

    void Instance::OnStageChangedUpdateHUD()
    {
        if (auto* sceneHUD = Interface::SceneHUD::GetSingleton().GetForThread(linkedQst)) {
            sceneHUD->RefreshStageOffsets();
        }
        // The choice window can outlive the HUD; its own quest guard owns refresh.
        Interface::StageSelectMenu::GetSingleton().RefreshSceneGraphView(linkedQst);
    }

    bool Instance::OpenStageSelectMenuImpl()
    {
        if (!Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            return false;
        return Interface::StageSelectMenu::GetSingleton().OpenStageSelectMenu(linkedQst);
    }

    void Instance::SetVisibilitySceneGraphImpl(bool a_open)
    {
        if (Interface::SceneHUD::GetSingleton().GetForThread(linkedQst))
            Interface::StageSelectMenu::GetSingleton().SetVisibilitySceneGraph(linkedQst, a_open);
    }

}  // namespace Thread
