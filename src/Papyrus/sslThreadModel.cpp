#include "sslThreadModel.h"
#include "sslSystemConfig.h"

#include "Registry/Library.h"
#include "Registry/Stats.h"
#include "Registry/Util/RayCast.h"
#include "Registry/Util/RayCast/ObjectBound.h"
#include "Thread/Collision/CollisionHandler.h"
#include "Thread/Interaction/Interaction.h"
#include "Thread/Interface/SceneHUD.h"
#include "Thread/Thread.h"
#include "Thread/Interface/SceneHUD.h"
#include "UserData/StripData.h"
#include "Util/Script.h"
#include "Util/StringUtil.h"
#include "Util/World.h"

#include <limits>

#undef GetObject  // WinGDI macro shadows BSScript::Variable::GetObject.

using Offset = Registry::CoordinateType;

namespace Papyrus::ThreadModel
{
#define GET_INSTANCE(ret)                                         \
    auto instance = Thread::Instance::GetInstance(a_qst);         \
    if (!instance) {                                              \
        a_vm->TraceStack("Thread instance not found", a_stackID); \
        return ret;                                               \
    }

    namespace ActorAlias
    {
#define GET_POSITION(ret)                                                                     \
    const auto actor = a_alias->GetActorReference();                                          \
    if (!actor) {                                                                             \
        a_vm->TraceStack("ReferenceAlias must be filled with an actor reference", a_stackID); \
        return ret;                                                                           \
    }                                                                                         \
    const auto a_qst = a_alias->owningQuest;                                                  \
    GET_INSTANCE(ret);                                                                        \
    auto position = instance->GetPosition(actor);                                             \
    if (!position) {                                                                          \
        a_vm->TraceStack("Position not found", a_stackID);                                    \
        return ret;                                                                           \
    }

        RE::BSFixedString GetActorVoice(ALIASARGS)
        {
            GET_POSITION(RE::BSFixedString{});
            const auto& voice = position->voice;
            return voice ? voice->GetId() : RE::BSFixedString{};
        }

        RE::BSFixedString GetActorExpression(ALIASARGS)
        {
            GET_POSITION(RE::BSFixedString{});
            const auto& expression = position->expression;
            return expression ? expression->GetId() : RE::BSFixedString{};
        }

        void SetActorVoiceImpl(ALIASARGS, RE::BSFixedString a_voice)
        {
            GET_POSITION();
            position->voice = Registry::Library::GetSingleton()->GetVoiceById(a_voice);
        }

        void SetActorExpressionImpl(ALIASARGS, RE::BSFixedString a_expression)
        {
            GET_POSITION();
            position->expression = Registry::Library::GetSingleton()->GetExpressionById(a_expression);
        }

        void SetActorCollisions(ALIASARGS, bool a_enable)
        {
            const auto actor = a_alias->GetActorReference();
            if (!actor) {
                a_vm->TraceStack("Reference is empty or not an actor", a_stackID);
                return;
            }
            const auto handler = Thread::Collision::CollisionHandler::GetSingleton();
            const auto formID = actor->GetFormID();
            if (!a_enable) {
                handler->AddActor(formID);
                // actor->SetCollision(false);
            } else {
                handler->RemoveActor(formID);
                // actor->SetCollision(true);
                Thread::Instance::ReleaseActorAfterLoad(actor);
            }
        }

        std::vector<RE::TESForm*> StripByData(ALIASARGS, int32_t a_stripdata, std::vector<uint32_t> a_defaults, std::vector<uint32_t> a_overwrite)
        {
            return StripByDataEx(a_vm, a_stackID, a_alias, a_stripdata, a_defaults, a_overwrite, {});
        }

        namespace
        {
            enum SceneEquipmentChange : uint8_t
            {
                StripEquipment = 1,
                EquipAccessory = 2,
                UnequipAccessory = 4
            };

            struct SceneEquipmentRefresh
            {
                RE::BGSRefAlias* alias;
                RE::ActorHandle actor;
                uint64_t setupTicket;
                int playbackRevision;
                std::unordered_map<RE::FormID, uint8_t> pending;
                int callbackTicket = 0;
                bool refreshModel = false;
            };

            std::mutex sceneEquipmentMutex;
            std::unordered_map<RE::FormID, SceneEquipmentRefresh> sceneEquipmentRefreshes;
            int nextEquipmentCallback = 0;
            // Mutations are serialized by sceneEquipmentMutex. Most equipment events
            // occur outside scenes and need neither the actor lookup nor the lock.
            std::atomic_size_t pendingEquipmentItems{ 0 };

            bool IsEquipmentPlayback(RE::TESQuest* a_quest, int a_revision)
            {
                const auto script = Script::GetScriptObject(a_quest, "sslThreadModel");
                const auto* revision = script ? script->GetProperty("PlaybackRevision") : nullptr;
                return revision && revision->IsInt() && revision->GetSInt() == a_revision && script->currentState == "Animating";
            }

            bool TrackSceneEquipment(RE::BGSRefAlias* a_alias, RE::Actor* a_actor, int a_revision, RE::FormID a_item, SceneEquipmentChange a_change)
            {
                const auto actor = a_actor->GetHandle();
                std::lock_guard lock(sceneEquipmentMutex);
                const auto it = sceneEquipmentRefreshes.find(a_actor->formID);
                if (it == sceneEquipmentRefreshes.end() || it->second.alias != a_alias || it->second.actor != actor ||
                    it->second.playbackRevision != a_revision) {
                    return false;
                }
                const auto [item, inserted] = it->second.pending.try_emplace(a_item, uint8_t{ 0 });
                item->second |= a_change;
                if (inserted)
                    pendingEquipmentItems.fetch_add(1, std::memory_order_release);
                return true;
            }

            class SceneEquipmentEvents final : public RE::BSTEventSink<RE::TESEquipEvent>
            {
            public:
                RE::BSEventNotifyControl ProcessEvent(const RE::TESEquipEvent* a_event, RE::BSTEventSource<RE::TESEquipEvent>*) override
                {
                    using enum RE::BSEventNotifyControl;
                    if (pendingEquipmentItems.load(std::memory_order_acquire) == 0)
                        return kContinue;
                    auto* actor = a_event && a_event->actor ? a_event->actor->As<RE::Actor>() : nullptr;
                    if (!actor) {
                        return kContinue;
                    }

                    RE::TESQuest* quest;
                    int revision;
                    int ticket;
                    {
                        std::lock_guard lock(sceneEquipmentMutex);
                        const auto it = sceneEquipmentRefreshes.find(actor->formID);
                        if (it == sceneEquipmentRefreshes.end() || it->second.actor != actor->GetHandle()) {
                            return kContinue;
                        }
                        auto& refresh = it->second;
                        const auto item = refresh.pending.find(a_event->baseObject);
                        const uint8_t mask = a_event->equipped ? EquipAccessory : (StripEquipment | UnequipAccessory);
                        if (item == refresh.pending.end() || !(item->second & mask)) {
                            return kContinue;
                        }
                        refresh.refreshModel |= (item->second & mask & StripEquipment) != 0;
                        item->second &= static_cast<uint8_t>(~mask);
                        if (item->second == 0) {
                            refresh.pending.erase(item);
                            pendingEquipmentItems.fetch_sub(1, std::memory_order_release);
                        }
                        if (refresh.callbackTicket != 0) {
                            return kContinue;
                        }
                        if (nextEquipmentCallback == std::numeric_limits<int>::max()) {
                            nextEquipmentCallback = 0;
                        }
                        ticket = refresh.callbackTicket = ++nextEquipmentCallback;
                        quest = refresh.alias->owningQuest;
                        revision = refresh.playbackRevision;
                    }

                    const auto script = Script::GetScriptObject(quest, "sslThreadModel");
                    if (!script || !Script::DispatchMethodCall(script, "OnSceneEquipmentRefresh", Script::CallbackPtr{},
                                       static_cast<RE::Actor*>(actor), int{ revision }, int{ ticket })) {
                        std::lock_guard lock(sceneEquipmentMutex);
                        const auto it = sceneEquipmentRefreshes.find(actor->formID);
                        if (it != sceneEquipmentRefreshes.end() && it->second.callbackTicket == ticket) {
                            it->second.callbackTicket = 0;
                        }
                    }
                    return kContinue;
                }
            };

            void RegisterSceneEquipmentEvents()
            {
                static SceneEquipmentEvents sink;
                static std::once_flag registered;
                std::call_once(registered, [] {
                    RE::ScriptEventSourceHolder::GetSingleton()->AddEventSink<RE::TESEquipEvent>(&sink);
                });
            }
        }

        static std::vector<RE::TESForm*> ApplyStripPolicy(ALIASARGS,
            int32_t a_stripdata,
            const std::vector<uint32_t>& a_defaults,   // use if a_stripData == default
            const std::vector<uint32_t>& a_overwrite,  // use if exists
            std::vector<RE::TESForm*> a_mergewith,      // [HighHeelSpell, WeaponRight, WeaponLeft, Armor...]
            std::optional<int> a_sceneRevision, RE::Actor* a_expectedActor = nullptr, bool a_initialStrip = false)
        {
            using Strip = Registry::Animation::StripParts;
            using SlotMask = RE::BIPED_MODEL::BipedObjectSlot;

            enum MergeIDX
            {
                Spell = 0,
                Right = 1,
                Left = 2,
            };

            if (!a_alias) {
                a_vm->TraceStack("Cannot call StripByDataEx on a none alias", a_stackID);
                return a_mergewith;
            }
            const auto actor = a_alias->GetActorReference();
            if (!actor) {
                a_vm->TraceStack("ReferenceAlias must be filled with an actor reference", a_stackID);
                return a_mergewith;
            }
            if ((a_sceneRevision && actor != a_expectedActor) || !actor->IsHumanoid()) {
                return a_mergewith;
            }
            if (a_mergewith.size() < 3) {
                a_mergewith.resize(3, nullptr);
            }
            REX::EnumSet<Strip> stripnum(static_cast<Strip>(a_stripdata));
            if (stripnum == Strip::None) {
                logger::debug("Using stripping policy: None");
                return a_mergewith;
            }
            uint32_t slots;
            bool weapon;
            if (a_overwrite.size() >= 2) {
                slots = a_overwrite[0];
                weapon = a_overwrite[1];
            } else if (stripnum.all(Strip::All)) {
                slots = static_cast<uint32_t>(-1);
                weapon = true;
            } else {
                if (stripnum.all(Strip::Default) && a_defaults.size() >= 2) {
                    slots = a_defaults[0];
                    weapon = a_defaults[1];
                } else {
                    slots = 0;
                    weapon = 0;
                }
                if (stripnum.all(Strip::Boots)) {
                    slots |= static_cast<uint32_t>(SlotMask::kFeet);
                }
                if (stripnum.all(Strip::Gloves)) {
                    slots |= static_cast<uint32_t>(SlotMask::kHands);
                }
                if (stripnum.all(Strip::Helmet)) {
                    slots |= static_cast<uint32_t>(SlotMask::kHead);
                }
            }
            const auto stripconfig = UserData::StripData::GetSingleton();
            const auto manager = RE::ActorEquipManager::GetSingleton();
            // Only changed inventory entries carry worn extra data. Finish the
            // snapshot before unequipping, retaining GetInventory's pointer order.
            std::vector<RE::TESBoundObject*> worn;
            if (const auto changes = actor->GetInventoryChanges(); changes && changes->entryList) {
                for (const auto* entry : *changes->entryList) {
                    if (entry && entry->object && entry->IsWorn())
                        worn.push_back(entry->object);
                }
            }
            std::ranges::sort(worn, std::less<RE::TESBoundObject*>{});
            worn.erase(std::unique(worn.begin(), worn.end()), worn.end());
            for (auto* form : worn) {
                switch (stripconfig->CheckStrip(form)) {
                case UserData::Strip::NoStrip:
                    continue;
                case UserData::Strip::Always:
                    break;
                case UserData::Strip::None:
                    if (form->IsWeapon() && !weapon) {
                        continue;
                    } else if (const auto biped = form->As<RE::BGSBipedObjectForm>()) {
                        const auto biped_slots = biped->GetSlotMask().underlying();
                        if ((biped_slots & slots) == 0) {
                            continue;
                        }
                    }
                    break;
                }
                // The equipment event, not the engine return value, confirms deferred changes.
                if (a_sceneRevision && !TrackSceneEquipment(a_alias, actor, *a_sceneRevision, form->formID, StripEquipment)) {
                    break;
                }
                if (form->IsWeapon() && actor->GetActorRuntimeData().currentProcess) {
                    if (actor->GetActorRuntimeData().currentProcess->GetEquippedRightHand() == form)
                        a_mergewith[Right] = form;
                    else
                        a_mergewith[Left] = form;
                } else {
                    a_mergewith.push_back(form);
                }
                manager->UnequipObject(actor, form);
            }
            if (spdlog::should_log(spdlog::level::debug)) {
                std::string ids;
                for (const auto* item : a_mergewith) {
                    if (!ids.empty())
                        ids += ", ";
                    ids += std::format("{:X}", item ? item->formID : 0);
                }
                logger::debug("Stripping, Policy: [{:X}, {}], Stripped Equipment: [{}]", weapon, slots, ids);
            }
            if (!a_sceneRevision && (!a_initialStrip || a_mergewith.size() > 3 || a_mergewith[Right] || a_mergewith[Left])) {
                actor->Update3DModel();
            }
            return a_mergewith;
        }

        std::vector<RE::TESForm*> StripForSetup(ALIASARGS, int32_t a_stripdata,
            std::vector<uint32_t> a_defaults, std::vector<uint32_t> a_overwrite)
        {
            return ApplyStripPolicy(a_vm, a_stackID, a_alias, a_stripdata, a_defaults, a_overwrite, {}, std::nullopt, nullptr, true);
        }

        std::vector<RE::TESForm*> StripByDataEx(ALIASARGS, int32_t a_stripdata,
            std::vector<uint32_t> a_defaults, std::vector<uint32_t> a_overwrite, std::vector<RE::TESForm*> a_mergewith)
        {
            return ApplyStripPolicy(a_vm, a_stackID, a_alias, a_stripdata, a_defaults, a_overwrite, std::move(a_mergewith), std::nullopt);
        }

        std::vector<RE::TESForm*> StripByDataForSceneChange(ALIASARGS, int32_t a_stripdata,
            std::vector<uint32_t> a_defaults, std::vector<uint32_t> a_overwrite, std::vector<RE::TESForm*> a_mergewith,
            RE::Actor* a_actor, int a_revision)
        {
            if (!a_alias || !a_actor || a_alias->GetActorReference() != a_actor) {
                return a_mergewith;
            }

            RegisterSceneEquipmentEvents();
            {
                const auto instance = Thread::Instance::GetInstance(a_alias->owningQuest);
                if (!instance || !IsEquipmentPlayback(a_alias->owningQuest, a_revision)) {
                    return a_mergewith;
                }
                const auto actor = a_actor->GetHandle();
                std::lock_guard lock(sceneEquipmentMutex);
                auto& refresh = sceneEquipmentRefreshes[a_actor->formID];
                if (refresh.alias != a_alias || refresh.actor != actor || refresh.setupTicket != instance->GetSetupTicket() ||
                    refresh.playbackRevision != a_revision) {
                    pendingEquipmentItems.fetch_sub(refresh.pending.size(), std::memory_order_release);
                    refresh = SceneEquipmentRefresh{ a_alias, actor, instance->GetSetupTicket(), a_revision };
                }
            }
            return ApplyStripPolicy(a_vm, a_stackID, a_alias, a_stripdata, a_defaults, a_overwrite, std::move(a_mergewith), a_revision, a_actor);
        }

        bool TrackSceneChangeAccessory(ALIASARGS, RE::Actor* a_actor, RE::TESForm* a_item, bool a_equip, int a_revision)
        {
            return a_alias && a_actor && a_item && a_alias->GetActorReference() == a_actor &&
                TrackSceneEquipment(a_alias, a_actor, a_revision, a_item->formID, a_equip ? EquipAccessory : UnequipAccessory);
        }

        void ClearAllSceneEquipmentRefreshes()
        {
            std::lock_guard lock(sceneEquipmentMutex);
            sceneEquipmentRefreshes.clear();
            pendingEquipmentItems.store(0, std::memory_order_release);
        }

        bool ConsumeSceneEquipmentRefresh(RE::TESQuest* a_quest, RE::Actor* a_actor, int a_revision, int a_ticket)
        {
            if (!a_actor || a_ticket <= 0) {
                return false;
            }

            const auto instance = Thread::Instance::GetInstance(a_quest);
            if (!instance || !IsEquipmentPlayback(a_quest, a_revision)) {
                return false;
            }
            bool refreshModel;
            {
                std::lock_guard lock(sceneEquipmentMutex);
                const auto it = sceneEquipmentRefreshes.find(a_actor->formID);
                if (it == sceneEquipmentRefreshes.end()) {
                    return false;
                }
                auto& refresh = it->second;
                if (refresh.callbackTicket != a_ticket || refresh.playbackRevision != a_revision ||
                    refresh.setupTicket != instance->GetSetupTicket() || refresh.actor != a_actor->GetHandle() ||
                    refresh.alias->owningQuest != a_quest || refresh.alias->GetActorReference() != a_actor) {
                    return false;
                }
                refresh.callbackTicket = 0;
                refreshModel = std::exchange(refresh.refreshModel, false);
            }
            if (refreshModel) {
                a_actor->Update3DModel();
            }
            return true;
        }

        void DiscardSceneEquipmentRefreshes(RE::TESQuest* a_quest, int a_revision)
        {
            const auto stateLock = Thread::Instance::LockState();
            std::lock_guard lock(sceneEquipmentMutex);
            std::erase_if(sceneEquipmentRefreshes, [=](const auto& a_entry) {
                if (a_entry.second.alias->owningQuest != a_quest || a_entry.second.playbackRevision != a_revision)
                    return false;
                pendingEquipmentItems.fetch_sub(a_entry.second.pending.size(), std::memory_order_release);
                return true;
            });
        }

        void EnjBarsUpdateSlider(ALIASARGS, float a_enjoyment, RE::BSFixedString a_interactions)
        {
            const auto& a_qst = a_alias->owningQuest;
            GET_INSTANCE();
            instance->EnjBarsUpdateSlider(a_alias->GetActorReference(), a_enjoyment, a_interactions);
        }

        void EnjBarsUpdateValue(ALIASARGS, float a_enjoyment, RE::Actor* a_sampledActor, int32_t a_revision, int32_t a_sequence, bool a_refreshContacts)
        {
            if (!a_sampledActor || a_alias->GetActorReference() != a_sampledActor)
                return;
            auto instance = Thread::Instance::GetInstance(a_alias->owningQuest);
            if (!instance || instance->GetSetupRevision() != a_revision)
                return;
            auto* position = instance->GetPosition(a_sampledActor);
            if (!position || position->hudSampleSequence != a_sequence)
                return;
            position->hudSampleSequence.reset();
            const auto mask = instance->GetCurrentHudMask(*position, a_refreshContacts);
            if (position->hudEnjoyment != a_enjoyment || position->hudInteractionMask != mask ||
                position->publishedHudLayout != instance->GetInteractionLayout())
                instance->EnjBarsUpdateSlider(a_sampledActor, a_enjoyment, {}, mask);
        }

        void RegisterRaiseEnjAttempt(ALIASARGS, float a_nextTimeCycle)
        {
            const auto& a_qst = a_alias->owningQuest;
            GET_INSTANCE();
            instance->RegisterRaiseEnjAttempt(a_alias->GetActorReference(), a_nextTimeCycle);
        }

#undef GET_POSITION
    }  // namespace ActorAlias

    bool CompleteSceneEquipmentRefresh(QUESTARGS, RE::Actor* a_actor, int a_revision, int a_ticket)
    {
        return ActorAlias::ConsumeSceneEquipmentRefresh(a_qst, a_actor, a_revision, a_ticket);
    }

    void DiscardSceneEquipmentRefresh(QUESTARGS, int a_revision)
    {
        ActorAlias::DiscardSceneEquipmentRefreshes(a_qst, a_revision);
    }

    RE::BSFixedString GetActiveScene(QUESTARGS)
    {
        GET_INSTANCE("");
        if (const auto& scene = instance->GetActiveScene()) {
            return scene->GetId();
        }
        a_vm->TraceStack("No active scene", a_stackID);
        return RE::BSFixedString{};
    }

    RE::BSFixedString GetActiveStage(QUESTARGS)
    {
        GET_INSTANCE("");
        if (const auto& stage = instance->GetActiveStage()) {
            return stage->GetId();
        }
        a_vm->TraceStack("No active stage", a_stackID);
        return RE::BSFixedString{};
    }

    bool UseNativeSceneSearch(QUESTARGS)
    {
        const auto script = Script::GetScriptObject(a_qst, "sslThreadModel");
        const auto* type = script ? script->GetTypeInfo() : nullptr;
        return type && (type->name == "sslThreadModel" || type->name == "sslThreadController");
    }

    RE::BSFixedString PickOtherScene(QUESTARGS)
    {
        GET_INSTANCE("");
        const auto* selected = instance->PickOtherScene();
        return selected ? selected->GetId() : RE::BSFixedString{};
    }

    namespace
    {
        uint16_t SimilarityMask(const Registry::TagData& a_tags)
        {
            // Keep the same tag order as sslThreadModel.CheckSpecificStageTags.
            static const std::array<RE::BSFixedString, 13> keys{
                "Oral", "Vaginal", "Anal", "Furniture", "Toys", "Magic", "Lying",
                "Standing", "Forced", "Unconscious", "PosTagged", "PosFast", "PosSlow"
            };
            uint16_t mask = 0;
            for (size_t i = 0; i < keys.size(); ++i) {
                if (a_tags.HasTag(keys[i]))
                    mask |= static_cast<uint16_t>(1u << i);
            }
            return mask;
        }
    }

    std::vector<RE::BSFixedString> FindSimilarSceneStageImpl(QUESTARGS)
    {
        std::vector<RE::BSFixedString> result(2);
        GET_INSTANCE(result);
        const auto* current = instance->GetActiveScene();
        const auto* stage = instance->GetActiveStage();
        if (!current || !stage)
            return result;

        const auto* library = Registry::Library::GetSingleton();
        uint16_t wanted = 0;
        library->ReadScene(current, [&](const auto*) { wanted = SimilarityMask(stage->GetTags()); });
        for (const auto* candidate : instance->GetThreadScenes()) {
            if (candidate->GetId() == current->GetId())
                continue;
            // Resolve the winning ID exactly as the public registry and ResetScene do.
            const auto* scene = library->GetSceneById(candidate->GetId());
            if (!scene || scene->GetNumStages() <= 2 || !instance->CanSelectScene(scene))
                continue;
            library->ReadScene(scene, [&](const auto*) {
                size_t index = 0;
                scene->ForEachStage([&](const auto* next) {
                    if (index++ < 2 || SimilarityMask(next->GetTags()) != wanted)
                        return false;
                    result[0] = scene->GetId();
                    result[1] = next->GetId();
                    return true;
                });
            });
            if (!result[0].empty())
                break;
        }
        return result;
    }

    std::vector<RE::BSFixedString> GetPlayingScenes(QUESTARGS)
    {
        GET_INSTANCE({});
        return instance->GetThreadScenes() | std::views::transform([](const auto* it) { return it->GetId(); }) | std::ranges::to<std::vector>();
    }

    std::vector<RE::Actor*> GetPositions(QUESTARGS)
    {
        GET_INSTANCE({});
        return instance->GetActors();
    }

    std::vector<RE::BSFixedString> AddContextExImpl(RE::TESQuest*, std::vector<RE::BSFixedString> a_oldcontext, std::string a_newcontext)
    {
        const auto list = Util::StringSplit(a_newcontext, ",");
        for (auto&& tag : list) {
            if (!tag.starts_with('!'))
                continue;
            const auto context = RE::BSFixedString(std::string(tag.substr(1)));
            if (std::find(a_oldcontext.begin(), a_oldcontext.end(), context) != a_oldcontext.end())
                continue;
            a_oldcontext.push_back(context);
        }
        return a_oldcontext;
    }

    void CreateInstance(QUESTARGS,
        std::vector<RE::Actor*> a_submissives,
        std::vector<RE::BSFixedString> a_scenesPrimary,
        std::vector<RE::BSFixedString> a_scenesLeadIn,
        std::vector<RE::BSFixedString> a_scenesCustom,
        int a_furniturepref)
    {
        const auto script = Script::GetScriptObject(a_qst, "sslThreadModel");
        if (!script)
            return;
        const int revision = Script::GetProperty<int>(script, "SetupRevision");
        CreateInstanceForRevision(a_vm, a_stackID, a_qst, std::move(a_submissives), std::move(a_scenesPrimary), std::move(a_scenesLeadIn), std::move(a_scenesCustom), a_furniturepref, revision);
    }

    void CreateInstanceForRevision(QUESTARGS,
        std::vector<RE::Actor*> a_submissives,
        std::vector<RE::BSFixedString> a_scenesPrimary,
        std::vector<RE::BSFixedString> a_scenesLeadIn,
        std::vector<RE::BSFixedString> a_scenesCustom,
        int a_furniturepref,
        int a_revision)
    {
        const auto ticket = Thread::Instance::ReserveSetupTicket(a_qst, a_revision);
        if (!ticket)
            return;
        const auto library = Registry::Library::GetSingleton();
        try {
            std::vector<RE::BSFixedString> missing;
            Thread::Instance::SceneMapping scenes{
                library->ResolveSceneIds(a_scenesPrimary, missing),
                library->ResolveSceneIds(a_scenesLeadIn, missing),
                library->ResolveSceneIds(a_scenesCustom, missing)
            };
            for (const auto& id : missing) {
                const auto err = std::format("Invalid scene id {}", id);
                a_vm->TraceStack(err.c_str(), a_stackID);
            }
            const Thread::Instance::FurniturePreference preference{ a_furniturepref };
            std::thread([a_qst, actors = std::move(a_submissives), scenes = std::move(scenes), preference, ticket, a_revision]() mutable {
                Thread::Instance::CreateInstance(a_qst, std::move(actors), scenes, preference, ticket, a_revision);
            }).detach();
        } catch (const std::exception& e) {
            logger::error("Failed to start scene setup: {}", e.what());
            Thread::Instance::FailSetup(a_qst, ticket, a_revision);
        }
    }

    bool HasNativeSetupRequest(RE::TESQuest* a_qst, int a_revision)
    {
        return Thread::Instance::HasSetupRequest(a_qst, a_revision);
    }

    void LogStartupTiming(RE::TESQuest* a_qst, RE::BSFixedString a_phase, int a_revision, float a_elapsed)
    {
        if (a_qst) {
            logger::info("[StartupTiming] Thread {:X} revision={} phase={} elapsed={:.3f}s", a_qst->GetFormID(), a_revision, a_phase, a_elapsed);
        }
    }

    float GetPreparationElapsedTime(QUESTARGS, int a_revision)
    {
        GET_INSTANCE(-1.0f);
        return instance->GetPreparationElapsedTime(a_revision);
    }

    void DestroyInstance(RE::TESQuest* a_qst, bool a_preservePreparedActors)
    {
        Thread::Instance::DestroyInstance(a_qst, a_preservePreparedActors);
    }

    void CancelPendingAnimations(RE::TESQuest* a_qst)
    {
        Thread::Instance::CancelPendingAnimations(a_qst);
    }

    void RestorePlayerWeaponAfterEnding(RE::TESQuest* a_qst)
    {
        Thread::Instance::RestorePlayerWeaponAfterEnding(a_qst);
    }

    bool BeginActorRecovery(QUESTARGS)
    {
        GET_INSTANCE(false);
        return instance->BeginActorRecovery();
    }

    bool BeginPlayerDialogueWait(QUESTARGS)
    {
        GET_INSTANCE(false);
        return instance->BeginPlayerDialogueWait();
    }

    bool BeginPlayerSheatheWait(QUESTARGS)
    {
        GET_INSTANCE(false);
        return instance->BeginPlayerSheatheWait();
    }

    std::vector<RE::BSFixedString> GetLeadInScenes(QUESTARGS)
    {
        GET_INSTANCE({});
        return instance->GetThreadScenes(Thread::Instance::SceneType::LeadIn) | std::views::transform([](const auto* it) { return it->GetId(); }) | std::ranges::to<std::vector>();
    }

    std::vector<RE::BSFixedString> GetPrimaryScenes(QUESTARGS)
    {
        GET_INSTANCE({});
        return instance->GetThreadScenes(Thread::Instance::SceneType::Primary) | std::views::transform([](const auto* it) { return it->GetId(); }) | std::ranges::to<std::vector>();
    }

    std::vector<RE::BSFixedString> GetCustomScenes(QUESTARGS)
    {
        GET_INSTANCE({});
        return instance->GetThreadScenes(Thread::Instance::SceneType::Custom) | std::views::transform([](const auto* it) { return it->GetId(); }) | std::ranges::to<std::vector>();
    }

    std::vector<RE::BSFixedString> AdvanceScene(QUESTARGS, std::vector<RE::BSFixedString> a_history, RE::BSFixedString a_nextStage)
    {
        GET_INSTANCE(a_history);
        auto stage = instance->GetActiveScene()->GetStageById(a_nextStage);
        if (!stage) {
            a_vm->TraceStack("Invalid stage id", a_stackID);
            return a_history;
        }
        if (instance->GetActiveStage() == stage && !a_history.empty()) {
            instance->RealignActors();
            return a_history;
        }
        instance->AdvanceScene(stage);
        a_history.push_back(stage->GetId());
        return a_history;
    }

    int SelectNextStage(QUESTARGS, std::vector<RE::BSFixedString> a_tags)
    {
        GET_INSTANCE(0);
        const auto& stage = instance->GetActiveStage();
        if (!stage) {
            a_vm->TraceStack("No active stage", a_stackID);
            return 0;
        }
        if (!stage->HasOutgoingEdges())
            return 0;
        Registry::TagData tags{ a_tags };
        std::vector<size_t> cumulative;
        size_t total = 0;
        Registry::Library::GetSingleton()->ReadScene(instance->GetActiveScene(), [&](const auto*) {
            stage->ForEachOutgoingEdge([&](const auto* next) {
                total += static_cast<size_t>(next->GetTags().CountTags(tags)) + 1;
                cumulative.push_back(total);
                return false;
            });
        });
        if (!total)
            return 0;
        const auto roll = Random::draw<size_t>(0, total - 1);
        return static_cast<int>(std::ranges::upper_bound(cumulative, roll) - cumulative.begin());
    }

    bool CanSelectScene(QUESTARGS, RE::BSFixedString a_sceneid)
    {
        GET_INSTANCE(false);
        return instance->CanSelectScene(Registry::Library::GetSingleton()->GetSceneById(a_sceneid));
    }

    bool SetActiveScene(QUESTARGS, RE::BSFixedString a_sceneid)
    {
        GET_INSTANCE(false);
        const auto scene = Registry::Library::GetSingleton()->GetSceneById(a_sceneid);
        if (!scene) {
            a_vm->TraceStack("Invalid scene id", a_stackID);
            return false;
        }
        return instance->SetActiveScene(scene);
    }

    bool ReassignCenter(QUESTARGS, RE::TESObjectREFR* a_centeron)
    {
        GET_INSTANCE(false);
        if (!a_centeron) {
            a_vm->TraceStack("Cannot reassign a none reference center", a_stackID);
            return false;
        }
        return instance->ReplaceCenterRef(a_centeron);
    }

    bool SetNextPermutation(QUESTARGS, RE::Actor* a_position)
    {
        GET_INSTANCE(false);
        return instance->SetNextPermutation(a_position);
    }

    void UpdatePlacement(QUESTARGS, RE::Actor* a_position)
    {
        GET_INSTANCE();
        instance->UpdatePlacement(a_position);
    }

    void MoveActorsAwayFromPlayer(QUESTARGS, bool a_movePlayer)
    {
        GET_INSTANCE();
        Util::World::MoveActorsAwayFromPlayer(instance->GetActors(), a_movePlayer);
    }

    bool GetIsCompatiblecenter(QUESTARGS, RE::BSFixedString a_sceneid, RE::TESObjectREFR* a_center)
    {
        if (!a_center) {
            a_vm->TraceStack("Cannot validate a none reference center", a_stackID);
            return false;
        }
        const auto scene = Registry::Library::GetSingleton()->GetSceneById(a_sceneid);
        if (!scene) {
            a_vm->TraceStack("Invalid scene id", a_stackID);
            return false;
        }
        return scene->IsCompatibleFurniture(a_center);
    }

    void SetAnimationPlaybackSpeed(QUESTARGS, float a_playbackSpeed)
    {
        GET_INSTANCE();
        instance->SetAnimationPlaybackSpeed(a_playbackSpeed);
    }

    bool RestartFixedLengthTimer(QUESTARGS)
    {
        GET_INSTANCE(false);
        return instance->RestartFixedLengthTimer();
    }

    bool AdjustFixedLengthTimer(QUESTARGS, float a_delta)
    {
        GET_INSTANCE(false);
        return instance->AdjustFixedLengthTimer(a_delta);
    }

    void SetFixedLengthTimerPaused(QUESTARGS, bool a_paused)
    {
        GET_INSTANCE();
        instance->SetFixedLengthTimerPaused(a_paused);
    }

    bool ConsumeFixedLengthTimerExpiration(QUESTARGS)
    {
        GET_INSTANCE(false);
        return instance->ConsumeFixedLengthTimerExpiration();
    }

    namespace
    {
        struct StageCounts
        {
            int vaginal = 0;
            int anal = 0;
            int oral = 0;
        };

        StageCounts CountPlayedStages(const Registry::Animation::Scene* a_scene, const std::vector<RE::BSFixedString>& a_playedStages)
        {
            StageCounts counts;
            Registry::Library::GetSingleton()->ReadScene(a_scene, [&](const auto* scene) {
                for (const auto& id : a_playedStages) {
                    if (const auto* stage = scene->GetStageById(id)) {
                        counts.vaginal += stage->GetTags().HasTag(Registry::Tag::Vaginal);
                        counts.anal += stage->GetTags().HasTag(Registry::Tag::Anal);
                        counts.oral += stage->GetTags().HasTag(Registry::Tag::Oral);
                    }
                }
            });
            return counts;
        }
    }

    void AddExperience(QUESTARGS, std::vector<RE::Actor*> a_positions, RE::BSFixedString a_scene, std::vector<RE::BSFixedString> a_playedstages)
    {
        const auto scene = Registry::Library::GetSingleton()->GetSceneById(a_scene);
        if (!scene) {
            a_vm->TraceStack("Invalid scene id", a_stackID);
            return;
        } else if (scene->GetNumPositions() != a_positions.size()) {
            a_vm->TraceStack("Position cound does not match scene position count", a_stackID);
            return;
        }
        const auto [vaginal, anal, oral] = CountPlayedStages(scene, a_playedstages);
        const auto statdata = Registry::Statistics::StatisticsData::GetSingleton();
        for (auto&& p : a_positions) {
            if (!p)
                continue;

            auto statsAccess = statdata->GetStatistics(p);

            auto& stats = statsAccess.Get();
            stats.AddStatistic(stats.XP_Vaginal, vaginal * 1.25f);
            stats.AddStatistic(stats.XP_Anal, anal * 1.25f);
            stats.AddStatistic(stats.XP_Oral, oral * 1.25f);
        }
    }

    void UpdateStatistics(QUESTARGS, RE::Actor* a_actor, std::vector<RE::Actor*> a_positions, RE::BSFixedString a_scene, std::vector<RE::BSFixedString> a_playedstages, float a_time)
    {
        if (!a_actor) {
            a_vm->TraceStack("Actor is none", a_stackID);
            return;
        }
        const auto scene = Registry::Library::GetSingleton()->GetSceneById(a_scene);
        if (!scene) {
            a_vm->TraceStack("Invalid scene id", a_stackID);
            return;
        } else if (scene->GetNumPositions() != a_positions.size()) {
            a_vm->TraceStack("Position cound does not match scene position count", a_stackID);
            return;
        }
        const auto [vaginal, anal, oral] = CountPlayedStages(scene, a_playedstages);
        auto statsAccess = Registry::Statistics::StatisticsData::GetSingleton()->GetStatistics(a_actor);
        auto& stats = statsAccess.Get();
        stats.SetStatistic(stats.LastUpdate_GameTime, RE::Calendar::GetSingleton()->GetCurrentGameTime());
        stats.AddStatistic(stats.SecondsInScene, a_time);
        stats.AddStatistic(stats.TimesTotal, 1);
        if (scene->GetNumPositions() == 1) {
            stats.AddStatistic(stats.TimesMasturbated, 1);
            if (scene->GetNumSubmissives() == 1) {
                stats.AddStatistic(stats.TimesSubmissive, 1);
            }
        } else {
            int sub = 0;
            for (size_t i = 0; i < a_positions.size(); i++) {
                if (!a_positions[i])
                    continue;
                if (a_positions[i] == a_actor) {
                    const auto& p = scene->GetNthPosition(i);
                    if (p.IsSubmissive())
                        sub = 1;
                    continue;
                }
                if (sub != 1 && scene->GetNthPosition(i).IsSubmissive()) {
                    sub = -1;
                }
                if (a_positions[i]->IsHumanoid()) {
                    switch (Registry::GetSex(a_positions[i])) {
                    case Registry::Sex::Male:
                        stats.AddStatistic(stats.PartnersMale, 1);
                        break;
                    case Registry::Sex::Female:
                        stats.AddStatistic(stats.PartnersFemale, 1);
                        break;
                    case Registry::Sex::Futa:
                        stats.AddStatistic(stats.PartnersFuta, 1);
                        break;
                    }
                } else {
                    stats.AddStatistic(stats.PartnersCreature, 1);
                }
            }
            switch (sub) {
            case -1:
                stats.AddStatistic(stats.TimesDominant, 1);
                break;
            case 1:
                stats.AddStatistic(stats.TimesSubmissive, 1);
                break;
            }
        }
        if (vaginal) {
            stats.AddStatistic(stats.TimesVaginal, 1);
            stats.AddStatistic(stats.XP_Vaginal, vaginal * 1.25f);
        }
        if (anal) {
            stats.AddStatistic(stats.TimesAnal, 1);
            stats.AddStatistic(stats.XP_Anal, anal * 1.25f);
        }
        if (oral) {
            stats.AddStatistic(stats.TimesOral, 1);
            stats.AddStatistic(stats.XP_Oral, oral * 1.25f);
        }
    }

    // ---------------------------------------------- //
    //                  INTERACTIONS                  //
    // ---------------------------------------------- //

    bool IsCollisionRegistered(QUESTARGS)
    {
        GET_INSTANCE(false);
        return Thread::Interaction::IsCollisionRegistered(instance.get());
    }

    void UnregisterCollision(QUESTARGS)
    {
        GET_INSTANCE();
        Thread::Interaction::UnregisterCollision(instance.get());
    }

    std::vector<bool> GetInteractionFlagsImpl(QUESTARGS, RE::Actor* a_actor, RE::Actor* a_partner)
    {
        GET_INSTANCE(std::vector<bool>(Thread::Interaction::kInterTypeCount, false));
        return Thread::Interaction::GetInteractionFlagsImpl(instance.get(), a_actor, a_partner);
    }

    std::vector<int32_t> GetActiveInterTypesImpl(QUESTARGS, RE::Actor* a_actor, RE::Actor* a_partner)
    {
        GET_INSTANCE({});
        return Thread::Interaction::GetActiveInterTypesImpl(instance.get(), a_actor, a_partner);
    }

    bool HasActiveInteractionImpl(QUESTARGS, RE::Actor* a_actor, RE::Actor* a_partner, int32_t a_interType)
    {
        GET_INSTANCE(false);
        return Thread::Interaction::HasActiveInteractionImpl(instance.get(), a_actor, a_partner, a_interType);
    }

    bool HasActiveInteractionAllImpl(QUESTARGS, RE::Actor* a_actor, std::vector<int32_t> a_interTypes)
    {
        GET_INSTANCE(false);
        return Thread::Interaction::HasActiveInteractionAllImpl(instance.get(), a_actor, a_interTypes);
    }

    bool HasActiveInteractionAnyImpl(QUESTARGS, RE::Actor* a_actor, std::vector<int32_t> a_interTypes)
    {
        GET_INSTANCE(false);
        return Thread::Interaction::HasActiveInteractionAnyImpl(instance.get(), a_actor, a_interTypes);
    }

    RE::Actor* GetPartnerByInteractionTypeImpl(QUESTARGS, RE::Actor* a_actor, int32_t a_interType)
    {
        GET_INSTANCE(nullptr);
        return Thread::Interaction::GetPartnerByInteractionTypeImpl(instance.get(), a_actor, a_interType);
    }

    std::vector<RE::Actor*> GetPartnersByInteractionTypeImpl(QUESTARGS, RE::Actor* a_actor, int32_t a_interType)
    {
        GET_INSTANCE({});
        return Thread::Interaction::GetPartnersByInteractionTypeImpl(instance.get(), a_actor, a_interType);
    }

    float GetInteractionVelocityImpl(QUESTARGS, RE::Actor* a_actor, RE::Actor* a_partner, int32_t a_interType)
    {
        GET_INSTANCE(0.0f);
        return Thread::Interaction::GetInteractionVelocityImpl(instance.get(), a_actor, a_partner, a_interType);
    }

    std::vector<bool> SampleActorInteractions(QUESTARGS, RE::Actor* a_actor, bool a_captureHud, int32_t a_revision, int32_t a_sequence)
    {
        GET_INSTANCE(std::vector<bool>(Thread::Interaction::kInterTypeCount, false));
        auto flags = Thread::Interaction::GetInteractionFlagsImpl(instance.get(), a_actor, nullptr);
        if (a_actor && a_captureHud && instance->GetSetupRevision() == a_revision) {
            if (auto* position = instance->GetPosition(a_actor)) {
                position->sampledInteractionMask = Thread::Interaction::InteractionMask(flags);
                position->sampledInteractionLayout = instance->GetInteractionLayout();
                position->hudSampleSequence = a_sequence;
            }
        }
        return flags;
    }

    void RegisterInteractionFactor(VM* a_vm)
    {
        // CommonLib normally unwraps self to TESQuest*. That loses the script class
        // when a mod derives a controller and overrides CalcInterVelocityFactor.
        using Binding = RE::NativeFunction<decltype(CalcInteractionFactorImpl)>;
        class FactorBinding final : public Binding
        {
        public:
            using Binding::Binding;

            bool MarshallAndDispatch(RE::BSScript::Variable& a_self, RE::BSScript::Internal::VirtualMachine& a_dispatchVM,
                RE::VMStackID a_stack, RE::BSScript::Variable& a_result, const RE::BSScript::StackFrame& a_frame) const override
            {
                const auto self = a_self.IsObject() ? a_self.GetObject() : nullptr;
                const auto* type = self ? self->GetTypeInfo() : nullptr;
                if (!type || (type->name != "sslThreadModel" && type->name != "sslThreadController")) {
                    a_result.SetFloat(-1.0f);
                    return true;
                }
                return Binding::MarshallAndDispatch(a_self, a_dispatchVM, a_stack, a_result, a_frame);
            }
        };
        a_vm->BindNativeMethod(new FactorBinding("CalcInteractionFactorImpl", "sslThreadModel", CalcInteractionFactorImpl));
        a_vm->SetCallableFromTasklets("sslThreadModel", "CalcInteractionFactorImpl", true);
    }

    float CalcInteractionFactorImpl(QUESTARGS, RE::Actor* a_actor, std::vector<bool> a_flags)
    {
        float total = 0.25f;
        if (std::ranges::find(a_flags, true) == a_flags.end())
            return total;
        auto instance = Thread::Instance::GetInstance(a_qst);
        bool registered = false;
        const auto velocities = Thread::Interaction::GetActorInteractionVelocities(instance.get(), a_actor, registered);
        for (size_t i = 0; i < a_flags.size(); ++i) {
            if (!a_flags[i])
                continue;
            const float velocity = i < velocities.size() ? velocities[i] : 0.0f;
            const float multiplier = registered ? std::clamp(1.0f + velocity / (velocity + 10.0f), 1.0f, 4.0f) : 1.5f;
            const float weight = SystemConfig::GetEnjoymentFactor(nullptr, static_cast<int32_t>(i));
            total += (0.25f + weight / 5.0f) * multiplier;
        }
        return total;
    }

    RE::BSFixedString GetInteractionStringImpl(QUESTARGS, RE::Actor* a_actor)
    {
        GET_INSTANCE(RE::BSFixedString{});
        return RE::BSFixedString{ Thread::Interaction::GetInteractionStringImpl(instance.get(), a_actor).c_str() };
    }

    std::vector<RE::BSFixedString> GetInteractionStringArrayImpl(QUESTARGS, RE::Actor* a_actor)
    {
        GET_INSTANCE({});
        return Thread::Interaction::GetInteractionStringArrayImpl(instance.get(), a_actor);
    }

    int GetSchlongSizeTierImpl(QUESTARGS, RE::Actor* a_actor)
    {
        GET_INSTANCE(-1);
        return Thread::Interaction::GetSchlongSizeTierImpl(instance.get(), a_actor);
    }

    // ---------------------------------------------- //
    //                   SCENE HUD                    //
    // ---------------------------------------------- //

    void InitSceneHUDImpl(QUESTARGS)
    {
        GET_INSTANCE();
        return instance->InitSceneHUDImpl();
    }
    void SetSpeedHotkeysEnabled(QUESTARGS, bool a_enabled)
    {
        Thread::Interface::SceneHUD::GetSingleton().SetSpeedControl(a_qst, a_enabled);
    }

    void DestroySceneHUDImpl(QUESTARGS)
    {
        GET_INSTANCE();
        return instance->DestroySceneHUDImpl();
    }

    void SetFocusSceneHUDImpl(QUESTARGS, bool a_focused)
    {
        GET_INSTANCE();
        return instance->SetFocusSceneHUDImpl(a_focused);
    }

    bool PrepareSceneSelectImpl(QUESTARGS)
    {
        return Thread::Interface::SceneHUD::GetSingleton().PrepareSceneSelect(a_qst);
    }

    bool OpenSceneSelectImpl(QUESTARGS)
    {
        return Thread::Interface::SceneHUD::GetSingleton().OpenSceneSelect(a_qst);
    }

    bool OpenExternalSceneSelectImpl(QUESTARGS)
    {
        return Thread::Interface::SceneHUD::GetSingleton().OpenExternalSceneSelect(a_qst);
    }

    bool IsExternalSceneSelectCurrentImpl(QUESTARGS, int a_ticket)
    {
        return Thread::Interface::SceneHUD::GetSingleton().IsExternalSceneSelectCurrent(a_qst, a_ticket);
    }

    bool CloseExternalSceneSelectImpl(QUESTARGS, int a_ticket)
    {
        return a_ticket >= 0 && Thread::Interface::SceneHUD::GetSingleton().CloseExternalSceneSelect(a_qst, a_ticket);
    }

    bool OpenSceneSelectorVRImpl(QUESTARGS)
    {
        if (!REL::Module::IsVR())
            return false;
        GET_INSTANCE(false);
        auto* hud = Thread::Interface::SceneHUD::GetSingleton().GetForThread(a_qst);
        if (!hud)
            return false;
        hud->SetFocus(true);
        if (!hud->IsPanelOpen(Thread::Interface::PanelId::kSceneSelect))
            hud->OpenPanel(Thread::Interface::PanelId::kSceneSelect);
        return hud->IsPanelOpen(Thread::Interface::PanelId::kSceneSelect);
    }

    void UpdateMenuTimerDisplay(QUESTARGS, float a_duration, float a_time)
    {
        GET_INSTANCE();
        instance->UpdateMenuTimerDisplay(a_duration, a_time);
    }

    void OnStageChangedUpdateHUD(QUESTARGS)
    {
        GET_INSTANCE();
        return instance->OnStageChangedUpdateHUD();
    }

    void EnjBarsChangeHighlightedPartner(QUESTARGS, RE::Actor* a_actor)
    {
        GET_INSTANCE();
        return instance->EnjBarsChangeHighlightedPartner(a_actor);
    }

    bool OpenStageSelectMenuImpl(QUESTARGS)
    {
        GET_INSTANCE(false);
        return instance->OpenStageSelectMenuImpl();
    }

    void SetVisibilitySceneGraphImpl(QUESTARGS, bool a_open)
    {
        GET_INSTANCE();
        return instance->SetVisibilitySceneGraphImpl(a_open);
    }

}  // namespace Papyrus::ThreadModel
