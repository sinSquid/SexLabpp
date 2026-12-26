#pragma once

#include <shared_mutex>
#include <span>

#include "Animation/AnimPack.h"
#include "Define/Expression.h"
#include "Define/Fragment.h"
#include "Define/Furniture.h"
#include "Define/Voice.h"

namespace Registry
{
    class Library : public Singleton<Library>
    {
        static constexpr const char* SCENE_PATH{ CONFIGPATH("Registry") };
        static constexpr const char* SCENE_USER_CONFIG{ USER_CONFIGS("Scenes") };

        static constexpr const char* VOICE_PATH{ CONFIGPATH("Voices\\Voices") };
        static constexpr const char* VOICE_PATH_PITCH{ CONFIGPATH("Voices\\Pitch") };
        static constexpr const char* VOICE_SETTING_PATH{ USER_CONFIGS("Voices.yaml") };
        static constexpr const char* VOICE_SETTINGS_CACHES_PATH{ USER_CONFIGS("Voices_NPC.yaml") };

        static constexpr const char* EXPRESSION_PATH{ USER_CONFIGS("Expressions") };
        static constexpr const char* EXPRESSION_LEGACY_CONFIG{ "Data\\SKSE\\Plugins\\SexLab\\" };

        static constexpr const char* CUM_FX_PATH{ "Data\\Textures\\SexLab\\CumFx\\" };
        static constexpr const char* CUM_FX_CONFIG_PATH{ "Data\\Textures\\SexLab\\CumFx\\Configs\\" };

        static constexpr const char* FURNITURE_PATH{ CONFIGPATH("Furniture") };

      public:
        enum class FxType
        {
            Vaginal = 0,
            Anal,
            Oral,
        };
        constexpr static auto NUM_FX_TYPES = magic_enum::enum_count<FxType>();

        // Overlay areas a profile can be drawn on, named after their NiOverride nodes ("Body [ovl0]")
        enum class FxArea : uint8_t
        {
            Face = 1 << 0,
            Body = 1 << 1,
            Hands = 1 << 2,
            Feet = 1 << 3,
        };

        // Areas of a profile whose config does not list any
        constexpr static REX::EnumSet<FxArea> DefaultFxAreas(FxType a_type)
        {
            REX::EnumSet<FxArea> areas{ FxArea::Body, FxArea::Hands, FxArea::Feet };
            if (a_type == FxType::Oral) {
                areas.set(FxArea::Face);
            }
            return areas;
        }

        struct FxProfile
        {
            RE::BSFixedString path;
            uint8_t layerCount;
            REX::EnumSet<FxArea> areas;
        };

        struct FxConfig
        {
            int32_t priority;
            std::vector<RE::TESRace*> races;
            std::array<std::vector<FxProfile>, NUM_FX_TYPES> profiles;
        };

      public:
        _NODISCARD std::vector<const Animation::Scene*> LookupScenes(const std::vector<RE::Actor*>& a_actors, const std::vector<std::string_view>& tags, const std::vector<RE::Actor*>& a_submissives) const;
        _NODISCARD std::vector<const Animation::Scene*> LookupScenesMatching(const std::vector<RE::Actor*>& a_actors, const TagDetails& a_filter,
            const std::vector<RE::Actor*>& a_submissives, const std::vector<std::string_view>& a_tags) const;
        _NODISCARD std::vector<const Animation::Scene*> GetByTags(int32_t a_positions, const std::vector<std::string_view>& a_tags) const;

        _NODISCARD const Animation::AnimPack* GetPackageFromScene(const Animation::Scene* a_scene) const;
        _NODISCARD const Animation::Scene* GetSceneById(const RE::BSFixedString& a_id) const;
        void FilterSceneTags(std::vector<const Animation::Scene*>& a_scenes, const TagDetails& a_query) const;
        void FilterSceneIds(std::vector<RE::BSFixedString>& a_ids) const;
        _NODISCARD std::vector<const Animation::Scene*> ResolveSceneIds(const std::vector<RE::BSFixedString>& a_ids, std::vector<RE::BSFixedString>& a_missing) const;
        _NODISCARD const Animation::Scene* GetSceneByName(const RE::BSFixedString& a_id) const;
        _NODISCARD const Animation::Stage* GetStageById(const RE::BSFixedString& a_id) const;
        _NODISCARD size_t GetSceneCount() const;
        bool ReadScene(const RE::BSFixedString& a_id, const std::function<void(const Animation::Scene*)>& a_func) const;
        void ReadScene(const Animation::Scene* a_scene, const std::function<void(const Animation::Scene*)>& a_func) const;

        // Resolve in input order, including duplicate IDs. Never invoke VM code under the lock.
        template <typename Visitor>
        bool ReadSceneIds(std::span<const RE::BSFixedString> ids, Visitor&& visit) const
        {
            while (!ids.empty()) {
                const auto chunk = ids.first(std::min<size_t>(32, ids.size()));
                const std::shared_lock lock{ _mScenes };
                for (const auto& id : chunk) {
                    const auto it = sceneMap.find(id);
                    if (it == sceneMap.end())
                        return false;
                    visit(static_cast<const Animation::Scene*>(it->second));
                }
                ids = ids.subspan(chunk.size());
            }
            return true;
        }

        uint64_t GetSceneEditRevision() const
        {
            const std::shared_lock lock{ _mScenes };
            return sceneEditRevision;
        }

        // Bound the time writers wait. Visitors must not re-enter the registry.
        template <typename Visitor>
        void ReadSceneBatch(std::span<const Animation::Scene* const> batch, Visitor&& visit) const
        {
            while (!batch.empty()) {
                const auto chunk = batch.first(std::min<size_t>(32, batch.size()));
                const std::shared_lock lock{ _mScenes };
                for (const auto* scene : chunk) {
                    const auto it = scenePackages.find(scene);
                    visit(scene, it == scenePackages.end() ? nullptr : it->second);
                }
                batch = batch.subspan(chunk.size());
            }
        }

        bool EditScene(const RE::BSFixedString& a_id, const std::function<void(Animation::Scene*)>& a_func);
        // nullopt means the ID was absent; false means the callback made no change.
        std::optional<bool> EditSceneIfChanged(const RE::BSFixedString& a_id, const std::function<bool(Animation::Scene*)>& a_func);
        bool EditSceneIfChanged(const Registry::Animation::Scene* a_scene, const std::function<bool(Animation::Scene*)>& a_func);
        void EditScene(const Registry::Animation::Scene* a_scene, const std::function<void(Animation::Scene*)>& a_func);
        bool ForEachPackage(std::function<bool(const Animation::AnimPack*)> a_visitor) const;
        bool ForEachScene(std::function<bool(const Animation::Scene*)> a_visitor) const;

      public:
        std::vector<RE::BSFixedString> GetAllVoiceIds(RaceKey a_race) const;
        bool ForEachVoice(std::function<bool(const Voice&)> a_visitor) const;
        const Voice* GetVoice(RE::Actor* a_actor, const TagDetails& a_tags);
        const Voice* GetVoice(const TagDetails& a_tags) const;
        const Voice* GetVoice(RaceKey a_race) const;
        const Voice* GetVoiceById(RE::BSFixedString a_voice) const;
        std::optional<Voice> GetVoiceSnapshot(RE::BSFixedString a_voice) const;
        bool CreateVoice(RE::BSFixedString a_voice);
        void WriteVoiceToFile(RE::BSFixedString a_voice) const;

        std::vector<RE::Actor*> GetSavedActors() const;
        const Voice* GetSavedVoice(RE::FormID a_key) const;
        void SaveVoice(RE::FormID a_key, RE::BSFixedString a_voice);
        void ClearVoice(RE::FormID a_key);

        RE::TESSound* PickSound(RE::BSFixedString a_voice, LegacyVoice a_legacysetting) const;
        RE::TESSound* PickSound(RE::BSFixedString a_voice, uint32_t a_excitement, REX::EnumSet<VoiceAnnotation> a_annotation) const;
        RE::TESSound* PickOrgasmSound(RE::BSFixedString a_voice, REX::EnumSet<VoiceAnnotation> a_annotation) const;

        void SetVoiceEnabled(RE::BSFixedString a_voice, bool a_enabled);
        void SetVoiceSound(RE::BSFixedString a_voice, LegacyVoice a_legacysetting, RE::TESSound* a_sound);
        void SetVoiceTags(RE::BSFixedString a_voice, const std::vector<RE::BSFixedString>& a_tags);
        void SetVoiceRace(RE::BSFixedString a_voice, const std::vector<RaceKey>& a_races);
        void SetVoiceSex(RE::BSFixedString a_voice, RE::SEXES::SEX a_sex);

      public:
        _NODISCARD const Expression* GetExpressionById(const RE::BSFixedString& a_id) const;
        std::optional<Expression> GetExpressionSnapshot(const RE::BSFixedString& a_id) const;
        _NODISCARD const Expression* GetExpression(const TagDetails& a_details) const;
        bool ForEachExpression(std::function<bool(const Expression&)> a_visitor) const;
        bool CreateExpression(const RE::BSFixedString& a_id);

        void UpdateExpressionValues(RE::BSFixedString a_id, bool a_female, int a_level, std::vector<float> a_values);
        void UpdateExpressionTags(RE::BSFixedString a_id, const TagData& a_newtags);
        void SetExpressionScaling(RE::BSFixedString a_id, Expression::Scaling a_scaling);
        void SetExpressionEnabled(RE::BSFixedString a_id, bool a_enabled);
        bool MarkExpressionEdited(RE::BSFixedString a_id);

      public:
        const FxProfile* PickRandomFxProfile(RE::Actor* a_actor, FxType a_type) const;
        RE::BSFixedString PickRandomFxSet(RE::Actor* a_actor, FxType a_type) const;
        uint8_t GetFxCount(FxType a_type, RE::BSFixedString a_set) const;
        REX::EnumSet<FxArea> GetFxAreas(RE::Actor* a_actor, FxType a_type, RE::BSFixedString a_set) const;

      public:
        _NODISCARD const FurnitureDetails* GetFurnitureDetails(const RE::TESObjectREFR* a_ref) const;

      public:
        void Initialize() noexcept;
        void Save() const noexcept;

      private:
        bool FolderExists(const char* path, bool notifyUser) const;
        void InitializeScenes();
        void InitializeSceneSettings();
        void InitializeFurnitures();
        void InitializeExpressions();
        void InitializeExpressionsImpl();
        void InitializeExpressionsLegacy();
        void InitializeVoice();
        void InitializeVoiceImpl();
        void InitializeVoicePitches();
        void InitializeVoiceSettings();
        void InitializeVoiceCache();
        void InitializeCumFx();
        uint8_t InitializeCumFxType(const fs::path& a_typePath) const;
        std::vector<const FxConfig*> GetFxConfigs(RE::Actor* a_actor, FxType a_type) const;

        bool SaveScenes() const;
        bool SaveExpressions() const;
        bool SaveVoices() const;

      private:
        bool EditSceneIfChangedLocked(const Animation::Scene* a_scene, const std::function<bool(Animation::Scene*)>& a_func);
        mutable std::shared_mutex _mScenes{};
        uint64_t sceneEditRevision{};
        mutable std::mutex _sceneSaveMutex;
        using SceneCountIndex = std::array<std::vector<const Animation::Scene*>, ActorFragment::MAX_ACTOR_COUNT + 1>;
        std::optional<SceneCountIndex> scenesByActorCount;
        using SceneNameIndex = std::unordered_map<RE::BSFixedString, const Animation::Scene*, std::hash<std::string_view>>;
        std::optional<SceneNameIndex> scenesByName;
        std::vector<std::unique_ptr<Animation::AnimPack>> packages;
        std::map<RE::BSFixedString, Animation::Scene*, FixedStringCompare> sceneMap;             // SceneId -> Scene
        std::unordered_map<const Animation::Scene*, const Animation::AnimPack*> scenePackages;
        std::unordered_map<ActorFragment::FragmentHash, std::vector<Animation::Scene*>> scenes;  // Hashes -> Scenes

        mutable std::shared_mutex _mVoice{};
        std::map<RE::BSFixedString, Voice, FixedStringCompare> voices{};
        std::map<RE::FormID, VoicePitch> savedPitches{};   // VoiceType -> Pitch (or fixed Voice)
        std::map<RE::FormID, const Voice*> savedVoices{};  // NPC -> Voice
        std::set<std::string> removedVoiceCacheKeys{};

        mutable std::shared_mutex _mExpressions{};
        std::map<RE::BSFixedString, Expression, FixedStringCompare> expressions{};

        std::vector<FxConfig> fxList;

        mutable std::shared_mutex _mFurniture{};
        FurnitureDetails offsetDefaultBedroll{ FurnitureType::BedRoll, Coordinate(0.0f, 0.0f, 7.5f, glm::radians(180.0f)) };
        FurnitureDetails offsetDefaultBedsingle{ FurnitureType::BedSingle, Coordinate(0.0f, -31.0f, 42.5f, 0.0f) };
        FurnitureDetails offsetDefaultBeddouble{ FurnitureType::BedDouble, Coordinate(0.0f, -31.0f, 42.5f, 0.0f) };
        std::map<RE::BSFixedString, std::unique_ptr<FurnitureDetails>, FixedStringCompare> furnitures;
    };
}
