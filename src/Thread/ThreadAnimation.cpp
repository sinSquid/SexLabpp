#include "Thread.h"
#include "VRAnimObjects.h"

#include "GameForms.h"
#include "Registry/Util/Scale.h"
#include "Thread/Collision/CollisionHandler.h"
#include "Thread/Hooks.h"
#include "Util/Script.h"
#include "Util/World.h"

#include <bit>
#include <tuple>

namespace Thread
{
    namespace
    {
        RE::hkbClipGenerator* GetNodeClip(const RE::hkbNodeInfo& a_node)
        {
            if (!a_node.nodeClone)
                return nullptr;
            if (auto* clip = skyrim_cast<RE::hkbClipGenerator*>(a_node.nodeClone))
                return clip;
            const auto* synced = skyrim_cast<RE::BSSynchronizedClipGenerator*>(a_node.nodeClone);
            return synced ? synced->clipGenerator : nullptr;
        }

        // Called under the live graph lock. A node index is only a hint, never an identity.
        RE::hkbClipGenerator* FindObservedClip(const RE::NodeList& a_nodes, const auto& a_pending)
        {
            const auto index = a_pending.observedNode;
            const auto* expected = a_pending.observedGenerator;
            if (index >= 0 && index < a_nodes.size()) {
                if (auto* clip = GetNodeClip(a_nodes[index]); clip && clip == expected)
                    return clip;
            }
            for (const auto& node : a_nodes) {
                if (auto* clip = GetNodeClip(node); clip && clip == expected)
                    return clip;
            }
            return nullptr;
        }

        uint32_t SceneGraphIndex(const RE::Actor* a_actor, uint32_t a_activeGraph)
        {
            return REL::Module::IsVR() && a_actor->IsPlayerRef() ? 0u : a_activeGraph;
        }
    }

    namespace
    {
        enum ActorStatus : int32_t
        {
            Unconscious = -5,
            Dying = -10,
        };

        struct ActorPreparation
        {
            RE::TESQuest* owner;
            RE::Actor* actor;
            RE::ACTOR_LIFE_STATE lifeState;
            int32_t isNPC{ 0 };
            bool humanoidFootIKDisabled{ false };
            bool hasIsNPC{ false };
            bool hasHumanoidFootIKDisabled{ false };
        };

        std::mutex actorPreparationLock;
        std::unordered_map<RE::FormID, ActorPreparation> actorPreparations;

        // Guarded by Instance::LockState. Quick scene resets keep the same quest
        // and must retain the state captured before the original sheathe.
        struct PlayerWeaponControl
        {
            RE::TESQuest* owner;
            bool wasDrawn;
            bool restoreRequested{ false };
        };
        std::optional<PlayerWeaponControl> playerWeaponControl;

        bool WantsWeaponDrawn(RE::WEAPON_STATE a_state)
        {
            return a_state == RE::WEAPON_STATE::kWantToDraw ||
                   a_state == RE::WEAPON_STATE::kDrawing || a_state == RE::WEAPON_STATE::kDrawn;
        }

        void ApplyPlayerWeaponRestore()
        {
            if (!playerWeaponControl || !playerWeaponControl->restoreRequested)
                return;

            const bool wasDrawn = playerWeaponControl->wasDrawn;
            playerWeaponControl.reset();
            Hooks::SetWeaponDrawBlocked(false);
            const auto player = RE::PlayerCharacter::GetSingleton();
            if (player && !player->IsDead() && WantsWeaponDrawn(player->AsActorState()->GetWeaponState()) != wasDrawn) {
                player->DrawWeaponMagicHands(wasDrawn);
            }
        }
        // Actors RestoreActorsAfterLoad locked again, until their thread unlocks them
        std::mutex loadedActorLock;
        std::vector<RE::FormID> loadedActors;

        bool IsPlayerDialogueActive()
        {
            const auto ui = RE::UI::GetSingleton();
            return ui && ui->IsMenuOpen(RE::DialogueMenu::MENU_NAME);
        }

        bool PrepareActorForAnimation(RE::TESQuest* a_owner, RE::Actor* a_actor, bool a_human)
        {
            std::scoped_lock lock{ actorPreparationLock };
            const auto actorID = a_actor->GetFormID();
            const auto existing = actorPreparations.find(actorID);
            if (existing != actorPreparations.end() && existing->second.owner != a_owner) {
                logger::error("Actor {:X} is already prepared by another thread.", actorID);
                return false;
            }

            const auto [entry, inserted] = actorPreparations.try_emplace(actorID, ActorPreparation{ a_owner, a_actor, a_actor->AsActorState()->GetLifeState() });
            auto& preparation = entry->second;
            if (inserted && a_human) {
                preparation.hasIsNPC = a_actor->GetGraphVariableInt("IsNPC", preparation.isNPC);
                preparation.hasHumanoidFootIKDisabled = a_actor->GetGraphVariableBool("bHumanoidFootIKDisable", preparation.humanoidFootIKDisabled);
            }

            a_actor->AsActorValueOwner()->SetActorValue(RE::ActorValue::kParalysis, 0.0f);
            a_actor->AddToFaction(const_cast<RE::TESFaction*>(GameForms::AnimatingFaction), 1);
            a_actor->EvaluatePackage();
            if (a_actor->IsPlayerRef()) {
                a_actor->AsActorState()->actorState1.lifeState = RE::ACTOR_LIFE_STATE::kAlive;
            } else {
                if (inserted) {
                    switch (preparation.lifeState) {
                    case RE::ACTOR_LIFE_STATE::kUnconcious:
                        a_actor->AsActorValueOwner()->SetActorValue(RE::ActorValue::kVariable05, ActorStatus::Unconscious);
                        break;
                    case RE::ACTOR_LIFE_STATE::kDying:
                    case RE::ACTOR_LIFE_STATE::kDead:
                        a_actor->AsActorValueOwner()->SetActorValue(RE::ActorValue::kVariable05, ActorStatus::Dying);
                        a_actor->Resurrect(false, true);
                        break;
                    default:
                        break;
                    }
                }
                a_actor->AsActorState()->actorState1.lifeState = RE::ACTOR_LIFE_STATE::kRestrained;
            }
            if (!a_actor->IsPlayerRef() && a_actor->AsActorState()->IsWeaponDrawn()) {
                a_actor->DrawWeaponMagicHands(false);
                if (a_actor->IsSneaking()) {
                    a_actor->AsActorState()->actorState2.forceSneak = false;
                }
            }
            if (a_human) {
                a_actor->SetGraphVariableInt("IsNPC", 0);
                a_actor->SetGraphVariableBool("bHumanoidFootIKDisable", true);
            }
            return true;
        }

        void RestorePreparedActorState(RE::TESQuest* a_owner)
        {
            std::vector<ActorPreparation> restore;
            {
                std::scoped_lock lock{ actorPreparationLock };
                for (auto actor = actorPreparations.begin(); actor != actorPreparations.end();) {
                    if (actor->second.owner != a_owner) {
                        ++actor;
                        continue;
                    }
                    restore.push_back(actor->second);
                    actor = actorPreparations.erase(actor);
                }
            }
            for (const auto& preparation : restore) {
                const auto actor = preparation.actor;
                if (!actor) {
                    continue;
                }
                Registry::Scale::GetSingleton()->RemoveScale(actor);
                if (preparation.hasIsNPC) {
                    actor->SetGraphVariableInt("IsNPC", preparation.isNPC);
                }
                if (preparation.hasHumanoidFootIKDisabled) {
                    actor->SetGraphVariableBool("bHumanoidFootIKDisable", preparation.humanoidFootIKDisabled);
                }
                actor->AsActorState()->actorState1.lifeState = preparation.lifeState == RE::ACTOR_LIFE_STATE::kUnconcious ? RE::ACTOR_LIFE_STATE::kUnconcious : RE::ACTOR_LIFE_STATE::kAlive;
                if (!actor->IsPlayerRef()) {
                    actor->AsActorValueOwner()->SetActorValue(RE::ActorValue::kVariable05, 0.0f);
                }
            }
            if (!restore.empty()) {
                logger::info("Restored {} natively prepared actor(s) for thread {:X}.", restore.size(), a_owner->GetFormID());
            }
        }
    }

    void Instance::RestorePreparedActors(RE::TESQuest* a_linkedQst)
    {
        RestorePreparedActorState(a_linkedQst);
    }

    void Instance::RestorePlayerWeaponAfterEnding(RE::TESQuest* a_linkedQst)
    {
        const auto stateLock = LockState();
        if (playerWeaponControl && playerWeaponControl->owner == a_linkedQst) {
            playerWeaponControl->restoreRequested = true;
            _needsFrameUpdate.store(true, std::memory_order_release);
        }
    }

    void Instance::DiscardPlayerWeaponControl()
    {
        const auto stateLock = LockState();
        playerWeaponControl.reset();
        Hooks::SetWeaponDrawBlocked(false);
    }

    // Saves made mid scene have no thread to restore their actors. Scale persists in SKEE's co-save and life state
    // in the game's save, with the original status in Variable05. Papyrus restores the graph variables. The character
    // controller also keeps the scene's flags, so the actor is locked again until its thread unlocks it, and
    // ReleaseActorAfterLoad then clears them
    void Instance::RestoreActorsAfterLoad()
    {
        const auto faction = const_cast<RE::TESFaction*>(GameForms::AnimatingFaction);
        const auto restore = [&](RE::Actor* a_actor) {
            if (!a_actor || a_actor->GetFactionRank(faction, a_actor->IsPlayerRef()) <= 0) {
                return RE::BSContainer::ForEachResult::kContinue;
            }
            Registry::Scale::GetSingleton()->RemoveScale(a_actor);
            const auto actorState = a_actor->AsActorState();
            if (!a_actor->IsPlayerRef() && actorState->GetLifeState() == RE::ACTOR_LIFE_STATE::kRestrained) {
                const auto values = a_actor->AsActorValueOwner();
                const auto status = static_cast<int32_t>(values->GetActorValue(RE::ActorValue::kVariable05));
                actorState->actorState1.lifeState = status == ActorStatus::Unconscious ? RE::ACTOR_LIFE_STATE::kUnconcious : RE::ACTOR_LIFE_STATE::kAlive;
                values->SetActorValue(RE::ActorValue::kVariable05, 0.0f);
            }
            Collision::CollisionHandler::AddActor(a_actor->GetFormID());
            {
                std::scoped_lock lock{ loadedActorLock };
                if (!std::ranges::contains(loadedActors, a_actor->GetFormID())) {
                    loadedActors.push_back(a_actor->GetFormID());
                }
            }
            logger::info("Restored actor {:X} from a save made mid scene.", a_actor->GetFormID());
            return RE::BSContainer::ForEachResult::kContinue;
        };
        restore(RE::PlayerCharacter::GetSingleton());
        if (const auto processLists = RE::ProcessLists::GetSingleton()) {
            processLists->ForEachHighActor(restore);
        }
    }

    void Instance::ReleaseActorAfterLoad(RE::Actor* a_actor)
    {
        {
            std::scoped_lock lock{ loadedActorLock };
            if (std::erase(loadedActors, a_actor->GetFormID()) == 0) {
                return;
            }
        }
        // Queued, so it runs on the main thread after an unlock the collision handler queued itself. The free spot search
        // reads every actor's bounds from its character controller, which has none while it is out of the world
        SKSE::GetTaskInterface()->AddTask([handle = a_actor->GetHandle()]() {
            const auto actor = handle.get();
            if (!actor) {
                return;
            }
            // Cleared here so this does not depend on what the collision handler's unlock restores
            if (const auto controller = actor->GetCharController()) {
                controller->flags.reset(
                    RE::CHARACTER_FLAGS::kNoGravityOnGround,
                    RE::CHARACTER_FLAGS::kNoSim,
                    RE::CHARACTER_FLAGS::kNotPushablePermanent);
                controller->flags.set(
                    RE::CHARACTER_FLAGS::kSupport,
                    RE::CHARACTER_FLAGS::kCheckSupport);
                controller->context.currentState = RE::hkpCharacterStateType::kOnGround;
            }
            // The thread was stopped without playing the end of the scene. The actor still sits at the scene position,
            // inside the furniture and the other actors
            Util::World::MoveToFreeNavmesh(actor.get());
        });
    }

    void Instance::ClearActorsAfterLoad()
    {
        std::scoped_lock lock{ loadedActorLock };
        loadedActors.clear();
    }

    void Instance::CancelPendingAnimations(RE::TESQuest* a_linkedQst)
    {
        const auto stateLock = LockState();
        {
            std::unique_lock lock{ _mInstances };
            for (auto&& instance : instances) {
                if (instance->linkedQst != a_linkedQst) {
                    continue;
                }
                instance->isEnding = true;
                instance->stageSynchronized = false;
                instance->CancelFixedLengthTimer();
                instance->ReleaseAnimations();
                if (!instance->pendingAnimations.empty()) {
                    logger::info("Cancelled {} pending animation synchronization(s).", instance->pendingAnimations.size());
                    instance->pendingAnimations.clear();
                }
                instance->pendingRecoveries.clear();
                instance->actorRecoveryPreparationBarrier = false;
                instance->playerDialoguePending = false;
                instance->playerSheathePending = false;
                instance->playerSheatheElapsed = 0.0f;
                instance->playerSheathePreviousState = RE::WEAPON_STATE::kSheathed;
                instance->playerSheatheActionSubmitted = false;
                if (instance->GetPosition(RE::PlayerCharacter::GetSingleton())) {
                    VRAnimObjects::Clear(RE::PlayerCharacter::GetSingleton());
                }
                break;
            }
        }
        RestorePreparedActorState(a_linkedQst);
    }

    bool Instance::BeginActorRecovery()
    {
        return !QueueActorRecoveries(true);
    }

    // Player dialogue MUST be waited on. We can race with the engine's dialogue closure handler which
    // leads to the player permanently being stuck since the dialogue handler fails to cleanup properly
    bool Instance::BeginPlayerDialogueWait()
    {
        if (playerDialoguePending) {
            return false;
        }
        const auto player = RE::PlayerCharacter::GetSingleton();
        if (!player || !GetPosition(player) || !IsPlayerDialogueActive()) {
            return true;
        }
        playerDialoguePending = true;
        logger::info("Waiting for player dialogue to finish before preparing actors.");
        return false;
    }

    bool Instance::QueueActorRecoveries(bool a_preparationBarrier)
    {
        if (!pendingRecoveries.empty()) {
            actorRecoveryPreparationBarrier |= a_preparationBarrier;
            return true;
        }
        actorRecoveryPreparationBarrier = a_preparationBarrier;
        for (const auto actor : GetActors()) {
            if (!actor) {
                continue;
            }
            const auto actorState = actor->AsActorState();
            if (actorState->GetKnockState() == RE::KNOCK_STATE_ENUM::kNormal && !actor->IsInRagdollState()) {
                continue;
            }
            pendingRecoveries.emplace_back(actor);
        }
        if (pendingRecoveries.empty()) {
            actorRecoveryPreparationBarrier = false;
            return false;
        }
        logger::info("Queued native recovery for {} actor(s) before {}.", pendingRecoveries.size(), a_preparationBarrier ? "Papyrus preparation" : "animation dispatch");
        return true;
    }

    void Instance::UpdatePendingRecoveries(float a_delta)
    {
        constexpr float recoveryTimeout = 15.0f;
        bool recoveryFailed = false;
        for (auto recovery = pendingRecoveries.begin(); recovery != pendingRecoveries.end();) {
            recovery->elapsed += a_delta;
            const auto actor = recovery->actor;
            if (!actor || !actor->Is3DLoaded() || actor->IsOnMount()) {
                if (actor) {
                    logger::error("Actor {:X} recovery prerequisites failed: loaded={}, mounted={}.", actor->GetFormID(), actor->Is3DLoaded(), actor->IsOnMount());
                } else {
                    logger::error("Actor recovery failed because the actor is unavailable.");
                }
                recoveryFailed = true;
                break;
            }
            if (actor->IsDead()) {
                const auto position = GetPosition(actor);
                if (!position || !PrepareActorForAnimation(linkedQst, actor, position->data.IsHuman()) || actor->IsDead()) {
                    logger::error("Actor {:X} could not be temporarily resurrected for native recovery.", actor->GetFormID());
                    recoveryFailed = true;
                    break;
                }
                logger::info("Temporarily resurrected actor {:X} for native recovery.", actor->GetFormID());
            }
            const auto actorState = actor->AsActorState();
            const auto knockState = actorState->GetKnockState();
            if (knockState == RE::KNOCK_STATE_ENUM::kNormal && !actor->IsInRagdollState()) {
                logger::info("Completed native recovery for actor {:X} after {:.3f}s.", actor->GetFormID(), recovery->elapsed);
                recovery = pendingRecoveries.erase(recovery);
                continue;
            }
            if (recovery->elapsed >= recoveryTimeout) {
                logger::error("Actor {:X} did not complete native recovery after {:.3f}s.", actor->GetFormID(), recovery->elapsed);
                recoveryFailed = true;
                break;
            }
            if (!recovery->getUpEndQueued && knockState == RE::KNOCK_STATE_ENUM::kGetUp) {
                const auto process = actor->GetActorRuntimeData().currentProcess;
                if (!process || !process->InHighProcess() || !actor->GetActorRuntimeData().movementController) {
                    logger::error("Actor {:X} cannot queue native get-up completion without high process and a movement controller.", actor->GetFormID());
                    recoveryFailed = true;
                    break;
                }
                using GetUpEndHandler = bool (*)(void*, RE::Actor*);
                static REL::Relocation<GetUpEndHandler> getUpEndHandler{ REL::VariantID(41799, 42880, 0x722DC0) };
                static_cast<void>(getUpEndHandler(nullptr, actor));
                recovery->getUpRequested = true;
                recovery->getUpEndQueued = true;
                logger::info("Queued native get-up completion for actor {:X}.", actor->GetFormID());
            } else if (!recovery->getUpRequested && actor->IsInRagdollState()) {
                const auto process = actor->GetActorRuntimeData().currentProcess;
                if (!process || !process->InHighProcess() || !actor->GetActorRuntimeData().movementController) {
                    logger::error("Actor {:X} cannot begin native get-up without high process and a movement controller.", actor->GetFormID());
                    recoveryFailed = true;
                    break;
                }
                if (RE::SourceActionMap::DoAction(actor, RE::DEFAULT_OBJECT::kActionGetUp)) {
                    recovery->getUpRequested = true;
                    logger::info("Requested get-up for ragdolled actor {:X}.", actor->GetFormID());
                }
            }
            ++recovery;
        }

        if (!recoveryFailed && !pendingRecoveries.empty()) {
            return;
        }
        const bool preparationBarrier = actorRecoveryPreparationBarrier;
        pendingRecoveries.clear();
        actorRecoveryPreparationBarrier = false;
        if (preparationBarrier) {
            const auto scriptObject = Script::GetScriptObject(linkedQst, "sslThreadModel");
            Script::CallbackPtr callbackPtr{};
            if (!scriptObject || !Script::DispatchMethodCall(scriptObject, "OnNativeActorRecoveryCompleteForRevision", callbackPtr, bool{ !recoveryFailed }, int{ setupRevision })) {
                logger::error("Failed to notify Papyrus of native actor recovery completion for thread {:X}.", linkedQst->GetFormID());
            }
        } else if (recoveryFailed) {
            ReleaseAnimations();
            pendingAnimations.clear();
            const auto scriptObject = Script::GetScriptObject(linkedQst, "sslThreadModel");
            Script::CallbackPtr callbackPtr{};
            if (!scriptObject || !Script::DispatchMethodCall(scriptObject, "OnAnimationSyncFailedForRevision", callbackPtr,
                                     Script::GetProperty<int>(scriptObject, "PlaybackRevision"))) {
                logger::error("Failed to notify Papyrus of actor recovery failure for thread {:X}.", linkedQst->GetFormID());
            }
        }
    }

    // The player's weapon MUST be sheathed before we unequip the weapon, and proceed with the scene.
    // Otherwise you'll run into the annoying sword sheathe skyrim bug
    bool Instance::BeginPlayerSheatheWait()
    {
        if (playerSheathePending) {
            return false;
        }
        const auto player = RE::PlayerCharacter::GetSingleton();
        if (!player || !GetPosition(player)) {
            return true;
        }
        const auto weaponState = player->AsActorState()->GetWeaponState();
        if (!playerWeaponControl || playerWeaponControl->owner != linkedQst || playerWeaponControl->restoreRequested) {
            // A new scene can take over before the previous restore reaches the frame hook.
            // The current sheathed state still belongs to scene preparation in that case.
            const bool wasDrawn = playerWeaponControl ? playerWeaponControl->wasDrawn : WantsWeaponDrawn(weaponState);
            playerWeaponControl = PlayerWeaponControl{ linkedQst, wasDrawn };
        }
        Hooks::SetWeaponDrawBlocked(true);
        if (weaponState == RE::WEAPON_STATE::kSheathed) {
            return true;
        }
        playerSheatheElapsed = 0.0f;
        playerSheathePreviousState = weaponState;
        playerSheatheActionSubmitted = false;
        playerSheathePending = true;
        logger::info("Waiting for the player weapon sheath animation to finish before stripping.");
        return false;
    }

    bool Instance::StartFixedLengthTimer()
    {
        fixedLengthTimer.state = FixedLengthTimer::State::Stopped;
        if (!activeStage || activeStage->GetFixedDuration() == 0.0f) {
            return false;
        }
        const auto duration = activeStage->GetFixedDuration() / 1000.0f;
        fixedLengthTimer.duration = duration;
        fixedLengthTimer.remaining = duration;
        fixedLengthTimer.state = FixedLengthTimer::State::Running;
        UpdateMenuTimerDisplay(duration, duration);
        return true;
    }

    void Instance::CancelFixedLengthTimer()
    {
        fixedLengthTimer.state = FixedLengthTimer::State::Stopped;
    }

    bool Instance::RestartFixedLengthTimer()
    {
        return StartFixedLengthTimer();
    }

    bool Instance::AdjustFixedLengthTimer(float a_delta)
    {
        if (fixedLengthTimer.state == FixedLengthTimer::State::Stopped) {
            return false;
        }
        fixedLengthTimer.remaining += a_delta;
        fixedLengthTimer.state = FixedLengthTimer::State::Running;
        UpdateMenuTimerDisplay(fixedLengthTimer.duration, std::max(0.0f, fixedLengthTimer.remaining));
        return true;
    }

    void Instance::SetFixedLengthTimerPaused(bool a_paused)
    {
        fixedLengthTimer.paused = a_paused;
    }

    bool Instance::ConsumeFixedLengthTimerExpiration()
    {
        if (fixedLengthTimer.state != FixedLengthTimer::State::Expired) {
            return false;
        }
        fixedLengthTimer.state = FixedLengthTimer::State::Stopped;
        return true;
    }

    void Instance::UpdateFixedLengthTimer(float a_delta)
    {
        if (fixedLengthTimer.state != FixedLengthTimer::State::Running || fixedLengthTimer.paused || a_delta <= 0.0f) {
            return;
        }
        fixedLengthTimer.remaining = std::max(0.0f, fixedLengthTimer.remaining - a_delta);
        const auto expired = fixedLengthTimer.remaining <= 0.0f;
        if (expired) {
            fixedLengthTimer.state = FixedLengthTimer::State::Expired;
        }
        UpdateMenuTimerDisplay(fixedLengthTimer.duration, fixedLengthTimer.remaining);
        if (!expired) {
            return;
        }
        const auto scriptObject = Script::GetScriptObject(linkedQst, "sslThreadModel");
        Script::CallbackPtr callbackPtr{};
        if (!scriptObject || !Script::DispatchMethodCall(scriptObject, "OnFixedLengthStageComplete", callbackPtr)) {
            logger::error("Failed to notify Papyrus of fixed-length timer completion for thread {:X}.", linkedQst->GetFormID());
        }
    }

    void Instance::UpdateAnimations(float a_delta)
    {
        if (!_needsFrameUpdate.load(std::memory_order_acquire))
            return;
        const auto stateLock = LockState();
        const bool paused = Util::IsGamePausedOrFrozen();
        if (!paused) {
            ApplyPlayerWeaponRestore();
        }
        std::shared_lock lock{ _mInstances };
        if (instances.empty()) {
            // The last instance can retire before Papyrus finishes redressing the player.
            _needsFrameUpdate.store(playerWeaponControl && playerWeaponControl->restoreRequested, std::memory_order_release);
            return;
        }
        const auto timeoutDelta = paused ? 0.0f : a_delta;
        // The setup grace uses unscaled, non-paused frame time, not VM wake counts.
        const auto preparationDelta = paused ? 0.0f : std::max(0.0f, RE::BSTimer::GetSingleton()->realTimeDelta);
        for (auto&& instance : instances) {
            instance->preparationElapsed += preparationDelta;
            instance->UpdateFixedLengthTimer(timeoutDelta);
            instance->UpdatePendingAnimations(timeoutDelta);
        }
    }

    bool Instance::GetActiveClips(RE::Actor* a_actor, std::vector<ActiveClip>& a_clips) const
    {
        RE::BSAnimationGraphManagerPtr graphManager;
        if (!a_actor->GetAnimationGraphManager(graphManager) || !graphManager) {
            return false;
        }

        auto& runtime = graphManager->GetRuntimeData();
        RE::BSSpinLockGuard lock{ runtime.updateLock };
        const auto graphIndex = SceneGraphIndex(a_actor, runtime.activeGraph);
        if (graphIndex >= graphManager->graphs.size()) {
            return false;
        }

        const auto animationGraph = graphManager->graphs[graphIndex].get();
        if (!animationGraph || !animationGraph->behaviorGraph || !animationGraph->behaviorGraph->isActive) {
            return false;
        }

        const auto activeNodes = *reinterpret_cast<RE::hkArray<RE::hkbNodeInfo>**>(&animationGraph->behaviorGraph->activeNodes);
        if (!activeNodes) {
            a_clips.clear();
            return true;
        }

        // Only the prefix belongs to this sample. Reuse owned string capacity,
        // never a pointer into a behavior graph after releasing its lock.
        size_t captured = 0;
        const auto addClip = [&](RE::hkbClipGenerator* a_clip, int32_t a_index) {
            if (!a_clip || std::ranges::contains(std::span{ a_clips }.first(captured), a_clip, &ActiveClip::generator)) {
                return;
            }
            const auto animationNameAddress = std::bit_cast<std::uintptr_t>(a_clip->animationName) & ~std::uintptr_t{ RE::hkStringPtr::kManaged };
            const auto animationName = reinterpret_cast<const char*>(animationNameAddress);
            if (captured == a_clips.size())
                a_clips.emplace_back();
            auto& clip = a_clips[captured++];
            clip.generator = a_clip;
            clip.nodeIndex = a_index;
            clip.animationName.assign(animationName ? animationName : "");
            clip.localTime = a_clip->localTime;
            clip.weight = a_clip->animationControl ? a_clip->animationControl->weight : 1.0f;
        };

        for (int32_t i = 0; i < activeNodes->size(); ++i)
            addClip(GetNodeClip((*activeNodes)[i]), i);
        a_clips.resize(captured);
        return true;
    }

    void Instance::TryStartAnimations()
    {
        for (auto& pending : pendingAnimations) {
            if (!pending.transitionAcknowledged && pending.retryDelay <= 0.0f) {
                pending.readinessChecks++;
            }
        }
        if (QueueActorRecoveries(false)) {
            return;
        }

        // Exit furniture and other active states once before waiting for stability
        if (!actorPreparationApplied) {
            for (auto& pending : pendingAnimations) {
                if (pending.transitionAcknowledged || pending.retryDelay > 0.0f) {
                    continue;
                }
                pending.actor->StopCombat();
                pending.actor->EndDialogue();
                pending.actor->InterruptCast(false);
                pending.actor->StopInteractingQuick(true);
                pending.actor->NotifyAnimationGraph("IdleFurnitureExit");
                VRAnimObjects::Clear(pending.actor);
                pending.actor->NotifyAnimationGraph("AnimObjectUnequip");
                pending.actor->NotifyAnimationGraph("IdleStop");
                pending.actor->NotifyAnimationGraph("IdleForceDefaultState");
                const auto position = GetPosition(pending.actor);
                const bool human = position && position->data.IsHuman();
                if (position && !human) {
                    pending.actor->NotifyAnimationGraph("ReturnDefaultState");
                    pending.actor->NotifyAnimationGraph("ReturnToDefault");
                    pending.actor->NotifyAnimationGraph("FNISDefault");
                    pending.actor->NotifyAnimationGraph("IdleReturnToDefault");
                    pending.actor->NotifyAnimationGraph("ForceFurnExit");
                    pending.actor->NotifyAnimationGraph("Reset");
                }
                if (const auto process = pending.actor->GetActorRuntimeData().currentProcess) {
                    process->ClearMuzzleFlashes();
                }
                if (!position || !PrepareActorForAnimation(linkedQst, pending.actor, human)) {
                    return;
                }
            }
            actorPreparationApplied = true;
            const auto scriptObject = Script::GetScriptObject(linkedQst, "sslThreadModel");
            Script::CallbackPtr callbackPtr{};
            if (!scriptObject || !Script::DispatchMethodCall(scriptObject, "OnNativeActorsPrepared", callbackPtr)) {
                logger::warn("Failed to notify Papyrus of native actor preparation for thread {:X}.", linkedQst->GetFormID());
            }
            return;
        }

        // Wait for requested activity exits to reach stable actor states
        for (size_t i = 0; i < pendingAnimations.size(); i++) {
            const auto& pending = pendingAnimations[i];
            if (pending.transitionAcknowledged || pending.retryDelay > 0.0f) {
                continue;
            }
            const auto actorState = pending.actor->AsActorState();
            if (actorState->GetSitSleepState() != RE::SIT_SLEEP_STATE::kNormal || actorState->GetKnockState() != RE::KNOCK_STATE_ENUM::kNormal) {
                return;
            }
        }

        // Capture the whole pending group before dispatch. Each retry overwrites
        // its own baseline; acknowledged actors keep theirs for playback verification.
        for (auto& pending : pendingAnimations) {
            if (pending.transitionAcknowledged || pending.retryDelay > 0.0f) {
                continue;
            }
            pending.previousClips.clear();
            if (!GetActiveClips(pending.actor, pending.previousClips)) {
                return;
            }
        }

        // Apply native locks and placement before dispatching each animation event
        for (size_t i = 0; i < pendingAnimations.size(); i++) {
            auto& pending = pendingAnimations[i];
            if (pending.transitionAcknowledged || pending.retryDelay > 0.0f) {
                continue;
            }
            const bool firstDispatch = pending.dispatchAttempts == 0;
            auto placement = Placement::CorrectDrift;
            if (firstDispatch) {
                const auto& actorData = activeScene->GetNthPosition(pending.position).get();
                Collision::CollisionHandler::AddActor(pending.actor->GetFormID());
                const bool scaleChanged = Registry::Scale::GetSingleton()->SetScale(pending.actor, actorData.GetRace(), actorData.GetScale());
                placement = continuingStage && !scaleChanged ? Placement::ReuseExact : Placement::Force;
            }
            ReassertPlacement(pending.position, placement);
            pending.dispatchAttempts++;
            if (!pending.actor->NotifyAnimationGraph(pending.event)) {
                pending.retryDelay = 0.1f;
                continue;
            }
            if (REL::Module::IsVR() && pending.actor->IsPlayerRef()) {
                VRAnimObjects::Apply(pending.actor, pending.event.c_str(), activeStage->GetPositions()[pending.position].GetOffset().ApplyReturn(baseCoordinates));
            }
            pending.transitionAcknowledged = true;
            const auto readinessElapsed = pending.elapsed;
            pending.elapsed = 0.0f;
            logger::debug("Actor {:X} accepted animation event {} after {} dispatch attempt(s), {} readiness check(s), and {:.3f}s.", pending.actor->GetFormID(), pending.event, pending.dispatchAttempts, pending.readinessChecks, readinessElapsed);
        }
    }

    bool Instance::HoldAnimation(PendingAnimation& a_pending)
    {
        RE::BSAnimationGraphManagerPtr graphManager;
        if (!a_pending.actor->GetAnimationGraphManager(graphManager) || !graphManager) {
            return false;
        }

        auto& runtime = graphManager->GetRuntimeData();
        RE::BSSpinLockGuard lock{ runtime.updateLock };
        const auto graphIndex = SceneGraphIndex(a_pending.actor, runtime.activeGraph);
        if (graphIndex >= graphManager->graphs.size()) {
            return false;
        }

        const auto animationGraph = graphManager->graphs[graphIndex].get();
        if (!animationGraph || !animationGraph->behaviorGraph || !animationGraph->behaviorGraph->activeNodes) {
            return false;
        }

        if (auto* clip = FindObservedClip(*animationGraph->behaviorGraph->activeNodes, a_pending)) {
            clip->playbackSpeed = 0.0f;
            clip->localTime = clip->startTime;
            clip->time = clip->startTime;
            if (clip->animationControl) {
                clip->animationControl->playbackSpeed = 0.0f;
                clip->animationControl->localTime = clip->startTime;
            }
            a_pending.playbackHeld = true;
            return true;
        }
        return false;
    }

    bool Instance::ReleaseAnimations()
    {
        if (std::ranges::none_of(pendingAnimations, &PendingAnimation::playbackHeld))
            return false;
        std::vector<RE::BSAnimationGraphManagerPtr> graphManagers;
        // Construct guards in their final slots; moving a guard could unlock the graph.
        std::vector<std::optional<RE::BSSpinLockGuard>> locks(pendingAnimations.size());
        graphManagers.reserve(pendingAnimations.size());

        for (const auto& pending : pendingAnimations) {
            if (!pending.playbackHeld) {
                graphManagers.emplace_back();
                continue;
            }
            RE::BSAnimationGraphManagerPtr graphManager;
            if (!pending.actor->GetAnimationGraphManager(graphManager) || !graphManager) {
                graphManagers.emplace_back();
                continue;
            }
            graphManagers.emplace_back(graphManager);
            locks[graphManagers.size() - 1].emplace(graphManager->GetRuntimeData().updateLock);
        }

        size_t released = 0;
        for (size_t i = 0; i < pendingAnimations.size(); i++) {
            const auto& pending = pendingAnimations[i];
            const auto& graphManager = graphManagers[i];
            if (!pending.playbackHeld || !graphManager) {
                continue;
            }
            const auto& runtime = graphManager->GetRuntimeData();
            const auto graphIndex = SceneGraphIndex(pending.actor, runtime.activeGraph);
            if (graphIndex >= graphManager->graphs.size()) {
                continue;
            }
            const auto animationGraph = graphManager->graphs[graphIndex].get();
            if (!animationGraph || !animationGraph->behaviorGraph || !animationGraph->behaviorGraph->activeNodes) {
                continue;
            }
            if (auto* clip = FindObservedClip(*animationGraph->behaviorGraph->activeNodes, pending)) {
                clip->localTime = clip->startTime;
                clip->time = clip->startTime;
                clip->playbackSpeed = animationPlaybackSpeed;
                if (clip->animationControl) {
                    clip->animationControl->localTime = clip->startTime;
                    clip->animationControl->playbackSpeed = animationPlaybackSpeed;
                }
                ++released;
            }
        }
        return released == pendingAnimations.size();
    }

    void Instance::CheckPlaybackProgress(PendingAnimation& a_pending)
    {
        constexpr float minimumClipWeight = 0.01f;
        constexpr float minimumTimeChange = 0.0001f;
        auto& clips = a_pending.currentClips;
        if (!GetActiveClips(a_pending.actor, clips)) {
            clips.clear();
            a_pending.observedClips.clear();
            return;
        }

        // Keep all eligible candidates for the next sample, even after a hold succeeds.
        size_t kept = 0;
        for (auto& clip : clips) {
            if (clip.animationName.empty() || clip.weight <= minimumClipWeight)
                continue;
            const auto last = std::ranges::find(a_pending.observedClips, clip.generator, &ActiveClip::generator);
            if (last != a_pending.observedClips.end() && last->animationName == clip.animationName) {
                if (!a_pending.playbackHeld && std::abs(clip.localTime - last->localTime) > minimumTimeChange) {
                    a_pending.observedGenerator = clip.generator;
                    a_pending.observedNode = clip.nodeIndex;
                    if (HoldAnimation(a_pending))
                        logger::debug("Actor {:X} held animation clip {} for synchronization.", a_pending.actor->GetFormID(), clip.animationName);
                }
            } else {
                const auto before = std::ranges::find(a_pending.previousClips, clip.generator, &ActiveClip::generator);
                if (before != a_pending.previousClips.end() && before->animationName == clip.animationName &&
                    !(clip.localTime + minimumTimeChange < before->localTime))
                    continue;
            }
            if (&clip != &clips[kept])
                clips[kept] = std::move(clip);
            ++kept;
        }
        clips.resize(kept);
        a_pending.observedClips.swap(clips);
    }

    void Instance::UpdatePendingAnimations(float a_delta)
    {
        constexpr float playerSheatheTimeout = 15.0f;
        constexpr float retryTimeout = 15.0f;
        constexpr float playbackTimeout = 2.0f;

        if (playerDialoguePending) {
            if (IsPlayerDialogueActive()) {
                return;
            }
            playerDialoguePending = false;
            logger::info("Player dialogue finished; continuing actor preparation.");
            const auto scriptObject = Script::GetScriptObject(linkedQst, "sslThreadModel");
            Script::CallbackPtr callbackPtr{};
            if (!scriptObject || !Script::DispatchMethodCall(scriptObject, "OnPlayerDialogueCompleteForRevision", callbackPtr, int{ setupRevision })) {
                logger::error("Failed to notify Papyrus of player dialogue completion for thread {:X}.", linkedQst->GetFormID());
            }
            return;
        }

        if (!pendingRecoveries.empty()) {
            UpdatePendingRecoveries(a_delta);
            return;
        }

        if (playerSheathePending) {
            const auto player = RE::PlayerCharacter::GetSingleton();
            playerSheatheElapsed += a_delta;
            const auto weaponState = player ? player->AsActorState()->GetWeaponState() : RE::WEAPON_STATE::kSheathed;
            const bool sheathed = player && weaponState == RE::WEAPON_STATE::kSheathed;
            const bool timedOut = playerSheatheElapsed >= playerSheatheTimeout;
            if (!sheathed && !timedOut && player) {
                switch (weaponState) {
                case RE::WEAPON_STATE::kDrawn:
                    if (!playerSheatheActionSubmitted || playerSheathePreviousState != RE::WEAPON_STATE::kDrawn) {
                        playerSheatheActionSubmitted = RE::SourceActionMap::DoAction(player, RE::DEFAULT_OBJECT::kActionSheath);
                        if (playerSheatheActionSubmitted) {
                            logger::info("Requested native weapon sheathing for the player.");
                        }
                    }
                    break;
                case RE::WEAPON_STATE::kWantToSheathe:
                case RE::WEAPON_STATE::kSheathing:
                    playerSheatheActionSubmitted = true;
                    break;
                case RE::WEAPON_STATE::kWantToDraw:
                case RE::WEAPON_STATE::kDrawing:
                    playerSheatheActionSubmitted = false;
                    break;
                default:
                    break;
                }
                playerSheathePreviousState = weaponState;
            }
            if (sheathed || timedOut) {
                playerSheathePending = false;
                playerSheatheActionSubmitted = false;
                playerSheathePreviousState = RE::WEAPON_STATE::kSheathed;
                if (!sheathed && timedOut) {
                    logger::error("Player weapon did not finish sheathing after {:.3f}s; cancelling animation startup.", playerSheatheElapsed);
                }
                const auto scriptObject = Script::GetScriptObject(linkedQst, "sslThreadModel");
                Script::CallbackPtr callbackPtr{};
                if (!scriptObject || !Script::DispatchMethodCall(scriptObject, "OnPlayerSheatheCompleteForRevision", callbackPtr, bool{ sheathed }, int{ setupRevision })) {
                    logger::error("Failed to notify Papyrus of player weapon sheath completion for thread {:X}.", linkedQst->GetFormID());
                }
            }
        }

        if (pendingAnimations.empty())
            return;

        bool retryStart = false;
        for (auto& pending : pendingAnimations) {
            pending.elapsed += a_delta;
            if (!pending.transitionAcknowledged) {
                pending.retryDelay -= a_delta;
                retryStart |= pending.elapsed < retryTimeout && pending.retryDelay <= 0.0f;
            }
        }
        if (retryStart) {
            TryStartAnimations();
        }

        bool synchronizationFailed = false;
        for (auto& pending : pendingAnimations) {
            if (!pending.transitionAcknowledged) {
                if (pending.elapsed >= retryTimeout) {
                    logger::error("Actor {:X} did not accept animation event {} after {} dispatch attempt(s), {} readiness check(s), and {:.3f}s.", pending.actor->GetFormID(), pending.event, pending.dispatchAttempts, pending.readinessChecks, pending.elapsed);
                    synchronizationFailed = true;
                }
                continue;
            }
            if (pending.playbackHeld) {
                continue;
            }

            CheckPlaybackProgress(pending);

            if (!pending.playbackHeld && pending.elapsed >= playbackTimeout) {
                logger::warn("Actor {:X} acknowledged animation event {}, but clip playback could not be verified.", pending.actor->GetFormID(), pending.event);
                synchronizationFailed = true;
            }
        }

        if (synchronizationFailed) {
            if (GetPosition(RE::PlayerCharacter::GetSingleton()))
                VRAnimObjects::Clear(RE::PlayerCharacter::GetSingleton());
            ReleaseAnimations();
            pendingAnimations.clear();
            const auto scriptObject = Script::GetScriptObject(linkedQst, "sslThreadModel");
            Script::CallbackPtr callbackPtr{};
            if (!scriptObject || !Script::DispatchMethodCall(scriptObject, "OnAnimationSyncFailedForRevision", callbackPtr,
                                     Script::GetProperty<int>(scriptObject, "PlaybackRevision"))) {
                logger::error("Failed to notify Papyrus of animation synchronization failure for thread {:X}.", linkedQst->GetFormID());
            }
            return;
        }
        if (!pendingAnimations.empty() && std::ranges::all_of(pendingAnimations, &PendingAnimation::playbackHeld)) {
            for (const auto& pending : pendingAnimations) {
                ReassertPlacement(pending.position, Placement::CorrectDrift);
                if (auto* position = GetPosition(pending.actor))
                    position->synchronizedRoot.reset(pending.actor->Get3D());
            }
            // A graph can disappear between hold and release. Force placement next time in that case.
            stageSynchronized = ReleaseAnimations();
            logger::debug("Released {} synchronized animation clips.", pendingAnimations.size());
            pendingAnimations.clear();
            StartFixedLengthTimer();
            const auto scriptObject = Script::GetScriptObject(linkedQst, "sslThreadModel");
            Script::CallbackPtr callbackPtr{};
            if (!scriptObject || !Script::DispatchMethodCall(scriptObject, "OnAnimationSynchronized", callbackPtr)) {
                logger::error("Failed to notify Papyrus of animation synchronization completion for thread {:X}.", linkedQst->GetFormID());
            }
        }
    }

    void Instance::SetAnimationPlaybackSpeed(float playbackSpeed)
    {
        const bool speedChanged = animationPlaybackSpeed != playbackSpeed;
        if (!speedChanged && !speedRetryPending)
            return;
        animationPlaybackSpeed = playbackSpeed;
        struct LockedGraph
        {
            Position* position;
            RE::BSAnimationGraphManagerPtr graphMgr;
            std::optional<RE::BSSpinLockGuard> lock;
        };
        // Construct guards in their final slots. No moves or per-actor allocations.
        std::vector<LockedGraph> lockedGraphs(positions.size());
        size_t lockedCount = 0;

        for (auto& position : positions) {
            if (!speedChanged && !position.playbackSpeedPending) {
                continue;
            }
            const auto* actor = position.data.GetActor();
            if (!actor) {
                position.playbackSpeedPending = false;
                continue;
            }
            position.playbackSpeedPending = true;

            RE::BSAnimationGraphManagerPtr graphMgr;
            if (!actor->GetAnimationGraphManager(graphMgr) || !graphMgr) {
                continue;
            }

            auto& runtime = graphMgr->GetRuntimeData();
            auto& graph = lockedGraphs[lockedCount++];
            graph.position = &position;
            graph.graphMgr = graphMgr;
            graph.lock.emplace(runtime.updateLock);
        }

        for (auto& [position, graphMgr, lock] : std::span{ lockedGraphs }.first(lockedCount)) {
            auto& runtime = graphMgr->GetRuntimeData();
            const auto activeGraph = SceneGraphIndex(position->data.GetActor(), runtime.activeGraph);
            if (activeGraph >= graphMgr->graphs.size()) {
                continue;
            }

            RE::BShkbAnimationGraph* animationGraph = graphMgr->graphs[activeGraph].get();
            if (!animationGraph || !animationGraph->behaviorGraph) {
                continue;
            }

            auto* activeNodes = *reinterpret_cast<RE::hkArray<RE::hkbNodeInfo>**>(
                &animationGraph->behaviorGraph->activeNodes);
            if (!activeNodes) {
                continue;
            }

            for (const RE::hkbNodeInfo& activeNode : *activeNodes) {
                auto* clip = GetNodeClip(activeNode);
                if (!clip) {
                    continue;
                }
                const bool held = std::ranges::any_of(pendingAnimations, [&](const auto& pending) {
                    return pending.playbackHeld && pending.observedGenerator == clip;
                });
                clip->playbackSpeed = held ? 0.0f : playbackSpeed;
                if (clip->animationControl) {
                    clip->animationControl->playbackSpeed = clip->playbackSpeed;
                }
                position->playbackSpeedPending = false;
            }
        }
        speedRetryPending = std::ranges::any_of(positions, &Position::playbackSpeedPending);
    }
}  // namespace Thread
