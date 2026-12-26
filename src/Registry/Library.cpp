#include "Library.h"

#include "Define/RaceKey.h"
#include "Util/StringUtil.h"

namespace Registry
{
    std::vector<const Animation::Scene*> Library::LookupScenes(const std::vector<RE::Actor*>& a_actors, const std::vector<std::string_view>& a_tags, const std::vector<RE::Actor*>& a_submissives) const
    {
        return LookupScenesMatching(a_actors, TagDetails{ a_tags }, a_submissives, a_tags);
    }

    std::vector<const Animation::Scene*> Library::LookupScenesMatching(const std::vector<RE::Actor*>& a_actors, const TagDetails& a_filter,
        const std::vector<RE::Actor*>& a_submissives, const std::vector<std::string_view>& a_tags) const
    {
        const bool traceQuery = Settings::bDebugMode.load(std::memory_order_relaxed) || spdlog::should_log(spdlog::level::debug);
        const auto start = traceQuery ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
        std::vector<ActorFragment> fragments;
        fragments.reserve(std::min<std::size_t>(a_actors.size(), ActorFragment::MAX_ACTOR_COUNT));
        for (auto* actor : a_actors) {
            if (!actor) {
                logger::warn("Warning: NULL Actor passed to LookupScenes");
                continue;
            }
            if (fragments.size() == ActorFragment::MAX_ACTOR_COUNT)
                return {};
            fragments.emplace_back(actor, std::ranges::contains(a_submissives, actor));
        }
        if (fragments.empty())
            return {};
        const auto hash = ActorFragment::MakeFragmentHash(fragments);
        const auto describeTags = [&] { return Util::StringJoin(a_tags, ", "); };
        size_t bucketSize;
        size_t enabled = 0;
        std::vector<const Animation::Scene*> ret;
        {
            std::shared_lock lock{ _mScenes };
            const auto where = scenes.find(hash);
            if (where == scenes.end()) {
                lock.unlock();
                logger::warn("Invalid query: [{} | {} | [{}]]; No animations for given actors", a_actors.size(), hash.to_string(), describeTags());
                return {};
            }
            bucketSize = where->second.size();
            ret.reserve(bucketSize);
            for (const auto* scene : where->second) {
                if (!scene->IsEnabled() || scene->IsPrivate())
                    continue;
                ++enabled;
                if (scene->IsCompatibleTags(a_filter))
                    ret.push_back(scene);
            }
        }
        if (enabled == 0) {
            logger::warn("Invalid query: [{} | {} | [{}]]; 0/{} animations are enabled", a_actors.size(), hash.to_string(), describeTags(), bucketSize);
        } else if (ret.empty()) {
            logger::warn("Invalid query: [{} | {} | [{}]]; 0/{} animations use requested tags", a_actors.size(), hash.to_string(), describeTags(), enabled);
        } else if (traceQuery) {
            const std::chrono::duration<double, std::milli> elapsed = std::chrono::steady_clock::now() - start;
            logger::info("Found {} scenes for query [{} | {} | [{}]] actors in {}ms", ret.size(), a_actors.size(), hash.to_string(), describeTags(), elapsed.count());
        }
        return ret;
    }

    std::vector<const Animation::Scene*> Library::GetByTags(int32_t a_positions, const std::vector<std::string_view>& a_tags) const
    {
        if (a_positions < 1 || static_cast<size_t>(a_positions) > ActorFragment::MAX_ACTOR_COUNT)
            return {};
        TagDetails tags{ a_tags };
        std::vector<const Animation::Scene*> ret;
        const std::shared_lock lock{ _mScenes };
        const auto append = [&](const Animation::Scene* scene) {
            if (scene->IsEnabled() && !scene->IsPrivate() && scene->IsCompatibleTags(tags))
                ret.push_back(scene);
        };
        if (scenesByActorCount) {
            const auto& candidates = (*scenesByActorCount)[a_positions];
            ret.reserve(candidates.size() >> 3);
            for (const auto* scene : candidates)
                append(scene);
        } else {
            // Queries during package publication see the same current winners.
            for (const auto& [id, scene] : sceneMap) {
                if (scene->GetNumPositions() == static_cast<size_t>(a_positions))
                    append(scene);
            }
        }
        return ret;
    }

    const Animation::AnimPack* Library::GetPackageFromScene(const Animation::Scene* a_scene) const
    {
        std::shared_lock lock{ _mScenes };
        const auto where = scenePackages.find(a_scene);
        return where == scenePackages.end() ? nullptr : where->second;
    }

    const Animation::Scene* Library::GetSceneById(const RE::BSFixedString& a_id) const
    {
        std::shared_lock lock{ _mScenes };
        const auto where = sceneMap.find(a_id);
        return where != sceneMap.end() ? where->second : nullptr;
    }

    void Library::FilterSceneTags(std::vector<const Animation::Scene*>& a_scenes, const TagDetails& a_query) const
    {
        const std::shared_lock lock{ _mScenes };
        std::erase_if(a_scenes, [&](const auto* scene) { return !scene->IsCompatibleTags(a_query); });
    }

    void Library::FilterSceneIds(std::vector<RE::BSFixedString>& a_ids) const
    {
        if (a_ids.empty())
            return;
        const std::shared_lock lock{ _mScenes };
        std::erase_if(a_ids, [&](const auto& id) { return !sceneMap.contains(id); });
    }

    std::vector<const Animation::Scene*> Library::ResolveSceneIds(const std::vector<RE::BSFixedString>& a_ids, std::vector<RE::BSFixedString>& a_missing) const
    {
        if (a_ids.empty())
            return {};
        std::vector<const Animation::Scene*> resolved;
        resolved.reserve(a_ids.size());
        const std::shared_lock lock{ _mScenes };
        for (const auto& id : a_ids) {
            const auto where = sceneMap.find(id);
            if (where != sceneMap.end())
                resolved.push_back(where->second);
            else
                a_missing.push_back(id);
        }
        return resolved;
    }

    const Animation::Scene* Library::GetSceneByName(const RE::BSFixedString& a_name) const
    {
        std::shared_lock lock{ _mScenes };
        if (scenesByName) {
            const auto where = scenesByName->find(a_name);
            return where == scenesByName->end() ? nullptr : where->second;
        }
        for (auto&& package : packages) {
            for (auto&& scene : package->GetScenes()) {
                if (a_name == scene->GetName().c_str())
                    return scene.get();
            }
        }
        return nullptr;
    }

    const Animation::Stage* Library::GetStageById(const RE::BSFixedString& a_id) const
    {
        std::shared_lock lock{ _mScenes };
        for (auto&& package : packages) {
            for (auto&& stage : package->GetStages()) {
                if (a_id == stage->GetId())
                    return stage;
            }
        }
        return nullptr;
    }


    size_t Library::GetSceneCount() const
    {
        std::shared_lock lock{ _mScenes };
        return sceneMap.size();
    }

    bool Library::EditScene(const RE::BSFixedString& a_id, const std::function<void(Animation::Scene*)>& a_func)
    {
        auto scene = GetSceneById(a_id);
        if (!scene) {
            logger::error("Scene {} not found", a_id.c_str());
            return false;
        }
        EditScene(scene, a_func);
        return true;
    }

    bool Library::ReadScene(const RE::BSFixedString& a_id, const std::function<void(const Animation::Scene*)>& a_func) const
    {
        const std::shared_lock lock{ _mScenes };
        const auto where = sceneMap.find(a_id);
        if (where == sceneMap.end())
            return false;
        a_func(where->second);
        return true;
    }

    void Library::ReadScene(const Animation::Scene* a_scene, const std::function<void(const Animation::Scene*)>& a_func) const
    {
        const std::shared_lock lock{ _mScenes };
        a_func(a_scene);
    }

    std::optional<bool> Library::EditSceneIfChanged(const RE::BSFixedString& a_id, const std::function<bool(Animation::Scene*)>& a_func)
    {
        const std::unique_lock lock{ _mScenes };
        const auto scene = sceneMap.find(a_id);
        if (scene == sceneMap.end()) {
            logger::error("Scene {} not found", a_id.c_str());
            return std::nullopt;
        }

        return EditSceneIfChangedLocked(scene->second, a_func);
    }

    bool Library::EditSceneIfChanged(const Registry::Animation::Scene* a_scene, const std::function<bool(Animation::Scene*)>& a_func)
    {
        const std::unique_lock lock{ _mScenes };
        return EditSceneIfChangedLocked(a_scene, a_func);
    }

    bool Library::EditSceneIfChangedLocked(const Animation::Scene* a_scene, const std::function<bool(Animation::Scene*)>& a_func)
    {
        const auto owner = scenePackages.find(a_scene);
        const auto package = owner == scenePackages.end() ? nullptr : owner->second;
        // A throwing callback might have modified the scene before it failed.
        const auto previousRevision = a_scene->GetLastEditRevision();
        a_scene->lastEditRevision.store(++sceneEditRevision, std::memory_order_relaxed);
        if (package)
            ++package->editGeneration;
        const bool changed = a_func(const_cast<Animation::Scene*>(a_scene));
        if (!changed) {
            --sceneEditRevision;
            a_scene->lastEditRevision.store(previousRevision, std::memory_order_relaxed);
            if (package)
                --package->editGeneration;
        }
        return changed;
    }

    void Library::EditScene(const Registry::Animation::Scene* a_scene, const std::function<void(Animation::Scene*)>& a_func)
    {
        EditSceneIfChanged(a_scene, [&](auto* scene) {
            a_func(scene);
            return true;
        });
    }

    bool Library::ForEachPackage(std::function<bool(const Animation::AnimPack*)> a_visitor) const
    {
        std::shared_lock lock{ _mScenes };
        for (auto&& package : packages) {
            if (a_visitor(package.get()))
                return true;
        }
        return false;
    }

    bool Library::ForEachScene(std::function<bool(const Animation::Scene*)> a_visitor) const
    {
        std::shared_lock lock{ _mScenes };
        for (auto&& [key, scene] : sceneMap) {
            if (a_visitor(scene))
                return true;
        }
        return false;
    }

    std::vector<RE::BSFixedString> Library::GetAllVoiceIds(RaceKey a_race) const
    {
        std::shared_lock lock{ _mVoice };
        return std::ranges::fold_left(voices, std::vector<RE::BSFixedString>{}, [&](auto acc, const auto& it) {
            const auto& [name, voice] = it;
            if (a_race.Is(RaceKey::None) || voice.HasRace(a_race))
                acc.push_back(name);
            return acc;
        });
    }

    bool Library::ForEachVoice(std::function<bool(const Voice&)> a_visitor) const
    {
        std::shared_lock lock{ _mVoice };
        for (auto&& [name, voice] : voices) {
            if (a_visitor(voice))
                return true;
        }
        return false;
    }

    const Voice* Library::GetVoice(RE::Actor* a_actor, const TagDetails& a_tags)
    {
        {
            const std::shared_lock readLock{ _mVoice };
            if (const auto saved = savedVoices.find(a_actor->GetFormID()); saved != savedVoices.end())
                return saved->second;
        }
        std::unique_lock lock{ _mVoice };
        if (const auto saved = savedVoices.find(a_actor->GetFormID()); saved != savedVoices.end()) {
            return saved->second;
        }
        const RaceKey actRace{ a_actor };
        if (!actRace.IsValid()) {
            logger::error("GetVoice: Actor {} has invalid racekey", a_actor->GetFormID());
            return nullptr;
        }
        const auto base = a_actor->GetActorBase();
        const auto sex = base ? base->GetSex() : RE::SEXES::kMale;
        std::vector<const Voice*> ret{};
        for (auto&& [name, voice] : voices) {
            if (!voice.enabled || voice.sex != RE::SEXES::kNone && voice.sex != sex)
                continue;
            if (!voice.HasRace(actRace) || !a_tags.MatchTags(voice.tags))
                continue;
            ret.push_back(&voice);
        }
        if (ret.empty())
            return nullptr;
        if (auto voiceForm = base ? base->GetVoiceType() : nullptr) {
            auto where = savedPitches.find(voiceForm->formID);
            if (where != savedPitches.end()) {
                const auto [pitch, voice] = where->second;
                if (voice != nullptr)
                    return voice;
                const auto w = std::remove_if(ret.begin(), ret.end(), [&](const auto& v) {
                    return v->pitch != Pitch::Unknown && v->pitch != pitch;
                });
                if (w != ret.begin() && w != ret.end()) {
                    ret.erase(w, ret.end());
                }
            }
        }
        return savedVoices[a_actor->formID] = Random::draw(ret);
    }

    const Voice* Library::GetVoice(const TagDetails& tags) const
    {
        std::shared_lock lock{ _mVoice };
        std::vector<const Voice*> ret{};
        for (const auto& [_, voice] : voices) {
            if (!voice.enabled || !tags.MatchTags(voice.tags))
                continue;
            ret.push_back(&voice);
        }
        return ret.empty() ? nullptr : Random::draw(ret);
    }

    const Voice* Library::GetVoice(RaceKey a_race) const
    {
        std::shared_lock lock{ _mVoice };
        std::vector<const Voice*> ret{};
        for (auto&& [_, voice] : voices) {
            if (!voice.enabled || !voice.HasRace(a_race))
                continue;
            ret.push_back(&voice);
        }
        return ret.empty() ? nullptr : Random::draw(ret);
    }

    const Voice* Library::GetVoiceById(RE::BSFixedString a_voice) const
    {
        std::shared_lock lock{ _mVoice };
        auto v = voices.find(a_voice);
        return v == voices.end() ? nullptr : &v->second;
    }

    std::optional<Voice> Library::GetVoiceSnapshot(RE::BSFixedString a_voice) const
    {
        const std::shared_lock lock{ _mVoice };
        const auto where = voices.find(a_voice);
        return where == voices.end() ? std::nullopt : std::optional<Voice>{ where->second };
    }

    bool Library::CreateVoice(RE::BSFixedString a_voice)
    {
        std::unique_lock lock{ _mVoice };
        if (voices.contains(a_voice)) {
            logger::error("Voice {} has already been initialized", a_voice);
            return false;
        }
        voices.emplace(a_voice, Voice{ a_voice });
        return true;
    }

    void Library::WriteVoiceToFile(RE::BSFixedString a_voice) const
    {
        auto voice = GetVoiceSnapshot(a_voice);
        if (!voice) {
            logger::error("Voice {} not found", a_voice);
            return;
        }
        voice->SaveToFile(VOICE_PATH);
    }

    std::vector<RE::Actor*> Library::GetSavedActors() const
    {
        std::shared_lock lock{ _mVoice };
        return std::ranges::fold_left(savedVoices, std::vector<RE::Actor*>{}, [&](auto acc, const auto& it) {
            auto act = RE::TESForm::LookupByID<RE::Actor>(it.first);
            if (act)
                acc.push_back(act);
            return acc;
        });
    }

    const Voice* Library::GetSavedVoice(RE::FormID a_key) const
    {
        std::shared_lock lock{ _mVoice };
        auto w = savedVoices.find(a_key);
        return w == savedVoices.end() ? nullptr : w->second;
    }

    void Library::SaveVoice(RE::FormID a_key, RE::BSFixedString a_voice)
    {
        auto v = GetVoiceById(a_voice);
        if (!v) {
            ClearVoice(a_key);
            return;
        }
        std::unique_lock lock{ _mVoice };
        savedVoices.insert_or_assign(a_key, v);
    }

    void Library::ClearVoice(RE::FormID a_key)
    {
        std::unique_lock lock{ _mVoice };
        savedVoices.erase(a_key);
        if (const auto actor = RE::TESForm::LookupByID<RE::Actor>(a_key)) {
            removedVoiceCacheKeys.insert(Util::FormToString(actor));
        }
    }

    RE::TESSound* Library::PickSound(RE::BSFixedString a_voice, LegacyVoice a_legacysetting) const
    {
        auto voice = GetVoiceById(a_voice);
        if (!voice) {
            logger::error("Voice {} not found", a_voice);
            return nullptr;
        }
        std::shared_lock lock{ _mVoice };
        return voice->PickSound(a_legacysetting);
    }

    RE::TESSound* Library::PickSound(RE::BSFixedString a_voice, uint32_t a_excitement, REX::EnumSet<VoiceAnnotation> a_annotation) const
    {
        auto voice = GetVoiceById(a_voice);
        if (!voice) {
            logger::error("Voice {} not found", a_voice);
            return nullptr;
        }
        std::shared_lock lock{ _mVoice };
        return voice->PickSound(a_excitement, a_annotation);
    }

    RE::TESSound* Library::PickOrgasmSound(RE::BSFixedString a_voice, REX::EnumSet<VoiceAnnotation> a_annotation) const
    {
        auto voice = GetVoiceById(a_voice);
        if (!voice) {
            logger::error("Voice {} not found", a_voice);
            return nullptr;
        }
        std::shared_lock lock{ _mVoice };
        return voice->PickOrgasmSound(a_annotation);
    }

    void Library::SetVoiceEnabled(RE::BSFixedString a_voice, bool a_enabled)
    {
        std::unique_lock lock{ _mVoice };
        auto v = voices.find(a_voice);
        if (v == voices.end()) {
            logger::error("Voice {} not found", a_voice);
            return;
        }
        v->second.enabled = a_enabled;
    }

    void Library::SetVoiceSound(RE::BSFixedString a_voice, LegacyVoice a_legacysetting, RE::TESSound* a_sound)
    {
        std::unique_lock lock{ _mVoice };
        auto v = voices.find(a_voice);
        if (v == voices.end()) {
            logger::error("Voice {} not found", a_voice);
            return;
        }
        auto& voice = v->second;
        if (voice.extrasets.empty()) {
            logger::error("Voice {} has no extrasets", a_voice);
            return;
        }
        switch (a_legacysetting) {
        case LegacyVoice::Mild:
            voice.defaultset.SetSound(true, a_sound);
            break;
        case LegacyVoice::Medium:
            voice.extrasets.front().SetSound(true, a_sound);
            break;
        case LegacyVoice::Hot:
            voice.defaultset.SetSound(false, a_sound);
            voice.extrasets.front().SetSound(false, a_sound);
            break;
        }
    }

    void Library::SetVoiceTags(RE::BSFixedString a_voice, const std::vector<RE::BSFixedString>& a_tags)
    {
        std::unique_lock lock{ _mVoice };
        auto v = voices.find(a_voice);
        if (v == voices.end()) {
            logger::error("Voice {} not found", a_voice);
            return;
        }
        v->second.tags.AddTag(a_tags);
    }

    void Library::SetVoiceRace(RE::BSFixedString a_voice, const std::vector<RaceKey>& a_races)
    {
        std::unique_lock lock{ _mVoice };
        auto v = voices.find(a_voice);
        if (v == voices.end()) {
            logger::error("Voice {} not found", a_voice);
            return;
        }
        auto& voice = v->second;
        if (!a_races.empty() && !std::ranges::contains(a_races, RaceKey::Human, [](auto& it) { return it.value; })) {
            voice.tags.AddTag("Creature");
        } else {
            voice.tags.RemoveTag("Creature");
        }
        voice.races = a_races;
    }

    void Library::SetVoiceSex(RE::BSFixedString a_voice, RE::SEXES::SEX a_sex)
    {
        std::unique_lock lock{ _mVoice };
        auto v = voices.find(a_voice);
        if (v == voices.end()) {
            logger::error("Voice {} not found", a_voice);
            return;
        }
        auto& voice = v->second;
        switch (a_sex) {
        case RE::SEXES::kFemale:
            voice.tags.RemoveTag("Male");
            voice.tags.AddTag("Female");
            break;
        case RE::SEXES::kMale:
            voice.tags.AddTag("Male");
            voice.tags.RemoveTag("Female");
            break;
        default:
            voice.tags.AddTag("Female");
            voice.tags.AddTag("Male");
            break;
        }
        voice.sex = a_sex;
    }

    const Expression* Library::GetExpressionById(const RE::BSFixedString& a_id) const
    {
        std::shared_lock lock{ _mExpressions };
        auto where = expressions.find(a_id);
        return where == expressions.end() ? nullptr : &where->second;
    }

    std::optional<Expression> Library::GetExpressionSnapshot(const RE::BSFixedString& a_id) const
    {
        const std::shared_lock lock{ _mExpressions };
        const auto where = expressions.find(a_id);
        return where == expressions.end() ? std::nullopt : std::optional<Expression>{ where->second };
    }

    bool Library::MarkExpressionEdited(RE::BSFixedString a_id)
    {
        const std::unique_lock lock{ _mExpressions };
        const auto where = expressions.find(a_id);
        if (where == expressions.end())
            return false;
        where->second.has_edits = true;
        return true;
    }

    const Expression* Library::GetExpression(const TagDetails& a_details) const
    {
        std::shared_lock lock{ _mExpressions };
        std::vector<const Expression*> ret{};
        for (auto&& [id, expression] : expressions) {
            if (expression.IsEnabled() && a_details.MatchTags(expression.GetTags())) {
                ret.push_back(&expression);
            }
        }
        return ret.empty() ? nullptr : Random::draw(ret);
    }

    bool Library::ForEachExpression(std::function<bool(const Expression&)> a_func) const
    {
        std::shared_lock lock{ _mExpressions };
        for (auto&& [id, expression] : expressions) {
            if (a_func(expression)) {
                return true;
            }
        }
        return false;
    }

    bool Library::CreateExpression(const RE::BSFixedString& a_id)
    {
        std::unique_lock lock{ _mExpressions };
        if (expressions.contains(a_id)) {
            logger::error("Expression {} has already been initialized", a_id);
            return false;
        }
        expressions.emplace(a_id, Expression{ a_id });
        return true;
    }

    void Library::UpdateExpressionValues(RE::BSFixedString a_id, bool a_female, int a_level, std::vector<float> a_values)
    {
        std::unique_lock lock{ _mExpressions };
        auto w = expressions.find(a_id);
        if (w == expressions.end()) {
            logger::error("Expression {} not found", a_id);
            return;
        }
        w->second.UpdateValues(a_female, a_level, a_values);
    }

    void Library::UpdateExpressionTags(RE::BSFixedString a_id, const TagData& a_newtags)
    {
        std::unique_lock lock{ _mExpressions };
        auto w = expressions.find(a_id);
        if (w == expressions.end()) {
            logger::error("Expression {} not found", a_id);
            return;
        }
        w->second.UpdateTags(a_newtags);
    }

    void Library::SetExpressionScaling(RE::BSFixedString a_id, Expression::Scaling a_scaling)
    {
        std::unique_lock lock{ _mExpressions };
        auto w = expressions.find(a_id);
        if (w == expressions.end()) {
            logger::error("Expression {} not found", a_id);
            return;
        }
        w->second.SetScaling(a_scaling);
    }

    void Library::SetExpressionEnabled(RE::BSFixedString a_id, bool a_enabled)
    {
        std::unique_lock lock{ _mExpressions };
        auto w = expressions.find(a_id);
        if (w == expressions.end()) {
            logger::error("Expression {} not found", a_id);
            return;
        }
        w->second.SetEnabled(a_enabled);
    }


    std::vector<const Library::FxConfig*> Library::GetFxConfigs(RE::Actor* a_actor, FxType a_type) const
    {
        const auto typeIdx = static_cast<size_t>(a_type);
        const auto actorRace = a_actor->GetRace();
        // armorParentRace is intended mostly for followers with custom races who don't have a patch.
        const auto armorRace = actorRace ? actorRace->armorParentRace : nullptr;
        int32_t bestTier = -1;
        int32_t bestPriority = std::numeric_limits<int32_t>::min();
        std::vector<const FxConfig*> candidates;
        for (const auto& config : fxList) {
            if (config.profiles[typeIdx].empty()) {
                continue;
            }
            const auto matches = [&](const RE::TESRace* a_race) { return a_race && std::ranges::contains(config.races, a_race); };
            const int32_t tier = config.races.empty() ? 0 : matches(actorRace) ? 2 : matches(armorRace) ? 1 : -1;
            if (tier < 0) {
                continue;
            }
            if (tier < bestTier || (tier == bestTier && config.priority < bestPriority)) {
                continue;
            }
            if (tier > bestTier || config.priority > bestPriority) {
                bestTier = tier;
                bestPriority = config.priority;
                candidates.clear();
            }
            candidates.push_back(&config);
        }
        return candidates;
    }

    const Library::FxProfile* Library::PickRandomFxProfile(RE::Actor* a_actor, FxType a_type) const
    {
        const auto candidates = GetFxConfigs(a_actor, a_type);
        if (candidates.empty()) {
            return nullptr;
        }
        const auto config = candidates[Random::draw<size_t>(0, candidates.size() - 1)];
        const auto& profiles = config->profiles[static_cast<size_t>(a_type)];
        return &profiles[Random::draw<size_t>(0, profiles.size() - 1)];
    }

    RE::BSFixedString Library::PickRandomFxSet(RE::Actor* a_actor, FxType a_type) const
    {
        const auto* profile = PickRandomFxProfile(a_actor, a_type);
        return profile ? profile->path : RE::BSFixedString{};
    }

    uint8_t Library::GetFxCount(FxType a_type, RE::BSFixedString a_set) const
    {
        const auto typeIdx = static_cast<size_t>(a_type);
        for (const auto& config : fxList) {
            const auto& profiles = config.profiles[typeIdx];
            const auto profile = std::ranges::find(profiles, a_set, &FxProfile::path);
            if (profile != profiles.end()) {
                return profile->layerCount;
            }
        }
        logger::error("FX set {} not found", a_set.c_str());
        return 0;
    }

    REX::EnumSet<Library::FxArea> Library::GetFxAreas(RE::Actor* a_actor, FxType a_type, RE::BSFixedString a_set) const
    {
        const auto typeIdx = static_cast<size_t>(a_type);
        const auto find = [&](const FxConfig& a_config) -> const FxProfile* {
            const auto& profiles = a_config.profiles[typeIdx];
            const auto profile = std::ranges::find(profiles, a_set, &FxProfile::path);
            return profile != profiles.end() ? &*profile : nullptr;
        };
        // Several configs may list the same folder with different areas, the ones the set was picked from go first
        for (const auto config : GetFxConfigs(a_actor, a_type)) {
            if (const auto profile = find(*config)) {
                return profile->areas;
            }
        }
        for (const auto& config : fxList) {
            if (const auto profile = find(config)) {
                return profile->areas;
            }
        }
        return DefaultFxAreas(a_type);
    }

    const FurnitureDetails* Library::GetFurnitureDetails(const RE::TESObjectREFR* a_ref) const
    {
        if (a_ref->Is(RE::FormType::ActorCharacter)) {
            return nullptr;
        }
        const auto ref = a_ref->GetObjectReference();
        if (const auto tesmodel = ref ? ref->As<RE::TESModel>() : nullptr) {
            std::shared_lock lock{ _mFurniture };
            const auto where = furnitures.find(tesmodel->model);
            if (where != furnitures.end()) {
                return where->second.get();
            }
        }
        switch (FurnitureType::GetBedType(a_ref)) {
        case FurnitureType::BedSingle:
            return &offsetDefaultBedsingle;
        case FurnitureType::BedDouble:
            return &offsetDefaultBeddouble;
        case FurnitureType::BedRoll:
            return &offsetDefaultBedroll;
        }
        return nullptr;
    }
}
