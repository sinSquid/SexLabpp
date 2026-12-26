#pragma once

#include <set>
#include <span>

#include "Registry/Library.h"
#include "Thread/Interaction/NiSurface/CollisionManager.h"

namespace Thread
{
    class Instance
    {
        constexpr static const char* CENTER_REF_NAME{ "CenterAlias" };

      public:
        enum class FurniturePreference
        {
            Disallow = 0,
            Allow = 1,
            Prefer = 2,
        };

        enum SceneType
        {
            Primary = 0,
            LeadIn,
            Custom,

            Total
        };

        struct FurnitureCandidate
        {
            RE::TESObjectREFR* ref{ nullptr };
            Registry::FurnitureOffset offset{};
            std::optional<Registry::Coordinate> worldCoordinates{};
            RE::FormID displayFormId{ 0 };
        };

        using FurnitureMapping = std::vector<FurnitureCandidate>;
        using SceneMapping = std::array<std::vector<const Registry::Animation::Scene*>, SceneType::Total>;

      public:
        struct Position
        {
            Position(RE::BGSRefAlias* alias, RE::Actor* actor, bool submissive, bool dominant);

            RE::BGSRefAlias* alias;
            Registry::ActorFragment data;
            const Registry::Voice* voice{ nullptr };
            const Registry::Expression* expression{ nullptr };
            std::optional<float> ghostAlpha{ std::nullopt };
            uint32_t availableSlots{ 0 };
            bool playbackSpeedPending{ false };
            RE::NiPointer<RE::NiAVObject> synchronizedRoot;  // Prevent address reuse across a skeleton reload.
            uint32_t sampledInteractionMask{ 0 };
            uint64_t sampledInteractionLayout{ 0 };
            uint64_t publishedHudLayout{ 0 };
            std::optional<int32_t> hudSampleSequence;
            float hudEnjoyment{ 0.0f };
            RE::BSFixedString hudInteractionText;
            std::optional<uint32_t> hudInteractionMask;
        };

        struct Center
        {
            Center(RE::BGSRefAlias* alias) :
              alias(alias) {}
            ~Center() = default;

            void SetReference(RE::TESObjectREFR* a_ref, Registry::FurnitureOffset a_offset, std::optional<Registry::Coordinate> a_worldCoord = std::nullopt);
            RE::TESObjectREFR* GetRef() const { return alias->GetReference(); }
            Registry::Coordinate GetCoordinates() const { return playerCoordinates ? *playerCoordinates : Registry::Coordinate(GetRef()); }
            Registry::Coordinate GetBaseCoordinates() const;

            RE::BGSRefAlias* alias;
            Registry::FurnitureOffset offset{};
            std::optional<Registry::Coordinate> worldCoordinates{};
            std::optional<Registry::Coordinate> playerCoordinates{};
            const Registry::FurnitureDetails* details{ nullptr };
        };

      public:
        // A scoped lookup serializes instance/UI operations with teardown. The
        // pointer cannot escape implicitly after its state lock is released.
        class Access
        {
          public:
            Access(std::unique_lock<std::recursive_mutex> a_lock, Instance* a_instance) :
              lock(std::move(a_lock)), instance(a_instance) {}
            explicit operator bool() const { return instance != nullptr; }
            Instance* operator->() const { return instance; }
            Instance& operator*() const { return *instance; }
            Instance* get() const { return instance; }

          private:
            std::unique_lock<std::recursive_mutex> lock;
            Instance* instance;
        };

        [[nodiscard]] static std::unique_lock<std::recursive_mutex> LockState() { return std::unique_lock{ _mSetup }; }
        Instance(RE::TESQuest* a_linkedQst, const std::vector<RE::Actor*>& a_submissives, uint64_t a_ticket, int a_revision);
        ~Instance()
        {
            if (wasPublished) {
                UnregisterInstanceNiSurface();
            }
        }

        static uint64_t ReserveSetupTicket(RE::TESQuest* a_linkedQst, int a_revision);
        static bool HasSetupRequest(RE::TESQuest* a_linkedQst, int a_revision);
        static bool IsCurrentSetup(RE::TESQuest* a_linkedQst, uint64_t a_ticket, int a_revision);
        static void FailSetup(RE::TESQuest* a_linkedQst, uint64_t a_ticket, int a_revision);
        static void CreateInstance(RE::TESQuest* a_linkedQst, const std::vector<RE::Actor*> a_submissives, const SceneMapping& a_scenes, FurniturePreference a_furniturePreference, uint64_t a_ticket, int a_revision);
        static void DestroyInstance(RE::TESQuest* a_linkedQst, bool a_preservePreparedActors = false);
        static void CancelPendingAnimations(RE::TESQuest* a_linkedQst);
        static void RestorePlayerWeaponAfterEnding(RE::TESQuest* a_linkedQst);
        static void DiscardPlayerWeaponControl();
        static Access GetInstance(RE::TESQuest* a_linkedQst);
        static Access GetPendingInstance(RE::TESQuest* a_linkedQst);
        static void SelectCenterReference(RE::TESQuest* a_linkedQst, uint64_t a_ticket, size_t a_index);
        static void FinalizeCenterRefSelection(RE::TESQuest* a_linkedQst, uint64_t a_ticket);
        static bool DispatchContinueSetup(RE::TESQuest* a_linkedQst, bool a_result, int a_revision);
        static void UpdateAnimations(float a_delta);
        static void RestoreActorsAfterLoad();
        // For an actor RestoreActorsAfterLoad locked again, once: clears its saved controller flags and moves it off the
        // scene position
        static void ReleaseActorAfterLoad(RE::Actor* a_actor);
        static void ClearActorsAfterLoad();

      public:
        bool HasInstanceNiSurface() const { return GetInstanceNiSurface() != nullptr; }
        std::shared_ptr<Interaction::NiSurface::Scene> GetInstanceNiSurface() const { return Interaction::NiSurface::Manager::Get(linkedQst->GetFormID()); }
        void UnregisterInstanceNiSurface()
        {
            Interaction::NiSurface::Manager::Unregister(linkedQst->GetFormID());
        }

        void AdvanceScene(const Registry::Animation::Stage* a_nextStage);
        bool BeginActorRecovery();
        bool BeginPlayerDialogueWait();
        bool BeginPlayerSheatheWait();
        void RealignActors();
        bool CanSelectScene(const Registry::Animation::Scene* a_scene) const;
        const Registry::Animation::Scene* PickOtherScene() const;
        bool SetActiveScene(const Registry::Animation::Scene* a_scene);
        const Registry::Animation::Scene* GetActiveScene() { return activeScene; }
        const Registry::Animation::Stage* GetActiveStage() { return activeStage; }
        int GetSetupRevision() const { return setupRevision; }
        uint64_t GetInteractionLayout() const { return interactionLayout; }
        uint32_t GetCurrentHudMask(Position& a_position, bool a_refreshContacts = false);
        uint64_t GetSetupTicket() const { return setupTicket; }
        float GetPreparationElapsedTime(int a_revision) const { return a_revision == setupRevision ? static_cast<float>(preparationElapsed) : -1.0f; }
        const std::vector<const Registry::Animation::Scene*>& GetThreadScenes(SceneType a_type) const;
        // The caller retains Instance::Access while reading the view.
        std::span<const Registry::Animation::Scene* const> GetThreadScenes() const;

        const std::vector<RE::Actor*>& GetActors();
        Position* GetPosition(RE::Actor* a_actor);
        void UpdatePlacement(RE::Actor* a_actor);

        RE::TESObjectREFR* GetCenterRef() { return center.GetRef(); }
        Registry::FurnitureType GetFurnitureType() { return center.offset.type; }
        bool ReplaceCenterRef(RE::TESObjectREFR* a_ref);
        void SetCenterRefSelected(size_t a_index);

        void SetAnimationPlaybackSpeed(float playbackSpeed);
        [[nodiscard]] float GetAnimationPlaybackSpeed() const { return animationPlaybackSpeed; }
        bool RestartFixedLengthTimer();
        bool AdjustFixedLengthTimer(float a_delta);
        void SetFixedLengthTimerPaused(bool a_paused);
        bool ConsumeFixedLengthTimerExpiration();
        void OffsetAdjustSet(uint32_t actorFormId, Registry::CoordinateType axis, float value);
        void OffsetAdjustReset(bool hasFurn);

        const Registry::Expression* GetExpression(RE::Actor* a_position);
        void SetExpression(RE::Actor* a_position, const Registry::Expression* a_expression);
        const Registry::Voice* GetVoice(RE::Actor* a_position);
        void SetVoice(RE::Actor* a_position, const Registry::Voice* a_voice);
        int32_t GetUniquePermutations(RE::Actor* a_position);
        int32_t GetCurrentPermutation(RE::Actor* a_position);
        bool SetNextPermutation(RE::Actor* a_position);

        template <typename T>
        T GetThreadProperty(const std::string& a_property);
        template <typename T>
        void SetThreadProperty(const std::string& a_property, T a_val);

        // SceneHUD
        void InitSceneHUDImpl();
        void DestroySceneHUDImpl();
        void SetFocusSceneHUDImpl(bool a_focused);

        void UpdateMenuTimerDisplay(float a_duration, float a_timer);
        void EnjBarsChangeHighlightedPartner(RE::Actor* a_target);
        void EnjBarsUpdateSlider(RE::Actor* a_position, float a_enjoyment, RE::BSFixedString a_interactions, std::optional<uint32_t> a_mask = std::nullopt);
        void RegisterRaiseEnjAttempt(RE::Actor* a_position, float a_nextTimeCycle);
        void OnStageChangedUpdateHUD();

        bool OpenStageSelectMenuImpl();
        void SetVisibilitySceneGraphImpl(bool a_open);

      private:
        struct ActiveClip
        {
            const RE::hkbClipGenerator* generator;
            std::string animationName;
            float localTime;
            float weight;
            int32_t nodeIndex{};
        };

        struct PendingAnimation
        {
            RE::Actor* actor;
            RE::BSFixedString event;
            size_t position;
            std::vector<ActiveClip> previousClips;
            std::vector<ActiveClip> observedClips;
            std::vector<ActiveClip> currentClips;
            const RE::hkbClipGenerator* observedGenerator{ nullptr };
            int32_t observedNode{};
            float elapsed{ 0.0f };
            float retryDelay{ 0.0f };
            uint32_t readinessChecks{ 0 };
            uint8_t dispatchAttempts{ 0 };
            bool transitionAcknowledged{ false };
            bool playbackHeld{ false };
        };

        struct PendingRecovery
        {
            RE::Actor* actor;
            float elapsed{ 0.0f };
            bool getUpRequested{ false };
            bool getUpEndQueued{ false };
        };

        // Used by animation stages that have percise animation play time, to avoid the Papyrus 0.5
        // second poll delay
        struct FixedLengthTimer
        {
            enum class State : uint8_t
            {
                Stopped,
                Running,
                Expired,
            };

            float duration{ 0.0f };
            float remaining{ 0.0f };
            State state{ State::Stopped };
            bool paused{ false };
        };

        RE::TESQuest* linkedQst;
        uint64_t setupTicket{ 0 };
        int setupRevision{ 0 };
        uint64_t interactionLayout{ 1 };
        double preparationElapsed{ 0.0 };
        // Set under _mInstances before publication; unpublished temporaries own no manager entry.
        bool wasPublished{ false };

        Center center;
        std::vector<Position> positions;
        Registry::Coordinate baseCoordinates{};
        std::vector<std::vector<RE::Actor*>> assignments{};
        std::vector<std::vector<RE::Actor*>>::iterator activeAssignment{ assignments.end() };
        const Registry::Animation::Scene* activeScene{ nullptr };
        const Registry::Animation::Stage* activeStage{ nullptr };
        SceneMapping scenes{};
        // Pools are immutable after setup. Resolve overlapping pools in their original order.
        mutable std::optional<size_t> activePoolIndex;
        std::string sceneQueryTags;
        std::optional<Registry::TagDetails> sceneQuery;
        std::set<RE::BSFixedString, Registry::FixedStringCompare> requestedSceneIDs;
        bool MatchesSceneRequest(const Registry::Animation::Scene* a_scene) const;
        std::vector<PendingAnimation> pendingAnimations{};
        bool stageSynchronized{ false };
        bool continuingStage{ false };
        std::vector<PendingRecovery> pendingRecoveries{};
        float playerSheatheElapsed{ 0.0f };
        RE::WEAPON_STATE playerSheathePreviousState{ RE::WEAPON_STATE::kSheathed };
        bool actorPreparationApplied{ false };
        bool actorRecoveryPreparationBarrier{ false };
        bool playerDialoguePending{ false };
        bool playerSheatheActionSubmitted{ false };
        bool playerSheathePending{ false };
        bool isEnding{ false };
        float animationPlaybackSpeed{ 1.0f };
        bool speedRetryPending{ false };
        FixedLengthTimer fixedLengthTimer{};

        // used during center selection through menu
        RE::TESQuest* pendingQst{ nullptr };
        FurnitureMapping pendingFurnitureMap{};
        RE::Actor* pendingCenterAct{ nullptr };

      private:
        enum class CenterSelection
        {
            Actor,
            Furniture,
            SelectionMenu,
        };

        void FinalizeInstanceMake();
        RE::Actor* InitializeReferences(const std::vector<RE::Actor*>& a_submissives);
        std::vector<Registry::ActorFragment> InitializeScenes(const SceneMapping& a_scenes, FurniturePreference a_furniturePreference);
        std::vector<const Registry::Animation::Scene*>& InitializeCenter(RE::Actor* centerAct, FurniturePreference furniturePreference);
        bool InitializeFixedCenter(RE::Actor* centerAct, std::vector<const Registry::Animation::Scene*>& prioScenes, REX::EnumSet<Registry::FurnitureType::Value> sceneTypes);
        CenterSelection GetSelectionMethod(FurniturePreference furniturePreference);
        bool OpenCenterRefMenu();
        FurnitureMapping GetUniqueFurnituesOfTypeInBound(RE::Actor* a_centerAct, REX::EnumSet<Registry::FurnitureType::Value> a_furnitureTypes);
        std::vector<const RE::TESObjectREFR*> GetPositionRefs() const;
        static std::optional<Registry::FurnitureOffset> PickFurnitureOffset(const std::vector<Registry::FurnitureOffset>& a_offsets, const std::function<bool(Registry::FurnitureType)>& a_isCompatible);
        bool GetActiveClips(RE::Actor* a_actor, std::vector<ActiveClip>& a_clips) const;
        bool QueueActorRecoveries(bool a_preparationBarrier);
        void TryStartAnimations();
        bool HoldAnimation(PendingAnimation& a_pending);
        void CheckPlaybackProgress(PendingAnimation& a_pending);
        bool ReleaseAnimations();
        bool StartFixedLengthTimer();
        void CancelFixedLengthTimer();
        void UpdateFixedLengthTimer(float a_delta);
        void UpdatePendingAnimations(float a_delta);
        void UpdatePendingRecoveries(float a_delta);
        enum class Placement { Force, ReuseExact, CorrectDrift };
        void ReassertPlacement(size_t a_position, Placement a_mode);
        static void RestorePreparedActors(RE::TESQuest* a_linkedQst);

      private:
        // Serialize setup/cancellation without retaining the registry lock across engine calls.
        static inline std::recursive_mutex _mSetup{};
        static inline uint64_t nextSetupTicket{ 0 };
        struct SetupRequest
        {
            uint64_t ticket;
            int revision;
        };
        static inline std::unordered_map<RE::TESQuest*, SetupRequest> setupRequests{};
        // Publish work on active-instance insertion or a deferred weapon restore.
        // Only the frame update clears this hint while both owning locks are held.
        static inline std::atomic_bool _needsFrameUpdate{ false };
        static inline std::shared_mutex _mInstances{};
        static inline std::vector<std::unique_ptr<Instance>> instances{};
        static inline std::vector<std::unique_ptr<Instance>> pendingInstances{};
    };

}  // namespace Thread
