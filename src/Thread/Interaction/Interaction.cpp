#include "Interaction.h"

#include "Thread/Thread.h"

using namespace Thread::Interaction::NiSurface;

namespace Thread::Interaction
{
    // ============ Utility/Helpers ============ //

    static bool ValidateInterType(int32_t interType, const char* caller)
    {
        if (interType < 0 || interType >= kInterTypeCount) {
            logger::warn("{}: interType {} out of range", caller, interType);
            return false;
        }
        return true;
    }

    // ============ NiSurface Interaction ============ //

    static std::vector<int32_t> GetCollisionActionsNiSurface(Interaction::NiSurface::Scene* ni, RE::Actor* a_actor, RE::Actor* a_partner)
    {
        const uint32_t idxA = a_actor ? a_actor->formID : 0;
        const uint32_t idxB = a_partner ? a_partner->formID : 0;
        std::vector<int32_t> result;
        ni->VisitPositions([&](auto& pos) {
            // Case 1: CType's definintional role performed by a_actor (covers all swapped == false entries)
            if (pos.actor->formID == idxA) {
                for (const auto& type : pos.interactions) {
                    const auto ct = static_cast<int32_t>(type.action);
                    if (ct <= 0 || ct >= kCTypeCount)
                        continue;
                    if (a_partner && (!type.partner || type.partner->formID != idxB))
                        continue;
                    for (int32_t it : InterTypesWithActorAsIdxA()[ct])
                        result.push_back(it);
                }
            }
            // Case 2: CType's definitional role performed by other position (covers all swapped == true entries)
            // Restrict to a_partner's position if one was given, otherwise check every position.
            if (!a_partner || pos.actor->formID == idxB) {
                for (const auto& type : pos.interactions) {
                    if (!type.partner || type.partner->formID != idxA)
                        continue;
                    const auto ct = static_cast<int32_t>(type.action);
                    if (ct <= 0 || ct >= kCTypeCount)
                        continue;
                    for (int32_t it : InterTypesWithPartnerAsIdxA()[ct])
                        result.push_back(it);
                }
            }
            return false;
        });
        return result;
    }

    static bool HasCollisionActionNiSurface(Interaction::NiSurface::Scene* ni, RE::Actor* a_actor, RE::Actor* a_partner, int32_t interType)
    {
        bool found = false;
        const auto& entry = kInterTypeTable[interType];
        if (!entry.supported)
            return found;
        const auto ct = static_cast<int32_t>(entry.ctype);
        RE::Actor* actorA = entry.swapped ? a_partner : a_actor;
        RE::Actor* actorB = entry.swapped ? a_actor : a_partner;
        ni->VisitPositions([&](auto& pos) {
            if (actorA && pos.actor->formID != actorA->formID)
                return false;
            for (const auto& type : pos.interactions) {
                if (static_cast<int32_t>(type.action) != ct)
                    continue;
                if (actorB && (!type.partner || type.partner->formID != actorB->formID))
                    continue;
                found = true;
                return true;
            }
            return false;
        });
        return found;
    }

    static std::vector<RE::Actor*> GetPartnersByActionNiSurface(Interaction::NiSurface::Scene* ni, RE::Actor* a_actor, int32_t interType)
    {
        std::vector<RE::Actor*> result;
        const auto& entry = kInterTypeTable[interType];
        if (!entry.supported)
            return result;
        const auto ct = static_cast<int32_t>(entry.ctype);
        ni->VisitPositions([&](auto& pos) {
            if (!entry.swapped) {
                if (pos.actor->formID != a_actor->formID)
                    return false;
                for (const auto& type : pos.interactions)
                    if (static_cast<int32_t>(type.action) == ct && type.partner)
                        result.push_back(type.partner.get());
            } else {
                for (const auto& type : pos.interactions)
                    if (static_cast<int32_t>(type.action) == ct && type.partner &&
                        type.partner->formID == a_actor->formID)
                        result.push_back(pos.actor.get());
            }
            return false;
        });
        return result;
    }

    static float GetActionVelocityNiSurface(Interaction::NiSurface::Scene* ni, RE::Actor* a_actor, RE::Actor* a_partner, int32_t interType)
    {
        float ret = 0.0f;
        const auto& entry = kInterTypeTable[interType];
        if (!entry.supported)
            return ret;
        const auto ct = static_cast<int32_t>(entry.ctype);
        RE::Actor* actorA = entry.swapped ? a_partner : a_actor;
        RE::Actor* actorB = entry.swapped ? a_actor : a_partner;
        const bool exactPair = actorA && actorB;
        ni->VisitPositions([&](auto& pos) {
            if (actorA && pos.actor->formID != actorA->formID)
                return false;
            for (const auto& type : pos.interactions) {
                if (static_cast<int32_t>(type.action) != ct)
                    continue;
                if (actorB && (!type.partner || type.partner->formID != actorB->formID))
                    continue;
                ret = std::max(ret, type.velocity);
                if (exactPair)
                    return true;
            }
            return false;
        });
        return ret;
    }

    // ============ PosTags Fallback ============ //

    static bool CanUseTagsFallback(Thread::Instance* instance)
    {
        if (!Settings::bFallbackToTagsForDetection)
            return false;
        const auto* scene = instance->GetActiveScene();
        if (!scene)
            return false;
        bool tagged = false;
        Registry::Library::GetSingleton()->ReadScene(scene, [&](const auto* current) {
            tagged = current->GetTags().HasTag("PosTagged");
        });
        return tagged;
    }

    static std::vector<bool> GetInteractionPosTags(Thread::Instance* instance, RE::Actor* a_actor, RE::Actor* a_partner = nullptr)
    {
        std::vector<bool> actorFlags(kInterTypeCount, false);
        const auto* stage = instance->GetActiveStage();
        if (!a_actor || !stage)
            return actorFlags;
        const auto& positions = instance->GetActors();
        const auto it = std::find(positions.begin(), positions.end(), a_actor);
        if (it == positions.end())
            return actorFlags;
        const int32_t idx = static_cast<int32_t>(std::distance(positions.begin(), it));
        if (idx >= static_cast<int32_t>(stage->GetPositions().size()))
            return actorFlags;

        const auto& byName = InterTypeByName();
        Registry::Library::GetSingleton()->ReadScene(instance->GetActiveScene(), [&](const auto*) {
            for (const auto& tag : stage->GetPositions()[idx].GetTags().AsVector()) {
                if (const auto found = byName.find(tag); found != byName.end())
                    actorFlags[found->second] = true;
            }
        });

        if (!a_partner)
            return actorFlags;

        // Pair filter: keep only types whose complement is tagged on the partner.
        const auto partnerFlags = GetInteractionPosTags(instance, a_partner);  // raw tags, no recursion beyond this
        for (int32_t i = 0; i < kInterTypeCount; ++i) {
            if (!actorFlags[i])
                continue;
            const int32_t c = kInterTypeTable[i].complement;
            if (c < 0 || c >= kInterTypeCount || !partnerFlags[c])
                actorFlags[i] = false;
        }
        return actorFlags;
    }

    static std::vector<RE::Actor*> GetPartnersByInteractionPosTags(Thread::Instance* instance, RE::Actor* a_actor, int32_t interType)
    {
        std::vector<RE::Actor*> result;
        if (!GetInteractionPosTags(instance, a_actor)[interType])
            return result;
        const int32_t complement = kInterTypeTable[interType].complement;
        if (complement < 0 || complement >= kInterTypeCount)
            return result;
        for (auto* other : instance->GetActors()) {
            if (!other || other->formID == a_actor->formID)
                continue;
            if (GetInteractionPosTags(instance, other)[complement])
                result.push_back(other);
        }
        return result;
    }

    struct DetectionCapabilities
    {
        bool ready{ false };
        bool head{ false };
        bool shafts{ false };
        bool vaginal{ false };
        bool anal{ false };
        bool crotch{ false };
        bool hands{ false };
        bool hand{ false };
        bool foot{ false };
        bool toes{ false };
        bool animObject{ false };

        DetectionCapabilities() = default;
        explicit DetectionCapabilities(const ActorState& a_position)
        {
            ready = a_position.root && a_position.root.get() == a_position.actor->Get3D();
            const auto& geometry = a_position.geometry;
            head = geometry.head != nullptr;
            shafts = !geometry.shafts.empty() && !a_position.sex.any(Registry::Sex::Female);
            vaginal = geometry.GetVaginalSegment().has_value();
            anal = geometry.GetAnalSegment().has_value();
            crotch = geometry.GetCrotchSegment().has_value();
            hands = geometry.leftHand && geometry.rightHand && geometry.leftThumb && geometry.rightThumb;
            hand = geometry.leftHand || geometry.rightHand;
            foot = geometry.leftFoot || geometry.rightFoot;
            toes = geometry.leftToe && geometry.rightToe;
            animObject = geometry.animObjectA || geometry.animObjectB || geometry.animObjectLeft || geometry.animObjectRight;
        }
    };

    static bool CanDetectInteraction(const DetectionCapabilities& a_actor, const DetectionCapabilities& a_partner, CType a_type)
    {
        switch (a_type) {
        case CType::Vaginal:
            return a_actor.vaginal && a_partner.shafts;
        case CType::Anal:
            return (a_actor.anal || (!a_actor.vaginal && a_actor.crotch)) && a_partner.shafts;
        case CType::Grinding:
            return (a_actor.vaginal && a_actor.anal && a_partner.shafts) || (a_actor.vaginal && a_partner.vaginal);
        case CType::Oral:
            return a_actor.head && (a_partner.shafts || a_partner.vaginal);
        case CType::Deepthroat:
        case CType::Skullfuck:
        case CType::LickingShaft:
        case CType::Facial:
            return a_actor.head && a_partner.shafts;
        case CType::HandJob:
            return (a_actor.hands && a_partner.shafts) || (a_actor.hand && a_partner.vaginal);
        case CType::FootJob:
            return a_actor.foot && (a_partner.shafts || a_partner.vaginal);
        case CType::Kissing:
            return a_actor.head && a_partner.head;
        case CType::SuckingToes:
            return a_actor.head && a_partner.toes;
        case CType::AnimObjFace:
            return a_actor.head && a_partner.animObject;
        default:
            return false;
        }
    }

    static void AddUndetectableTaggedInteractions(Thread::Instance* instance, Scene* a_ni, RE::Actor* a_actor, RE::Actor* a_partner, std::vector<bool>& a_flags)
    {
        const auto tags = GetInteractionPosTags(instance, a_actor, a_partner);
        int32_t firstMissing = 0;
        while (firstMissing < kInterTypeCount && (!tags[firstMissing] || a_flags[firstMissing]))
            ++firstMissing;
        if (firstMissing == kInterTypeCount)
            return;

        DetectionCapabilities actor, partner;
        // Copy capabilities under the scene lock; never retain references to its mutable geometry.
        a_ni->VisitPositions([&](const auto& position) {
            if (position.actor.get() == a_actor)
                actor = DetectionCapabilities(position);
            if (position.actor.get() == a_partner)
                partner = DetectionCapabilities(position);
            return false;
        });
        // Unloaded or replaced 3D is transient, not evidence of an unsupported skeleton.
        if (!actor.ready || !partner.ready)
            return;
        for (int32_t i = firstMissing; i < kInterTypeCount; ++i) {
            if (!tags[i] || a_flags[i])
                continue;
            const auto& entry = kInterTypeTable[i];
            const bool detectable = entry.swapped ? CanDetectInteraction(partner, actor, entry.ctype) : CanDetectInteraction(actor, partner, entry.ctype);
            if (!detectable)
                a_flags[i] = true;
        }
    }

    // ============ Public API ============ //

    bool IsCollisionRegistered(Thread::Instance* instance)
    {
        return instance->HasInstanceNiSurface();
    }

    void UnregisterCollision(Thread::Instance* instance)
    {
        instance->UnregisterInstanceNiSurface();
    }

    std::vector<bool> GetInteractionFlagsImpl(Thread::Instance* instance, RE::Actor* a_actor, RE::Actor* a_partner)
    {
        auto toFlags = [](const std::vector<int32_t>& its) {
            std::vector<bool> f(kInterTypeCount, false);
            for (int32_t it : its)
                if (it >= 0 && it < kInterTypeCount)
                    f[it] = true;
            return f;
        };
        std::vector<bool> interFlags(kInterTypeCount, false);
        if (auto ni = instance->GetInstanceNiSurface()) {
            interFlags = toFlags(GetCollisionActionsNiSurface(ni.get(), a_actor, a_partner));
            if (a_actor && CanUseTagsFallback(instance)) {
                if (a_partner) {
                    AddUndetectableTaggedInteractions(instance, ni.get(), a_actor, a_partner, interFlags);
                } else {
                    for (auto* other : instance->GetActors()) {
                        if (other && other != a_actor)
                            AddUndetectableTaggedInteractions(instance, ni.get(), a_actor, other, interFlags);
                    }
                }
            }
        } else if (CanUseTagsFallback(instance)) {
            interFlags = GetInteractionPosTags(instance, a_actor, a_partner);
        }
        return interFlags;
    }

    std::vector<int32_t> GetActiveInterTypesImpl(Thread::Instance* instance, RE::Actor* a_actor, RE::Actor* a_partner)
    {
        if (!a_actor) {
            logger::warn("{}: actor is none", __func__);
            return {};
        }
        const auto flags = GetInteractionFlagsImpl(instance, a_actor, a_partner);
        std::vector<int32_t> result;
        for (int32_t i = 0; i < kInterTypeCount; ++i)
            if (flags[i])
                result.push_back(i);
        return result;
    }

    bool HasActiveInteractionImpl(Thread::Instance* instance, RE::Actor* a_actor, RE::Actor* a_partner, int32_t interType)
    {
        if (!a_actor) {
            logger::warn("{}: actor is none", __func__);
            return false;
        }
        if (!ValidateInterType(interType, __func__)) {
            return false;
        }
        if (auto ni = instance->GetInstanceNiSurface()) {
            if (HasCollisionActionNiSurface(ni.get(), a_actor, a_partner, interType))
                return true;
            return CanUseTagsFallback(instance) && GetInteractionFlagsImpl(instance, a_actor, a_partner)[interType];
        } else if (CanUseTagsFallback(instance)) {
            return GetInteractionPosTags(instance, a_actor, a_partner)[interType];
        }
        return false;
    }

    bool HasActiveInteractionAllImpl(Thread::Instance* instance, RE::Actor* a_actor, const std::vector<int32_t>& interTypes)
    {
        if (!a_actor) {
            logger::warn("{}: actor is none", __func__);
            return false;
        }
        if (interTypes.empty())
            return false;
        const auto flags = GetInteractionFlagsImpl(instance, a_actor, nullptr);
        return std::ranges::all_of(interTypes, [&](int32_t t) {
            return t >= 0 && t < kInterTypeCount && flags[t];
        });
    }

    bool HasActiveInteractionAnyImpl(Thread::Instance* instance, RE::Actor* a_actor, const std::vector<int32_t>& interTypes)
    {
        if (!a_actor) {
            logger::warn("{}: actor is none", __func__);
            return false;
        }
        if (interTypes.empty())
            return false;
        const auto flags = GetInteractionFlagsImpl(instance, a_actor, nullptr);
        return std::ranges::any_of(interTypes, [&](int32_t t) {
            return t >= 0 && t < kInterTypeCount && flags[t];
        });
    }

    std::vector<RE::Actor*> GetPartnersByInteractionTypeImpl(Thread::Instance* instance, RE::Actor* a_actor, int32_t interType)
    {
        if (!a_actor) {
            logger::warn("{}: actor is none", __func__);
            return {};
        }
        if (!ValidateInterType(interType, __func__))
            return {};
        if (auto ni = instance->GetInstanceNiSurface()) {
            auto result = GetPartnersByActionNiSurface(ni.get(), a_actor, interType);
            if (CanUseTagsFallback(instance)) {
                for (auto* other : GetPartnersByInteractionPosTags(instance, a_actor, interType)) {
                    if (std::ranges::find(result, other) == result.end() && GetInteractionFlagsImpl(instance, a_actor, other)[interType])
                        result.push_back(other);
                }
            }
            return result;
        } else if (CanUseTagsFallback(instance)) {
            return GetPartnersByInteractionPosTags(instance, a_actor, interType);
        }
        return {};
    }

    RE::Actor* GetPartnerByInteractionTypeImpl(Thread::Instance* instance, RE::Actor* a_actor, int32_t interType)
    {
        const auto result = GetPartnersByInteractionTypeImpl(instance, a_actor, interType);
        return result.empty() ? nullptr : result.front();
    }

    float GetInteractionVelocityImpl(Thread::Instance* instance, RE::Actor* a_actor, RE::Actor* a_partner, int32_t interType)
    {
        if (!a_actor) {
            logger::warn("{}: actor is none", __func__);
            return 0.0f;
        }
        if (!ValidateInterType(interType, __func__)) {
            return 0.0f;
        }
        if (!kInterTypeTable[interType].supported)
            return 0.0f;
        if (auto ni = instance->GetInstanceNiSurface()) {
            return GetActionVelocityNiSurface(ni.get(), a_actor, a_partner, interType);
        }
        return 0.0f;
    }

    std::array<float, kInterTypeCount> GetActorInteractionVelocities(Instance* a_instance, RE::Actor* a_actor, bool& a_registered)
    {
        std::array<float, kInterTypeCount> velocities{};
        auto scene = a_instance ? a_instance->GetInstanceNiSurface() : nullptr;
        a_registered = static_cast<bool>(scene);
        if (scene && a_actor) {
            scene->VisitPositions([&](const auto& position) {
                const bool actorIsSource = position.actor.get() == a_actor;
                for (const auto& contact : position.interactions) {
                    const auto action = static_cast<int32_t>(contact.action);
                    if (action <= 0 || action >= kCTypeCount)
                        continue;
                    if (actorIsSource) {
                        for (const auto index : InterTypesWithActorAsIdxA()[action])
                            velocities[index] = std::max(velocities[index], contact.velocity);
                    }
                    if (contact.partner.get() == a_actor) {
                        for (const auto index : InterTypesWithPartnerAsIdxA()[action])
                            velocities[index] = std::max(velocities[index], contact.velocity);
                    }
                }
                return false;
            });
        }
        return velocities;
    }

    uint32_t InteractionMask(const std::vector<bool>& a_flags)
    {
        static_assert(kInterTypeCount <= 32);
        uint32_t mask = 0;
        for (size_t i = 0; i < std::min(a_flags.size(), kInterTypeTable.size()); ++i) {
            if (a_flags[i])
                mask |= uint32_t{1} << i;
        }
        return mask;
    }

    std::string FormatInteractionMask(uint32_t a_mask)
    {
        std::string text;
        for (size_t i = 0; i < kInterTypeTable.size(); ++i) {
            if ((a_mask & (uint32_t{1} << i)) == 0)
                continue;
            if (!text.empty())
                text += ',';
            text += kInterTypeTable[i].name;
        }
        return text;
    }

    std::vector<RE::BSFixedString> GetInteractionStringArrayImpl(Thread::Instance* instance, RE::Actor* a_actor)
    {
        std::vector<RE::BSFixedString> result;
        const auto flags = GetInteractionFlagsImpl(instance, a_actor, nullptr);
        for (int32_t i = 0; i < kInterTypeCount; ++i)
            if (flags[i])
                result.emplace_back(kInterTypeTable[i].name.data());
        return result;
    }

    std::string GetInteractionStringImpl(Thread::Instance* instance, RE::Actor* a_actor)
    {
        return FormatInteractionMask(InteractionMask(GetInteractionFlagsImpl(instance, a_actor, nullptr)));
    }

    int GetSchlongSizeTierImpl(Thread::Instance* instance, RE::Actor* a_actor)
    {
        if (!a_actor)
            return -1;
        auto ni = instance->GetInstanceNiSurface();
        if (!ni)
            return -1;
        const auto size = ni->GetShaftSize(a_actor->formID);
        if (!size)
            return -1;

        // Upper bounds (world units, might need adjustments) for XS, S, M, L; longer is XL
        logger::info("{}: actor {:X} shaft length={:.2f} radius={:.2f}", __func__, a_actor->formID, size->length, size->radius);
        static constexpr std::array<float, 4> kTierUpper{ 9.0f, 11.0f, 13.0f, 16.0f };
        for (int32_t tier = 0; tier < 4; ++tier)
            if (size->length <= kTierUpper[tier])
                return tier;
        return 4;
    }

}  // namespace Thread::Interaction
